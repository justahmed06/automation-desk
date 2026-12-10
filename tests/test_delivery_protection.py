import base64
from contextlib import closing
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

import database
import main


class DeliveryProtectionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict('os.environ', {'DESK_DB_PATH': str(root / 'desk.db')}))
        self.enterContext(patch.object(main, 'OUTPUT_ROOT', root / 'output'))
        self.client = self.enterContext(TestClient(main.app, base_url='http://127.0.0.1'))
        image = io.BytesIO()
        Image.new('RGB', (120, 80), 'white').save(image, 'PNG')
        self.event = self.client.post('/api/events', json={
            'name': 'Delivery safety fixture', 'sender': 'owner@example.invalid', 'subject': 'Certificate',
            'body': 'Hello {name}', 'roster_format': 'csv',
            'text': 'Name,ID,Program\n' + '\n'.join(f'Participant {n},{n:04d},BSCS' for n in range(1, 6)),
            'mapping': {'name': 'Name', 'student_id': 'ID', 'program': 'Program'},
            'template_base64': base64.b64encode(image.getvalue()).decode(),
        }).json()
        self.base = f'/api/events/{self.event["id"]}'
        self.rows = self.event['recipients']
        self.protected = dict(zip([row['database_id'] for row in self.rows],
                                  [('live', 'SENT'), ('live', 'IN_FLIGHT'), ('live', 'NEEDS_RECONCILIATION'),
                                   ('simulated', 'IN_FLIGHT')]))
        response = self.client.post(f'{self.base}/approve', json={'mode': 'simulated'})
        self.assertEqual(response.status_code, 200)
        with closing(database.connect()) as db, db:
            for rid, (mode, state) in self.protected.items():
                db.execute('UPDATE delivery SET state=?,message_id=? WHERE recipient_id=? AND mode=?',
                           (state, 'test-delivery-id' if state == 'SENT' else None, rid, mode))
                db.execute('INSERT INTO attempts(recipient_id,mode,state,detail) VALUES(?,?,?,?)',
                           (rid, mode, state, 'synthetic delivery history'))

    def records(self, ids):
        with closing(database.connect()) as db:
            return {table: [tuple(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY rowid')
                            if row[key] in ids]
                    for table, key in (('recipients', 'id'), ('delivery', 'recipient_id'), ('attempts', 'recipient_id'))}

    def artifacts(self, row):
        pdf, eml = (self.client.get(row[key]) for key in ('pdf_url', 'eml_url'))
        self.assertEqual((pdf.status_code, eml.status_code), (200, 200))
        return pdf.content, eml.content

    def correction(self, row, name='Changed name'):
        return self.client.put(f'/api/recipients/{row["database_id"]}', json={
            'name': name, 'student_id': row['student_id'], 'program': row['program'],
        })

    def test_del_03_review_cannot_change_any_protected_participant_or_artifact(self):
        protected_rows = self.rows[:4]
        before = self.records(self.protected)
        files = [self.artifacts(row) for row in protected_rows]
        for row in protected_rows:
            with self.subTest(student_id=row['student_id']):
                response = self.correction(row)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertIn('live delivery history or an in-flight attempt', response.text)
        self.assertEqual(self.records(self.protected), before)
        self.assertEqual([self.artifacts(row) for row in protected_rows], files)
        updated = self.correction(self.rows[4])
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertIn(b'Changed name', self.artifacts(updated.json()['recipients'][4])[0])
        self.assertEqual(self.records(self.protected), before)
        self.assertEqual([self.artifacts(row) for row in protected_rows], files)

    def test_del_04_mixed_batch_regenerates_eligible_artifacts_only(self):
        files = [self.artifacts(row) for row in self.rows]
        before = self.records(self.protected)
        response = self.client.put(f'{self.base}/placement', json={**self.event['placement'], 'font': 'Courier-Bold'})
        self.assertEqual(response.status_code, 200, response.text)
        updated = response.json()
        self.assertEqual(updated['placement']['font'], 'Courier-Bold')
        after = [self.artifacts(row) for row in updated['recipients']]
        self.assertEqual(after[:4], files[:4])
        self.assertNotEqual(after[4][0], files[4][0])
        self.assertNotEqual(after[4][1], files[4][1])
        self.assertEqual(self.records(self.protected), before)
        for row, (pdf, eml) in zip(self.rows, files):
            self.assertEqual(Path(row['pdf_path']).read_bytes(), pdf)
            self.assertEqual(Path(row['eml_path']).read_bytes(), eml)
        eligible = self.rows[4]['database_id']
        with closing(database.connect()) as db:
            self.assertIsNone(db.execute("SELECT approval_hash FROM delivery WHERE recipient_id=? AND mode='simulated'",
                                         (eligible,)).fetchone()[0])

    def test_mixed_roster_archive_rejects_atomically_and_exposes_lock_reason(self):
        state = self.client.get(f'{self.base}/roster/state').json()
        self.assertEqual(state['rows'][0]['delivery_protection'], 'Sent live')
        self.assertIsNone(state['rows'][-1]['delivery_protection'])
        response = self.client.post(f'{self.base}/roster/controls/preview', json={
            'version': state['version'], 'command': {'action': 'archive', 'confirmed_intent': True,
                                                     'participant_ids': [state['rows'][i]['recipient_id'] for i in (0, 4)]},
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get(f'{self.base}/roster/state').json(), state)

    def test_missing_protected_preview_and_event_deletion_cannot_destroy_delivery(self):
        before = self.records(self.protected)
        self.assertEqual(self.client.delete(self.base).status_code, 409)
        row = self.rows[0]
        pdf = Path(row['pdf_path'])
        pdf.unlink()
        self.assertEqual(self.client.get(row['pdf_url']).status_code, 409)
        self.assertFalse(pdf.exists())
        self.assertTrue(Path(row['eml_path']).is_file())
        self.assertEqual(self.records(self.protected), before)

    def test_completed_attempt_protects_history_even_if_current_row_is_pending(self):
        eligible = self.rows[-1]
        with closing(database.connect()) as db, db:
            db.execute("INSERT INTO attempts(recipient_id,mode,state) VALUES(?,'live','SENT')",
                       (eligible['database_id'],))
        self.assertEqual(self.correction(eligible).status_code, 409)
        result = self.client.put(f'{self.base}/placement', json={**self.event['placement'], 'font': 'Courier-Bold'})
        self.assertEqual(result.status_code, 409)

    def test_add_03_returns_plain_language_student_id_validation(self):
        state = self.client.get(f'{self.base}/roster/state').json()
        response = self.client.post(f'{self.base}/roster/controls/preview', json={
            'version': state['version'], 'command': {'action': 'add', 'participants': [
                {'name': 'Fixture name', 'student_id': 'A/B', 'program': 'BSCS'},
            ]},
        })
        self.assertEqual(response.status_code, 422)
        issue, = response.json()['detail']
        self.assertEqual(issue['loc'][-1], 'student_id')
        self.assertIn('Student ID contains an invalid character', issue['msg'])
        self.assertIn('letters, digits, periods, hyphens or underscores', issue['msg'])
        self.assertNotIn('pattern', issue['msg'])
