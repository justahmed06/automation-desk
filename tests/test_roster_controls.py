import base64
from contextlib import closing
from email import policy
from email.parser import BytesParser
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

import database
import main
from roster_controls import compile_command
from roster_plans import ParticipantSelector, PlanError


class RosterControlsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {"DESK_DB_PATH": str(self.root / "desk.db")}))
        self.enterContext(patch.object(main, "OUTPUT_ROOT", self.root / "output"))
        self.enterContext(patch("qwen_extractor.extract", side_effect=AssertionError("Unexpected AI call")))
        self.client = self.enterContext(TestClient(main.app, base_url="http://127.0.0.1"))
        image = io.BytesIO()
        Image.new("RGB", (120, 85), "white").save(image, "PNG")
        self.template = base64.b64encode(image.getvalue()).decode()

    def import_roster(self, size, duplicates=False):
        lines = ["Name,ID,Program"]
        for number in range(size):
            sid = 0 if duplicates and number == 1 else number
            lines.append(f"fictional person {number:03d},{sid:05d},{'BSCS' if number % 2 else 'BSSE'}")
        event = self.ok(self.client.post("/api/events", json=dict(
            name=f"Synthetic {size}", sender="host@example.org", subject="Certificate",
            body="Hello {name}", roster_format="csv", text="\n".join(lines), template_base64=self.template,
            mapping={"name": "Name", "student_id": "ID", "program": "Program"},
        )))
        self.event = event["id"]
        self.base = f"/api/events/{self.event}/roster"
        return event

    def ok(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def state(self):
        return self.ok(self.client.get(f"{self.base}/state"))

    def preview(self, command, state=None):
        return self.client.post(f"{self.base}/controls/preview", json={
            "version": (state or self.state())["version"], "command": command,
        })

    def apply(self, preview, approved=True):
        return self.client.post(f"{self.base}/previews/{preview['preview_id']}/apply", json={
            "version": preview["version"], "approved": approved,
        })

    def test_offline_correction_at_10_100_500_and_regeneration(self):
        for size in (10, 100, 500):
            with self.subTest(size=size):
                event = self.import_roster(size)
                before = self.state()
                selected = [before["rows"][i]["recipient_id"] for i in (0, 1, size - 1)]
                request = dict(action="correct", participant_ids=selected, field="program", value="BSAI")
                preview = self.ok(self.preview(request, before))
                self.assertEqual(preview["counts"], dict(added=0, removed=0, updated=3, visible=size, total=size))
                self.assertEqual(self.state(), before)
                self.assertEqual(self.apply(preview, False).status_code, 422)
                approval = self.client.post(f"/api/events/{self.event}/approve", json={"mode": "simulated"})
                self.assertEqual(approval.status_code, 200, approval.text)
                self.ok(self.apply(preview))
                self.assertEqual(self.preview(request, before).status_code, 409)
                self.assertEqual(self.apply(preview).status_code, 409)
                loaded = self.ok(self.client.get(f"/api/events/{self.event}"))
                self.assertEqual(len(loaded["recipients"]), size)
                for row in loaded["recipients"]:
                    if row["database_id"] in selected:
                        self.assertEqual(row["program"], "BSAI")
                        self.assertTrue(self.client.get(row["pdf_url"]).content.startswith(b"%PDF"))
                        eml = self.client.get(row["eml_url"])
                        self.assertEqual(eml.status_code, 200, eml.text)
                        message = BytesParser(policy=policy.default).parsebytes(eml.content)
                        self.assertEqual(str(message["To"]), f"bsai{row['student_id']}@example.org")
                with closing(database.connect()) as db:
                    approvals = dict(db.execute("SELECT recipient_id,approval_hash FROM delivery WHERE mode='simulated' "
                                               "AND recipient_id IN (SELECT id FROM recipients WHERE event_id=?)",
                                               (self.event,)))
                self.assertTrue(all(approvals[rid] is None for rid in selected))
                self.assertTrue(approvals[event["recipients"][2]["database_id"]])

    def test_read_only_conflicts_and_exact_selection_with_duplicate_student_ids(self):
        self.import_roster(10, duplicates=True)
        first = self.state()
        self.assertEqual(self.state(), first)
        conflict = next(entry for entry in first["conflicts"] if entry["field"] == "student_id")
        self.assertEqual(conflict["value"], "00000")
        left, right = conflict["participants"]
        command = dict(action="correct", participant_ids=[right["recipient_id"]], field="name", value="Exact New Name")
        preview = self.ok(self.preview(command))
        names = {row["recipient_id"]: row["name"] for row in preview["after"]}
        self.assertEqual(names[left["recipient_id"]], left["name"])
        self.assertEqual(names[right["recipient_id"]], "Exact New Name")
        command["participant_ids"].append(left["recipient_id"])
        self.assertEqual(self.preview(command).status_code, 422)
        command["participant_ids"] = [999999]
        self.assertEqual(self.preview(command).status_code, 422)
        other = self.client.get(f"{self.base}/state", headers={"sec-fetch-site": "cross-site"})
        self.assertEqual(other.status_code, 403)

    def test_archive_add_normalize_and_undo_after_reopening_client(self):
        self.import_roster(10)
        state = self.state()
        ids = [row["recipient_id"] for row in state["rows"][:2]]
        with self.assertRaises(PlanError):
            compile_command(ParticipantSelector(participant_ids=ids))
        archive = dict(action="archive", participant_ids=ids)
        self.assertEqual(self.preview(archive).status_code, 422)
        self.assertEqual(self.preview({**archive, "confirmed_intent": False}).status_code, 422)
        self.ok(self.apply(self.ok(self.preview({**archive, "confirmed_intent": True}))))
        with TestClient(main.app, base_url="http://127.0.0.1") as reopened:
            saved = self.ok(reopened.get(f"{self.base}/state"))
            self.assertEqual(len(saved["rows"]), 8)
            self.ok(reopened.post(f"{self.base}/revisions/{saved['undo_revision']}/undo", json={
                "approved": True, "version": saved["version"],
            }))
        self.assertEqual(self.state()["rows"], state["rows"])
        normalize = dict(action="normalize", participant_ids=ids, fields=["name_capitalization"])
        preview = self.ok(self.preview(normalize))
        self.assertEqual(preview["counts"]["updated"], 2)
        self.ok(self.apply(preview))
        additions = dict(action="add", participants=[{"name": "New Person", "student_id": "01000", "program": "BSCS"},
                                                      {"name": "Another Person", "student_id": "01001"}])
        preview = self.ok(self.preview(additions))
        self.assertEqual(preview["counts"]["added"], 2)
        self.ok(self.apply(preview))
        self.assertEqual([row["student_id"] for row in self.state()["rows"][-2:]], ["01000", "01001"])

    def test_legacy_form_and_new_actions_are_served_together(self):
        page = self.client.get("/").text
        for label in ("Correct data", "Add participants", "Find duplicates", "Filter and sort",
                      "Normalize data", "Archive participants", "Save and regenerate", "Connect Gmail"):
            self.assertIn(label, page)
        self.assertNotIn("compile_intents", page)
