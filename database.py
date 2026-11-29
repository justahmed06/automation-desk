"""SQLite storage primitives; the delivery application is not yet complete."""
import os
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent / 'desk.db'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, name TEXT NOT NULL, sender TEXT NOT NULL, cc TEXT NOT NULL DEFAULT '', settings TEXT NOT NULL, placement TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recipients(id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES events(id), student_id TEXT NOT NULL, data TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS delivery(recipient_id INTEGER NOT NULL REFERENCES recipients(id), mode TEXT NOT NULL CHECK(mode IN ('simulated','live')), state TEXT NOT NULL CHECK(state IN ('PENDING','IN_FLIGHT','SENT','FAILED','NEEDS_RECONCILIATION')), approval_hash TEXT, message_id TEXT, PRIMARY KEY(recipient_id, mode));
CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, recipient_id INTEGER NOT NULL, mode TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, detail TEXT, FOREIGN KEY(recipient_id,mode) REFERENCES delivery(recipient_id,mode));
'''

def connect(path=None):
    if path is None:
        env_path = os.environ.get('DESK_DB_PATH')
        path = Path(env_path) if env_path else DEFAULT_DB
    db = sqlite3.connect(path, timeout=30.0, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA busy_timeout=30000;')
    db.execute('PRAGMA journal_mode=WAL;')
    db.execute('PRAGMA foreign_keys=ON;')
    db.executescript(SCHEMA)
    return db

def claim(db, recipient_id, mode, digest):
    with db:
        cur = db.execute("UPDATE delivery SET state='IN_FLIGHT' WHERE recipient_id=? AND mode=? AND state IN ('PENDING','FAILED') AND approval_hash=?", (recipient_id, mode, digest))
        if cur.rowcount:
            db.execute("INSERT INTO attempts(recipient_id,mode,state) VALUES(?,?,'IN_FLIGHT')", (recipient_id, mode))
        return cur.rowcount == 1

def recover_interrupted(db):
    with db:
        db.execute("INSERT INTO attempts(recipient_id,mode,state,detail) SELECT recipient_id,mode,'NEEDS_RECONCILIATION','Interrupted in flight' FROM delivery WHERE state='IN_FLIGHT'")
        db.execute("UPDATE delivery SET state='NEEDS_RECONCILIATION' WHERE state='IN_FLIGHT'")

def invalidate(db, recipient_id):
    with db:
        db.execute("UPDATE delivery SET approval_hash=NULL WHERE recipient_id=? AND state NOT IN ('SENT','IN_FLIGHT','NEEDS_RECONCILIATION')", (recipient_id,))
