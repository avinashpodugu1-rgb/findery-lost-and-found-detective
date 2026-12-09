"""Short-lived, browser-isolated workspaces for the public contest demo."""

import shutil
import threading
import time
from dataclasses import dataclass

from . import demo
from .store import Problem, Store, new_id
from .workflow import Workflow

WORKSPACE_SECONDS = 4 * 3600


@dataclass
class Workspace:
    workflow: Workflow
    active_at: float


class HostedWorkspaces:
    def __init__(self, path, capacity=64, encoders=None):
        self.path = path
        self.encoders = encoders
        self.capacity = capacity
        self.entries = {}
        self.lock = threading.Lock()

    def create(self):
        with self.lock:
            now = time.monotonic()
            stale = [identifier for identifier, item in self.entries.items()
                     if now - item.active_at >= WORKSPACE_SECONDS]
            for identifier in stale:
                shutil.rmtree(self.path / identifier)
                del self.entries[identifier]
            if len(self.entries) >= self.capacity:
                raise Problem(503, "All hosted demo spaces are in use. Try again later.")
            identifier = new_id() + new_id()
            folder = self.path / identifier
            try:
                workflow = Workflow(Store(folder / "workspace.sqlite3"), self.encoders)
                workflow.store.set_mode("demo")
                demo.seed(workflow)
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            self.entries[identifier] = Workspace(workflow, time.monotonic())
            return identifier, workflow

    def get(self, identifier):
        if identifier is None:
            return None
        with self.lock:
            item = self.entries.get(identifier)
            now = time.monotonic()
            if item is None or now - item.active_at >= WORKSPACE_SECONDS:
                return None
            item.active_at = now
            return item.workflow
