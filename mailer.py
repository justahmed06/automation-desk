"""Gmail authorization and delivery."""
import base64
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
import database

CREDENTIALS = Path(os.environ.get('DESK_CREDENTIALS_DIR') or Path(__file__).resolve().parent / 'credentials') / 'credentials.json'
BUNDLED_CLIENT = Path(__file__).resolve().parent / 'assets' / 'gmail-oauth-client.json'
TOKEN = CREDENTIALS.parent / 'token-send.json'
SCOPES = ['openid', 'https://www.googleapis.com/auth/userinfo.email', 'https://www.googleapis.com/auth/gmail.send']
USERINFO = 'https://openidconnect.googleapis.com/v1/userinfo'
oauth_lock = Lock()

class DefiniteFailure(Exception):
    pass

class GmailConnectionError(ValueError):
    pass

def content_hash(message_bytes):
    return hashlib.sha256(message_bytes).hexdigest()

def _desktop_client():
    path = CREDENTIALS if CREDENTIALS.is_file() else BUNDLED_CLIENT
    if not path.is_file():
        raise GmailConnectionError(f'Gmail setup is missing. Place your Google Desktop OAuth file at {CREDENTIALS}.')
    try:
        config = json.loads(path.read_text(encoding='utf-8-sig'))
        if not config['installed']['client_id']:
            raise ValueError
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise GmailConnectionError('Gmail setup needs a valid Google Desktop OAuth client file.') from exc
    return config

def _save_token(creds):
    TOKEN.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=TOKEN.parent) as directory:
        temp_path = Path(directory) / TOKEN.name
        temp_path.write_text(creds.to_json(), encoding='utf-8')
        temp_path.replace(TOKEN)

def _exact_scopes(scopes):
    if not isinstance(scopes, (list, tuple, set)) or not all(isinstance(scope, str) for scope in scopes):
        return False
    # Google may express the OpenID email scope with its short name.
    normalized = {SCOPES[1] if scope == 'email' else scope for scope in scopes}
    return normalized == set(SCOPES)

def _verify_identity(creds, expected):
    from google.auth.transport.requests import AuthorizedSession

    with AuthorizedSession(creds) as session:
        response = session.get(USERINFO, timeout=10)
        if response.status_code in (401, 403):
            raise GmailConnectionError('Gmail authorization is no longer usable. Choose Switch Gmail account to reconnect.')
        response.raise_for_status()
        identity = response.json()
    account = identity.get('email', '')
    if (identity.get('email_verified') is not True or not isinstance(account, str)
            or account.casefold() != expected.strip().casefold()):
        raise GmailConnectionError(
            f'The connected Google account does not match {expected}. Choose Switch Gmail account and select the event sender.'
        )
    return account

def gmail_service(expected, *, connect=False, switch_account=False):
    """Return a Gmail client and the verified identity of those same credentials."""
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    with oauth_lock:
        config = _desktop_client()
        creds = None
        if TOKEN.is_file() and not switch_account:
            try:
                saved = json.loads(TOKEN.read_text(encoding='utf-8'))
                if (saved['client_id'] == config['installed']['client_id']
                        and _exact_scopes(saved['scopes'])):
                    creds = Credentials.from_authorized_user_info(saved, scopes=SCOPES)
                    if not creds.valid:
                        creds.refresh(Request())
                    if creds.granted_scopes is not None and not _exact_scopes(creds.granted_scopes):
                        creds = None
            except (OSError, ValueError, TypeError, KeyError, RefreshError):
                creds = None
        if creds is None:
            if not connect:
                raise GmailConnectionError('Connect Gmail again before approving or sending.')
            flow = InstalledAppFlow.from_client_config(config, SCOPES, autogenerate_code_verifier=True)
            creds = flow.run_local_server(
                host='127.0.0.1', port=0, timeout_seconds=120,
                authorization_prompt_message='Finish connecting Gmail in your browser.',
                login_hint=expected, prompt='select_account consent',
            )
        granted = creds.granted_scopes
        if granted is not None and not _exact_scopes(granted):
            raise GmailConnectionError('Google granted a different set of permissions. Revoke the previous grant and reconnect Gmail.')
        try:
            account = _verify_identity(creds, expected)
        except RefreshError as exc:
            raise GmailConnectionError('Gmail authorization expired or was revoked. Choose Switch Gmail account to reconnect.') from exc
        service = build('gmail', 'v1', credentials=creds, cache_discovery=False)
        _save_token(creds)
        return service, account

def gmail_dispatch(service, message):
    raw = base64.urlsafe_b64encode(message).decode('ascii')
    return service.users().messages().send(userId='me', body={'raw': raw}).execute()['id']

def dispatch(db, recipient_id, mode, message, sender, authenticated, transport):
    if authenticated.strip().casefold() != sender.strip().casefold():
        raise ValueError('Authenticated account does not match event sender')
    digest = content_hash(message)
    if not database.claim(db, recipient_id, mode, digest):
        return False
    try:
        message_id = transport(message)
        if not message_id:
            raise RuntimeError('Missing message ID')
        state, detail = 'SENT', None
    except DefiniteFailure as exc:
        state, detail, message_id = 'FAILED', str(exc), None
    except Exception:
        state, detail, message_id = 'NEEDS_RECONCILIATION', 'Dispatch outcome unknown', None
    with db:
        db.execute('UPDATE delivery SET state=?,message_id=? WHERE recipient_id=? AND mode=? AND state=\'IN_FLIGHT\'', (state, message_id, recipient_id, mode))
        db.execute('INSERT INTO attempts(recipient_id,mode,state,detail) VALUES(?,?,?,?)', (recipient_id, mode, state, detail))
    return state
