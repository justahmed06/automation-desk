"""Delivery building blocks. The UI and reconciliation workflow are not implemented."""
import base64
import hashlib
import os
from pathlib import Path
import database

CREDENTIALS = Path(os.environ.get('DESK_CREDENTIALS_DIR') or Path(__file__).resolve().parent / 'credentials') / 'credentials.json'
TOKEN = CREDENTIALS.parent / 'token.json'
SCOPES = ['https://www.googleapis.com/auth/gmail.send', 'https://www.googleapis.com/auth/gmail.readonly']

class DefiniteFailure(Exception):
    pass

def content_hash(message_bytes):
    return hashlib.sha256(message_bytes).hexdigest()

def gmail_service():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), SCOPES).run_local_server(port=0)
        TOKEN.parent.mkdir(parents=True, exist_ok=True)
        TOKEN.write_text(creds.to_json(), encoding='utf-8')
    return build('gmail', 'v1', credentials=creds, cache_discovery=False)

def verify_account(service, expected):
    account = service.users().getProfile(userId='me').execute()['emailAddress']
    if account.casefold() != expected.strip().casefold():
        raise ValueError('Authenticated Gmail account does not match event sender')
    return account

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
