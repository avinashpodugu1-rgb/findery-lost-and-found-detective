"""Persist isolated demo workspaces across single-request hosting processes."""

import hmac
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from . import demo
from .hosting import WORKSPACE_SECONDS
from .store import Store, epoch, new_id
from .workflow import Workflow

WORKSPACE_ID = r"[a-f0-9]{48}"
MAX_SNAPSHOT_BYTES = 6 * 1024 * 1024


class PersistentWorkspace:
    """Rehydrate a single SQLite snapshot and commit changes with a version check."""

    def __init__(self, directory, storage, key, *, encoders=None):
        self.file = Path(directory) / "workspace.sqlite3"
        self.storage = storage
        self.key = key
        self.encoders = encoders
        self.identifier = None
        self.etag = None
        self.flow = None

    def start(self, identifier):
        instance_key = hmac.digest(self.key, ("findery-demo:" + identifier).encode(), "sha256")
        self.file.with_name(self.file.name + ".key").write_bytes(instance_key)
        store = Store(self.file)
        store.set_mode("demo")
        self.identifier = identifier
        self.flow = Workflow(store, self.encoders)
        return self.flow

    def get(self, identifier):
        if not identifier or not re.fullmatch(WORKSPACE_ID, identifier):
            return None
        result = self.storage.read(identifier)
        if result is None:
            return None
        content, self.etag = result
        self.file.write_bytes(content)
        flow = self.start(identifier)
        with flow.store.connection() as conn:
            expires = conn.execute("SELECT value FROM settings WHERE name = 'hosted_expires'").fetchone()
        if not expires or int(expires[0]) <= epoch():
            self.flow = None
            return None
        return flow

    def create(self):
        self.file.unlink(missing_ok=True)
        self.etag = None
        identifier = new_id() + new_id()
        flow = self.start(identifier)
        with flow.store.connection(write=True) as conn:
            conn.execute("INSERT INTO settings VALUES ('hosted_expires', ?)",
                         (str(epoch() + WORKSPACE_SECONDS),))
        demo.seed(flow)
        return identifier, flow

    def save(self):
        if self.flow is None:
            return False
        with closing(sqlite3.connect(self.file, isolation_level=None)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        self.etag = self.storage.write(self.identifier, self.file.read_bytes(), self.etag)
        return True
