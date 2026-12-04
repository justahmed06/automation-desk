import base64
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import chdir, closing
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image

import database
import main


class OutputFileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.batch = self.root / "batch"
        self.batch.mkdir()
        self.outside = self.root / "batch-backup"
        self.outside.mkdir()

    def test_relative_batch_resolves_to_an_absolute_path(self):
        with chdir(self.root):
            path = main._output_file({"output_dir": "batch"}, "Certificates", "participant.pdf")
        self.assertEqual(path, self.batch / "Certificates" / "participant.pdf")

    def test_rejects_traversal_and_absolute_paths_outside_batch(self):
        attempts = (
            ("..", "batch-backup/participant.pdf"),
            ("Certificates", "../../batch-backup/participant.pdf"),
            ("Certificates", str(self.outside / "participant.pdf")),
        )
        for folder, filename in attempts:
            with self.subTest(folder=folder, filename=filename):
                self.assert_outside_batch(folder, filename)

    def test_rejects_directory_link_escape(self):
        link = self.batch / "Certificates"
        self.make_directory_link(link)
        self.assert_outside_batch("Certificates", "participant.pdf")

    def test_rejects_an_event_batch_redirected_to_another_directory(self):
        event_dir = self.root / "Demo-1"
        event_dir.mkdir()
        self.make_directory_link(event_dir / "batch-001")
        with patch.object(main, "OUTPUT_ROOT", self.root), self.assertRaises(HTTPException) as raised:
            main._settings({"id": 1, "name": "Demo", "settings": "{}"})
        self.assertEqual(raised.exception.status_code, 409)

    def make_directory_link(self, link):
        try:
            link.symlink_to(self.outside, target_is_directory=True)
        except OSError as exc:
            if os.name != "nt" or getattr(exc, "winerror", None) not in {5, 1314}:
                raise
            # Windows supports directory junctions without symlink privileges.
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(self.outside)],
                           check=True, capture_output=True)
        self.assertEqual(link.resolve(), self.outside)

    def assert_outside_batch(self, folder, filename):
        with self.assertRaises(HTTPException) as raised:
            main._output_file({"output_dir": str(self.batch)}, folder, filename)
        self.assertEqual(raised.exception.status_code, 409)


class PortableCertificateTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Old Workspace"
        workspace.mkdir()
        self.enterContext(patch.dict("os.environ", {"DESK_DB_PATH": str(workspace / "desk.db")}))
        self.output = workspace / "output"
        self.enterContext(patch.object(main, "OUTPUT_ROOT", self.output))
        image = io.BytesIO()
        Image.new("RGB", (320, 200), "white").save(image, format="PNG")
        self.event = main.create_event(main.EventImport(
            name="Fiction Workshop", sender="owner@example.org", subject="Certificate",
            body="Hello {name}", roster_format="csv", text="Name,ID,Program\nAlex,001,CS\nSam,002,CS\n",
            mapping={"name": "Name", "student_id": "ID", "program": "Program"},
            template_base64=base64.b64encode(image.getvalue()).decode("ascii"),
        ))
        self.event_id = self.event["id"]
        self.recipient = self.event["recipients"][0]
        self.rid = self.recipient["database_id"]
        self.approval = main.ApprovalRequest(mode="simulated")
        self.send = main.SendRequest(mode="simulated")

    def test_moved_batch_keeps_previews_and_existing_approval(self):
        self.assertEqual(main.approve_event(self.event_id, self.approval)["approved"], 2)
        moved = self.output.parent.parent / "New Workspace" / "output"
        shutil.copytree(self.output, moved)
        main.OUTPUT_ROOT = moved
        template = Path(main.event_file(self.event_id, "template", "template.png").path)
        pdf = Path(main.recipient_pdf(self.event_id, self.rid).path)
        self.assertTrue(template.is_relative_to(moved))
        self.assertTrue(pdf.is_relative_to(moved))
        self.assertEqual(pdf.read_bytes(), Path(self.recipient["pdf_path"]).read_bytes())
        self.assertEqual(main.send_event(self.event_id, self.send)["results"]["SENT"], 2)
        self.assertEqual(main.send_event(self.event_id, self.send)["results"]["SKIPPED"], 2)

    def test_flat_layout_recreates_missing_pdf_under_current_root(self):
        batch = Path(self.event["settings"]["output_dir"])
        shutil.copytree(batch, batch.parent, dirs_exist_ok=True)
        shutil.rmtree(batch)
        expected = batch.parent / "Certificates" / self.recipient["certificate"]
        expected.unlink()
        with closing(database.connect()) as db, db:
            self.recipient["pdf_path"] = r"C:\Old Workspace\output\Certificates" + "\\" + expected.name
            db.execute("UPDATE recipients SET data=? WHERE id=?", (json.dumps(self.recipient), self.rid))
        self.assertEqual(Path(main.recipient_pdf(self.event_id, self.rid).path), expected)
        self.assertTrue(expected.read_bytes().startswith(b"%PDF"))

    def test_rename_regenerates_pdf_attachment_and_invalidates_approval(self):
        main.approve_event(self.event_id, self.approval)
        peer = self.event["recipients"][1]
        peer_pdf = Path(peer["pdf_path"])
        peer_bytes = peer_pdf.read_bytes()
        changed = main.update_recipient(self.rid, main.RecipientUpdate(
            name="Sam", student_id="001", program="CS",
        ))["recipients"][0]
        new_pdf = Path(changed["pdf_path"])
        self.assertIn("Sam", new_pdf.name)
        self.assertNotEqual(new_pdf.name, peer_pdf.name)
        self.assertEqual(peer_pdf.read_bytes(), peer_bytes)
        self.assertIn(b"Fiction Workshop | Sam", new_pdf.read_bytes())
        email = BytesParser(policy=policy.default).parsebytes(Path(changed["eml_path"]).read_bytes())
        attachment, = email.iter_attachments()
        self.assertEqual(attachment.get_filename(), new_pdf.name)
        self.assertEqual(attachment.get_payload(decode=True), new_pdf.read_bytes())
        self.assertIn("Hello Sam", email.get_body().get_content())
        self.assertEqual(main.send_event(self.event_id, self.send)["results"]["SENT"], 1)
        with closing(database.connect()) as db:
            row = db.execute("SELECT state,approval_hash FROM delivery WHERE recipient_id=? AND mode='simulated'",
                             (self.rid,)).fetchone()
            self.assertEqual(tuple(row), ("PENDING", None))

    def test_missing_template_has_clear_error(self):
        Path(self.event["settings"]["template_path"]).unlink()
        Path(self.recipient["pdf_path"]).unlink()
        with self.assertRaises(HTTPException) as raised:
            main.recipient_pdf(self.event_id, self.rid)
        self.assertEqual(raised.exception.status_code, 404)
        self.assertIn("template is missing", raised.exception.detail)
