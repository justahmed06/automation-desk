import base64
import io
import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request
from PIL import Image
from pydantic import ValidationError

import database
import main
from roster_plans import RosterPlan
from roster_transactions import Approval


def select(field, *values, scope="one"):
    return {"scope": scope, "conditions": [{"field": field, "values": list(values)}]}


def change(field, value, selector):
    return {"action": "set", "select": selector, field: value}


class RosterManagementTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = self.workspace / "output"
        self.enterContext(patch.dict("os.environ", {"DESK_DB_PATH": str(self.workspace / "desk.db")}))
        self.enterContext(patch.object(main, "OUTPUT_ROOT", self.output))
        self.enterContext(patch("qwen_extractor.extract", side_effect=AssertionError("Engine must work without inference")))
        image = io.BytesIO()
        Image.new("RGB", (120, 90), "white").save(image, format="PNG")
        self.event = main.create_event(main.EventImport(
            name="Fiction Day", sender="host@example.org", subject="Certificate", body="Hello {name}",
            template_base64=base64.b64encode(image.getvalue()).decode(), roster_format="csv",
            mapping={"name": "Name", "student_id": "ID", "program": "Program"},
            text="Name,ID,Program\nMorgan Example,0001,BSSE\nAri Example,0002,BSSE\nAri Example,0003,BBA\n",
        ))
        self.event_id = self.event["id"]
        self.rid, self.peer, self.bba = [row["database_id"] for row in self.event["recipients"]]
        self.simulated = main.ApprovalRequest(mode="simulated")

    def preview(self, *operations):
        # Treat this exact JSON shape as mocked planner output.
        plan = RosterPlan.model_validate_json(json.dumps({"operations": operations}))
        return main.preview_roster(self.event_id, plan)

    def apply(self, preview):
        return main.apply_roster(self.event_id, preview["preview_id"],
                                 Approval(approved=True, version=preview["version"]))

    def undo(self, result):
        return main.undo_roster(self.event_id, result["revision_id"],
                                Approval(approved=True, version=result["version"]))

    def rows(self):
        return main.get_event(self.event_id)["recipients"]

    def delivery(self, recipient, mode):
        with closing(database.connect()) as db:
            return dict(db.execute("SELECT * FROM delivery WHERE recipient_id=? AND mode=?",
                                   (recipient, mode)).fetchone())

    def set_live(self, recipient, state):
        with closing(database.connect()) as db, db:
            db.execute("UPDATE delivery SET state=?,message_id='original' WHERE recipient_id=? AND mode='live'",
                       (state, recipient))
            db.execute("INSERT INTO attempts(recipient_id,mode,state) VALUES(?,'live',?)", (recipient, state))

    def test_multi_operation_preview_apply_and_undo(self):
        main.approve_event(self.event_id, self.simulated)
        before = main.get_event(self.event_id)
        plan = self.preview(
            change("program", "BSCS", select("program", "BSSE", scope="many")),
            {"action": "remove", "select": select("program", "BBA", scope="many")},
            {"action": "add", "participants": [{"name": "Dana Example", "student_id": "0004", "program": "BSCS"}]},
            {"action": "sort", "field": "name"},
            {"action": "filter", "select": select("student_id", "0001")},
        )
        self.assertEqual(plan["counts"], {"added": 1, "removed": 1, "updated": 2, "visible": 1, "total": 3})
        self.assertEqual(plan["visible"][0]["selected_email"], "bscs0001@example.org")
        self.assertEqual(main.get_event(self.event_id), before)
        result = self.apply(plan)
        self.assertEqual([row["student_id"] for row in self.rows()], ["0002", "0004", "0001"])
        changed = self.rows()[-1]
        self.assertEqual(changed["database_id"], self.rid)
        message = BytesParser(policy=policy.default).parsebytes(Path(changed["eml_path"]).read_bytes())
        self.assertEqual(str(message["To"]), "bscs0001@example.org")
        self.assertIsNone(self.delivery(self.rid, "simulated")["approval_hash"])
        self.assertIsNone(self.delivery(self.bba, "simulated")["approval_hash"])
        self.assertTrue(Path(before["recipients"][0]["eml_path"]).is_file())
        with self.assertRaises(HTTPException) as used:
            self.apply(plan)
        self.assertEqual(used.exception.status_code, 409)
        self.undo(result)
        self.assertEqual([row["student_id"] for row in self.rows()], ["0001", "0002", "0003"])
        self.assertEqual(self.rows()[0]["selected_email"], "bsse0001@example.org")
        self.assertIsNone(self.delivery(self.rid, "simulated")["approval_hash"])
        with self.assertRaises(HTTPException):
            self.undo(result)
        with self.assertRaises(HTTPException):
            self.preview({"action": "add", "participants": [{"name": "Dana Example", "student_id": "0004"}]})

    def test_relative_move_and_untouched_approval_survive_regeneration(self):
        main.approve_event(self.event_id, self.simulated)
        original_email = Path(self.rows()[1]["eml_path"]).read_bytes()
        self.set_live(self.peer, "SENT")
        history = self.delivery(self.peer, "live")
        result = self.apply(self.preview(change("name", "Rae Example", select("student_id", "0001"))))
        event = main.get_event(self.event_id)
        email_url = event["recipients"][1]["eml_url"]
        self.assertIn("Email%20previews", email_url)
        moved = self.workspace / "my other drive" / "output"
        shutil.copytree(self.output, moved)
        with patch.object(main, "OUTPUT_ROOT", moved):
            artifact = main.event_file(self.event_id, "Email previews", "0002.eml").path
            self.assertEqual(Path(artifact).read_bytes(), original_email)
            self.assertTrue(Path(main.recipient_pdf(self.event_id, self.rid).path).is_relative_to(moved))
            sent = main.send_event(self.event_id, main.SendRequest(mode="simulated"))["results"]
            self.assertEqual(sent["SENT"], 2)
            repeated = main.send_event(self.event_id, main.SendRequest(mode="simulated"))["results"]
            self.assertEqual(repeated["SKIPPED"], 3)
            self.undo(result)
            self.assertTrue(Path(main.recipient_pdf(self.event_id, self.rid).path).is_relative_to(moved))
        self.assertEqual(self.delivery(self.peer, "live"), history)

    def test_rejects_bad_plans_without_changes(self):
        before = self.rows()
        by_id = select("student_id", "0001")
        for scenario in (
            [change("program", "BSCS", select("name", "Ari Example"))],
            [change("program", "BSCS", by_id), change("program", "BBA", by_id)],
            [{"action": "remove", "select": by_id}, change("name", "Rae Example", by_id)],
            [change("program", "BBA", select("student_id", "1"))],
            [{"action": "add", "participants": [{"name": "Duplicate", "student_id": "0001"}]}],
        ):
            with self.subTest(scenario=scenario), self.assertRaises(HTTPException) as rejected:
                self.preview(*scenario)
            self.assertEqual(rejected.exception.status_code, 422)
        for invalid in ({"action": "send"}, {"action": "add", "participants": [{"name": "Missing ID"}]},
                        {"action": "add", "participants": [{"name": "Unsafe ID", "student_id": "CON.txt"}]},
                        {"action": "sort", "field": "name", "descending": 1}):
            with self.assertRaises(ValidationError):
                self.preview(invalid)
        self.assertEqual(self.rows(), before)

    def test_stale_preview_cannot_override_manual_edit_or_newer_preview(self):
        plan = self.preview(change("name", "Rae Example", select("student_id", "0001")))
        main.update_recipient(self.rid, main.RecipientUpdate(name="Manual Example", student_id="0001",
                                                           program="BSSE"))
        with self.assertRaises(HTTPException) as stale:
            self.apply(plan)
        self.assertEqual(stale.exception.status_code, 409)
        newer = self.preview(change("name", "Rae Example", select("student_id", "0001")))
        self.preview(change("name", "Another Example", select("student_id", "0001")))
        with self.assertRaises(HTTPException):
            self.apply(newer)
        self.assertEqual(self.rows()[0]["name"], "Manual Example")

    def test_concurrent_approval_applies_a_preview_once(self):
        plan = self.preview(change("name", "Rae Example", select("student_id", "0001")))
        def attempt():
            try:
                self.apply(plan)
                return 200
            except HTTPException as exc:
                return exc.status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [executor.submit(attempt) for _ in range(2)]
            self.assertEqual(sorted(result.result(timeout=10) for result in results), [200, 409])
        self.assertEqual(self.rows()[0]["name"], "Rae Example")

    def test_render_failure_rolls_back_and_leaves_current_artifacts(self):
        before = self.rows()
        original = Path(before[0]["eml_path"]).read_bytes()
        plan = self.preview(change("name", "Rae Example", select("student_id", "0001")))
        with patch.object(main, "_render_event", side_effect=OSError("fixture failure")):
            with self.assertRaises(HTTPException) as failed:
                self.apply(plan)
        self.assertEqual(failed.exception.status_code, 409)
        self.assertEqual(self.rows(), before)
        self.assertEqual(Path(before[0]["eml_path"]).read_bytes(), original)
        revisions = self.output / f"Fiction-Day-{self.event_id}" / "revisions"
        self.assertFalse(list(revisions.iterdir()))
        self.assertTrue(self.apply(plan)["revision_id"])

    def test_delivery_claim_after_preview_blocks_apply(self):
        plan = self.preview(change("name", "Rae Example", select("student_id", "0001")))
        self.set_live(self.rid, "IN_FLIGHT")
        with self.assertRaises(HTTPException) as blocked:
            self.apply(plan)
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertEqual(self.delivery(self.rid, "live")["state"], "IN_FLIGHT")
        self.assertEqual(self.rows()[0]["name"], "Morgan Example")

    def test_undo_cannot_change_a_recipient_sent_since_apply(self):
        result = self.apply(self.preview(change("name", "Rae Example", select("student_id", "0001"))))
        self.set_live(self.rid, "SENT")
        with self.assertRaises(HTTPException) as blocked:
            self.undo(result)
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertEqual(self.delivery(self.rid, "live")["message_id"], "original")

    def test_filter_does_not_remove_people_or_change_delivery(self):
        plan = self.preview({"action": "filter", "select": select("program", "BBA", scope="many")})
        result = self.apply(plan)
        self.assertIsNone(result["revision_id"])
        self.assertEqual([row["student_id"] for row in result["visible"]], ["0003"])
        self.assertEqual(len(self.rows()), 3)

    def test_conflict_check_is_read_only_and_reports_participants(self):
        with closing(database.connect()) as db, db:
            row = db.execute("SELECT data FROM recipients WHERE id=?", (self.bba,)).fetchone()
            data = json.loads(row["data"])
            data["student_id"] = "0001"
            db.execute("UPDATE recipients SET student_id='0001',data=? WHERE id=?", (json.dumps(data), self.bba))
        before = self.rows()
        review = self.preview({"action": "check_conflicts"})
        clash = next(item for item in review["conflicts"] if item["field"] == "student_id")
        self.assertEqual({row["recipient_id"] for row in clash["participants"]}, {self.rid, self.bba})
        self.assertIsNone(self.apply(review)["revision_id"])
        self.assertEqual(self.rows(), before)

    def test_new_participant_without_email_or_program_stays_skipped(self):
        plan = self.preview({"action": "add", "participants": [{"name": "Dana Example", "student_id": "0004"}]})
        self.assertEqual(plan["after"][-1]["status"], "SKIPPED")
        self.assertEqual(plan["after"][-1]["selected_email"], "")
        self.apply(plan)
        self.assertNotIn("eml_path", self.rows()[-1])

    def test_ambiguous_live_delivery_cannot_be_archived(self):
        self.set_live(self.bba, "NEEDS_RECONCILIATION")
        with self.assertRaises(HTTPException) as blocked:
            self.preview({"action": "remove", "select": select("student_id", "0003")})
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertEqual(self.delivery(self.bba, "live")["state"], "NEEDS_RECONCILIATION")

    def test_legibility_warning_in_preview_matches_saved_state(self):
        plan = self.preview(change("name", "W" * 253, select("student_id", "0001")))
        self.assertEqual(plan["after"][0]["status"], "FLAGGED")
        self.assertEqual(plan["warnings"][0]["reason"], main.LEGIBILITY_REASON)
        self.apply(plan)
        self.assertEqual(self.rows()[0]["reason"], main.LEGIBILITY_REASON)
        self.assertEqual(main.recipient_pdf(self.event_id, self.rid).media_type, "application/pdf")

    def test_approval_requires_a_boolean_true(self):
        for denied in (False, 1, "true"):
            with self.assertRaises(ValidationError):
                Approval(approved=denied, version="0" * 64)

    def test_browser_cross_origin_is_rejected(self):
        request = Request({"type": "http", "scheme": "http", "path": "/", "headers": [
            (b"host", b"127.0.0.1:8765"), (b"origin", b"https://example.org"),
        ]})
        with self.assertRaises(HTTPException) as denied:
            main._roster_local_request(request)
        self.assertEqual(denied.exception.status_code, 403)
