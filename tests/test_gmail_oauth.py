import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from google.auth.exceptions import RefreshError

import database
import mailer


class GmailOAuthTests(unittest.TestCase):
    sender = 'organizer@example.org'
    client_id = 'desktop.apps.googleusercontent.com'
    readonly = 'https://www.googleapis.com/auth/gmail.readonly'

    def setUp(self):
        stack = self.enterContext(ExitStack())
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        local_client = root / 'credentials' / 'credentials.json'
        bundled_client = root / 'gmail-oauth-client.json'
        bundled_client.write_text(json.dumps({'installed': {'client_id': self.client_id}}))
        self.token = local_client.with_name('token-send.json')
        self.token.parent.mkdir()
        stack.enter_context(patch.multiple(mailer, CREDENTIALS=local_client,
                                           BUNDLED_CLIENT=bundled_client, TOKEN=self.token))
        self.flow = stack.enter_context(patch('google_auth_oauthlib.flow.InstalledAppFlow.from_client_config'))
        self.load = stack.enter_context(patch('google.oauth2.credentials.Credentials.from_authorized_user_info'))
        self.build = stack.enter_context(patch('googleapiclient.discovery.build'))
        session = stack.enter_context(patch('google.auth.transport.requests.AuthorizedSession'))
        self.response = session.return_value.__enter__.return_value.get.return_value
        self.response.status_code = 200
        self.response.json.return_value = {'email': self.sender.upper(), 'email_verified': True}
        self.creds = Mock(valid=True, granted_scopes=mailer.SCOPES)
        self.creds.to_json.return_value = json.dumps(self.saved())
        self.load.return_value = self.creds
        self.flow.return_value.run_local_server.return_value = self.creds
        self.session = session

    def saved(self, scopes=None, client_id=None):
        return {'client_id': client_id or self.client_id, 'scopes': mailer.SCOPES if scopes is None else scopes}

    def write_token(self, **kwargs):
        self.token.write_text(json.dumps(self.saved(**kwargs)))
        return self.token.read_bytes()

    def test_connection_uses_same_credentials_for_identity_and_gmail(self):
        service, email = mailer.gmail_service(self.sender, connect=True)
        self.assertEqual(email, self.sender.upper())
        self.assertIs(service, self.build.return_value)
        self.session.assert_called_once_with(self.creds)
        self.build.assert_called_once_with('gmail', 'v1', credentials=self.creds, cache_discovery=False)
        self.assertEqual(self.flow.call_args.args[1], mailer.SCOPES)
        self.assertTrue(self.flow.call_args.kwargs['autogenerate_code_verifier'])
        self.assertEqual(self.flow.return_value.run_local_server.call_args.kwargs['host'], '127.0.0.1')
        self.assertTrue(self.token.exists())

    def test_legacy_token_is_ignored_and_preserved(self):
        legacy = self.token.with_name('token.json')
        legacy.write_text('previous authorization')
        with self.assertRaisesRegex(mailer.GmailConnectionError, 'Connect Gmail'):
            mailer.gmail_service(self.sender)
        self.load.assert_not_called()
        mailer.gmail_service(self.sender, connect=True)
        self.assertEqual(legacy.read_text(), 'previous authorization')

    def test_incompatible_saved_tokens_require_reconnection(self):
        for saved in (self.saved(scopes=mailer.SCOPES + [self.readonly]),
                      self.saved(scopes=mailer.SCOPES[:-1]), self.saved(client_id='other')):
            with self.subTest(saved=saved):
                self.token.write_text(json.dumps(saved))
                with self.assertRaisesRegex(mailer.GmailConnectionError, 'Connect Gmail'):
                    mailer.gmail_service(self.sender)
        self.load.assert_not_called()
        self.flow.assert_not_called()
        self.build.assert_not_called()

    def test_revoked_cache_requires_explicit_reconnection(self):
        original = self.write_token()
        self.creds.valid = False
        self.creds.refresh.side_effect = RefreshError('revoked')
        with self.assertRaisesRegex(mailer.GmailConnectionError, 'Connect Gmail'):
            mailer.gmail_service(self.sender)
        self.assertEqual(self.token.read_bytes(), original)
        self.flow.assert_not_called()
        mailer.gmail_service(self.sender, connect=True)
        self.flow.assert_called_once()

    def test_refreshed_broader_authorization_is_rejected(self):
        self.write_token()
        self.creds.valid = False
        self.creds.refresh.side_effect = lambda request: setattr(self.creds, 'granted_scopes', mailer.SCOPES + [self.readonly])
        with self.assertRaisesRegex(mailer.GmailConnectionError, 'Connect Gmail'):
            mailer.gmail_service(self.sender)
        self.build.assert_not_called()

    def test_google_email_scope_short_name_is_accepted(self):
        self.write_token(scopes=['openid', 'email', mailer.SCOPES[-1]])
        self.creds.granted_scopes = ['openid', 'email', mailer.SCOPES[-1]]
        mailer.gmail_service(self.sender)
        self.flow.assert_not_called()

    def test_failed_switch_preserves_working_token(self):
        original = self.write_token()
        for email, verified in (('wrong@example.org', True), (self.sender, False)):
            self.response.json.return_value = {'email': email, 'email_verified': verified}
            with self.assertRaisesRegex(mailer.GmailConnectionError, 'does not match'):
                mailer.gmail_service(self.sender, connect=True, switch_account=True)
            self.assertEqual(self.token.read_bytes(), original)
        self.load.assert_not_called()
        self.build.assert_not_called()

    def test_fresh_authorization_rejects_extra_or_missing_scopes(self):
        for scopes in (mailer.SCOPES + [self.readonly], mailer.SCOPES[:-1]):
            self.creds.granted_scopes = scopes
            with self.assertRaisesRegex(mailer.GmailConnectionError, 'different set of permissions'):
                mailer.gmail_service(self.sender, connect=True)
        self.assertFalse(self.token.exists())
        self.build.assert_not_called()

    def test_userinfo_rejection_requires_reconnection(self):
        original = self.write_token()
        self.response.status_code = 401
        with self.assertRaisesRegex(mailer.GmailConnectionError, 'reconnect'):
            mailer.gmail_service(self.sender)
        self.assertEqual(self.token.read_bytes(), original)
        self.build.assert_not_called()


class DeliveryIsolationTests(unittest.TestCase):
    def test_wrong_sender_cannot_claim_and_simulation_is_separate(self):
        db = database.connect(':memory:')
        self.addCleanup(db.close)
        sender = 'organizer@example.org'
        message = b'Fictional approved message'
        with db:
            db.execute("INSERT INTO events VALUES (1, 'Demo', ?, '', '{}', '{}')", (sender,))
            db.execute("INSERT INTO recipients VALUES (1, 1, '001', '{}', 'READY', '')")
            db.executemany("INSERT INTO delivery VALUES (1, ?, 'PENDING', ?, NULL)",
                           [(mode, mailer.content_hash(message)) for mode in ('live', 'simulated')])
        transport = Mock(return_value='simulated-id')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            mailer.dispatch(db, 1, 'live', message, sender, 'wrong@example.org', transport)
        transport.assert_not_called()
        self.assertEqual(mailer.dispatch(db, 1, 'simulated', message, sender, sender, transport), 'SENT')
        self.assertFalse(mailer.dispatch(db, 1, 'simulated', message, sender, sender, transport))
        transport.assert_called_once_with(message)
        self.assertEqual(db.execute("SELECT state FROM delivery WHERE mode='live'").fetchone()[0], 'PENDING')
