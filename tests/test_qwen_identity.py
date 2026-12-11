import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from qwen_extractor import validate


class QwenIdentityTests(unittest.TestCase):
    roster = [
        {'database_id': 1, 'name': 'Mira Vale', 'student_id': '00124', 'program': 'BSCS'},
        {'database_id': 2, 'name': 'Nora Finch', 'student_id': '00205', 'program': 'BSSE'},
    ]

    def test_conflicting_name_and_student_id_require_clarification(self):
        note = 'Mira Vale, ID 00205: BSAI'
        result = validate(note, {'name': 'Mira Vale', 'student_id': '00205', 'program': 'BSAI'}, self.roster)
        self.assertIsNone(result['match'])
        self.assertEqual(result['proposal'], {'name': None, 'student_id': None, 'program': None})
        self.assertIn('different participants', result['clarification'])

    def test_conflict_is_rejected_if_the_model_omits_either_identifier(self):
        note = 'Mira Vale, student ID: 00205, change program to BSAI'
        for raw in ({'student_id': '00205'}, {'name': 'Mira Vale'}, {'name': 'Nora Finch', 'student_id': '00205'}):
            with self.subTest(raw=raw):
                result = validate(note, raw, self.roster)
                self.assertIsNone(result['match'])
                self.assertIn('different participants', result['clarification'])

    def test_two_labeled_ids_require_clarification(self):
        result = validate('ID 00124 or ID 00205: BSAI', {'student_id': '00124'}, self.roster)
        self.assertIsNone(result['match'])
        self.assertIn('multiple student IDs', result['clarification'])

    def test_plain_name_mismatch_does_not_authorize_a_rename(self):
        result = validate('Ivy Keene, ID 00205: BSCS', {'name': 'Ivy Keene', 'student_id': '00205'}, self.roster)
        self.assertIsNone(result['match'])
        self.assertIn('explicitly state the intended new name', result['clarification'])

    def test_explicit_new_name_for_one_known_id_is_preserved(self):
        for note in ('Correct the name for student ID 00205 to Nora Flinch.',
                     'Rename Nora Finch to Nora Flinch, ID 00205.'):
            with self.subTest(note=note):
                result = validate(note, {'name': 'Nora Flinch', 'student_id': '00205'}, self.roster)
                self.assertEqual(result['match'], self.roster[1])
                self.assertEqual(result['proposal']['name'], 'Nora Flinch')
                self.assertEqual(result['proposal']['student_id'], '00205')
                self.assertIsNone(result['clarification'])

    def test_explicit_rename_cannot_reuse_a_different_participants_name(self):
        note = 'Change the name for ID 00205 to Mira Vale.'
        result = validate(note, {'name': 'Mira Vale', 'student_id': '00205'}, self.roster)
        self.assertIsNone(result['match'])
        self.assertIn('different participants', result['clarification'])

    def test_another_names_substring_does_not_block_an_explicit_rename(self):
        first_name = {'database_id': 3, 'name': 'Nora', 'student_id': '00301'}
        result = validate('Set the name for ID 00205 to Nora Flinch.', {'name': 'Nora Flinch'},
                          self.roster + [first_name])
        self.assertEqual(result['match'], self.roster[1])
        self.assertEqual(result['proposal']['name'], 'Nora Flinch')

    def test_rename_cannot_name_another_participant_as_its_subject(self):
        result = validate('Rename Mira Vale, ID 00205, to Nora Flinch.', {'name': 'Nora Flinch'}, self.roster)
        self.assertIsNone(result['match'])
        self.assertIn('different participants', result['clarification'])

    def test_fabricated_replacement_name_is_rejected(self):
        note = 'Correct the name for ID 00205 to Nora Flinch.'
        result = validate(note, {'name': 'Nora Ford', 'student_id': '00205'}, self.roster)
        self.assertIsNone(result['match'])
        self.assertIn('explicitly state the intended new name', result['clarification'])

    def test_existing_name_and_id_matching_and_name_only_lookup_still_work(self):
        for note, raw_id in (('Nora Finch, ID 00205: BSCS', '00205'), ('Nora Finch: BSCS', None)):
            with self.subTest(note=note):
                result = validate(note, {'name': 'Nora Finch', 'student_id': raw_id, 'program': 'BSCS'}, self.roster)
                self.assertEqual(result['match'], self.roster[1])
                self.assertEqual(result['proposal'], {'name': 'Nora Finch', 'student_id': '00205', 'program': 'BSCS'})
                self.assertIsNone(result['clarification'])

    def test_explicit_id_can_disambiguate_a_shared_name(self):
        second_mira = {'database_id': 3, 'name': 'Mira Vale', 'student_id': '00301'}
        result = validate('Mira Vale, ID 00301: BSSE', {'name': 'Mira Vale', 'program': 'BSSE'},
                          self.roster + [second_mira])
        self.assertEqual(result['match'], second_mira)
        self.assertEqual(result['proposal']['student_id'], '00301')
        self.assertIsNone(result['clarification'])

    def test_proposal_endpoint_returns_clarification_without_changing_roster(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict('os.environ', {'DESK_DB_PATH': str(folder / 'desk.db')}))
        self.enterContext(patch.object(main, 'OUTPUT_ROOT', folder / 'output'))
        client = self.enterContext(TestClient(main.app, base_url='http://127.0.0.1'))
        template = Path(__file__).resolve().parents[1] / 'assets' / 'automation-desk.png'
        created = client.post('/api/events', json={
            'name': 'Synthetic Qwen correction', 'sender': 'sender@example.org', 'subject': 'Fixture',
            'body': 'Hello {name}', 'roster_format': 'csv',
            'text': 'Name,ID,Program\nMira Vale,00124,BSCS\nNora Finch,00205,BSSE',
            'mapping': {'name': 'Name', 'student_id': 'ID', 'program': 'Program'},
            'template_base64': base64.b64encode(template.read_bytes()).decode(),
        })
        self.assertEqual(created.status_code, 200, created.text)
        event = created.json()
        raw = {'name': 'Mira Vale', 'student_id': '00205', 'program': 'BSAI'}
        response = BytesIO(json.dumps({'message': {'content': json.dumps(raw)}}).encode())
        with patch('qwen_extractor.urlopen', return_value=response):
            proposal = client.post(f"/api/qwen/{event['id']}/proposal", json={'note': 'Mira Vale, ID 00205: BSAI'})
        self.assertEqual(proposal.status_code, 200, proposal.text)
        self.assertIsNone(proposal.json()['validated']['match'])
        self.assertIn('different participants', proposal.json()['validated']['clarification'])
        self.assertEqual(client.get(f"/api/events/{event['id']}").json(), event)
