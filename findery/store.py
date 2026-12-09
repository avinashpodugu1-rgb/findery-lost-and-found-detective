"""SQLite schema, transaction handling, and credential primitives."""

import base64
import contextlib
import hashlib
import hmac
import os
import secrets
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
    secret TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('member','staff'))
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL CHECK (kind IN ('lost','found')),
    category TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL, zone TEXT NOT NULL,
    event_at INTEGER NOT NULL, created INTEGER NOT NULL, terms TEXT NOT NULL,
    visual TEXT, photo BLOB,
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','reserved','recovered'))
);
CREATE INDEX IF NOT EXISTS report_candidates ON reports(category, kind, state, event_at);
CREATE INDEX IF NOT EXISTS report_owner ON reports(user_id, created DESC);
CREATE TABLE IF NOT EXISTS proof (
    report_id TEXT NOT NULL REFERENCES reports(id), slot INTEGER NOT NULL, question TEXT NOT NULL,
    answer_hashes TEXT NOT NULL, PRIMARY KEY(report_id, slot)
);
CREATE TABLE IF NOT EXISTS jobs (
    report_id TEXT PRIMARY KEY REFERENCES reports(id), queued INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY, lost_id TEXT NOT NULL REFERENCES reports(id),
    found_id TEXT NOT NULL REFERENCES reports(id), score INTEGER NOT NULL, evidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'candidate'
        CHECK (status IN ('candidate','verified','superseded','recovered')),
    created INTEGER NOT NULL, verified INTEGER, recovered INTEGER, recovered_by TEXT REFERENCES users(id),
    UNIQUE(lost_id, found_id)
);
CREATE INDEX IF NOT EXISTS match_found ON matches(found_id);
CREATE INDEX IF NOT EXISTS match_status ON matches(status, verified);
CREATE UNIQUE INDEX IF NOT EXISTS one_lost_pickup ON matches(lost_id)
    WHERE status IN ('verified','recovered');
CREATE UNIQUE INDEX IF NOT EXISTS one_found_pickup ON matches(found_id)
    WHERE status IN ('verified','recovered');
CREATE TABLE IF NOT EXISTS pickup_tokens (
    match_id TEXT PRIMARY KEY REFERENCES matches(id), nonce TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    user_id TEXT NOT NULL REFERENCES users(id), found_id TEXT NOT NULL REFERENCES reports(id),
    failures INTEGER NOT NULL, PRIMARY KEY(user_id, found_id)
);
CREATE TABLE IF NOT EXISTS notices (
    id INTEGER PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
    created INTEGER NOT NULL, seen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS notice_timeline ON notices(user_id, id DESC);
CREATE TABLE IF NOT EXISTS report_lifecycle (
    report_id TEXT PRIMARY KEY REFERENCES reports(id), expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS dismissals (
    match_id TEXT PRIMARY KEY REFERENCES matches(id), created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS disputes (
    id TEXT PRIMARY KEY, match_id TEXT UNIQUE NOT NULL REFERENCES matches(id),
    submitted_by TEXT NOT NULL REFERENCES users(id), reason TEXT NOT NULL, created INTEGER NOT NULL,
    decision TEXT CHECK (decision IN ('approve','deny')),
    resolved_by TEXT REFERENCES users(id), resolved INTEGER, note TEXT
);
CREATE INDEX IF NOT EXISTS open_disputes ON disputes(decision, created);
CREATE TABLE IF NOT EXISTS text_embeddings (
    report_id TEXT PRIMARY KEY REFERENCES reports(id), model TEXT NOT NULL, vector TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS image_embeddings (
    report_id TEXT PRIMARY KEY REFERENCES reports(id), model TEXT NOT NULL, vector TEXT NOT NULL
);
"""


class Problem(Exception):
    def __init__(self, status, message, **details):
        super().__init__(message)
        self.status = status
        self.details = details


def new_id():
    return secrets.token_hex(12)


def epoch():
    return int(time.time())


def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def password_matches(password, encoded):
    salt = bytes.fromhex(encoded.split(":", maxsplit=1)[0])
    return hmac.compare_digest(password_hash(password, salt), encoded)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def add_notice(conn, user_id, kind, title, body):
    conn.execute(
        "INSERT INTO notices (user_id, kind, title, body, created) VALUES (?, ?, ?, ?, ?)",
        (user_id, kind, title, body, epoch()),
    )


class Store:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        key_path = path.with_name(path.name + ".key")
        with contextlib.closing(sqlite3.connect(path, timeout=5)) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            has_proofs = conn.execute("SELECT EXISTS(SELECT 1 FROM proof)").fetchone()[0]
            if has_proofs and not key_path.is_file():
                raise ValueError("The instance key is missing. Restore the database's original .key file.")
        self.key = self.load_key(key_path)

    def set_mode(self, mode):
        with self.connection(write=True) as conn:
            conn.execute("INSERT OR IGNORE INTO settings VALUES ('mode', ?)", (mode,))
            current = conn.execute("SELECT value FROM settings WHERE name = 'mode'").fetchone()[0]
            if current != mode:
                raise ValueError(f"This database is assigned to {current} mode. Choose a separate database.")

    @staticmethod
    def load_key(path):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            for _ in range(10):
                key = path.read_bytes()
                if len(key) == 32:
                    return key
                time.sleep(0.02)
            raise ValueError("Invalid instance key. Restore the original key from backup.") from None
        key = secrets.token_bytes(32)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(key)
        return key

    @contextlib.contextmanager
    def connection(self, write=False):
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def signature(self, purpose, identifier, value=""):
        message = "\0".join((purpose, identifier, value)).encode()
        return hmac.digest(self.key, message, "sha256")

    def pickup_code(self, match_id, nonce=""):
        return base64.b32encode(self.signature("pickup", match_id, nonce)[:5]).decode()
