"""Vercel Python handler with private Blob backing for the fictional demo."""

import json
import os
import re
import tempfile
import threading
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from .__main__ import CampusServer, Handler
from .serverside_demo import MAX_SNAPSHOT_BYTES, PersistentWorkspace
from .store import Problem, new_id

API_ROOT = "https://vercel.com/api/blob/"
API_VERSION = "13"
RATE_STATE = SimpleNamespace(quotas=defaultdict(deque), lock=threading.Lock())
TEMPORARY_STORAGE_ERROR = "Demo storage is unavailable. Try again shortly."


class PrivateBlob:
    def __init__(self, token, store=""):
        token = token.strip()
        if not store:
            found = re.fullmatch(r"vercel_blob_rw_([A-Za-z0-9]+)_[A-Za-z0-9_-]+", token)
            store = found[1] if found else ""
        store = store.removeprefix("store_")
        if not re.fullmatch(r"[A-Za-z0-9]+", store) or not re.fullmatch(r"[!-~]{16,8192}", token):
            raise Problem(503, TEMPORARY_STORAGE_ERROR)
        self.store = store
        self.auth = {"Authorization": f"Bearer {token}"}

    @staticmethod
    def path(identifier):
        return f"findery-demo/v1/{identifier}.sqlite3"

    def read(self, identifier):
        endpoint = f"https://{self.store}.private.blob.vercel-storage.com/{self.path(identifier)}?cache=0"
        request = Request(endpoint, headers=self.auth)
        try:
            with urlopen(request, timeout=9) as response:
                etag = response.headers.get("ETag")
                content = response.read(MAX_SNAPSHOT_BYTES + 1)
            if not etag or len(content) > MAX_SNAPSHOT_BYTES or not content.startswith(b"SQLite format 3\0"):
                raise Problem(503, TEMPORARY_STORAGE_ERROR)
            return content, etag
        except HTTPError as error:
            if error.code == 404:
                return None
            raise Problem(503, TEMPORARY_STORAGE_ERROR) from None
        except (URLError, TimeoutError):
            raise Problem(503, TEMPORARY_STORAGE_ERROR) from None

    def write(self, identifier, content, etag):
        if len(content) > MAX_SNAPSHOT_BYTES:
            raise Problem(409, "This workspace has reached its storage limit.")
        headers = {
            **self.auth,
            "Content-Type": "application/octet-stream",
            "x-api-version": API_VERSION,
            "x-vercel-blob-store-id": self.store,
            "x-api-blob-request-id": f"{self.store}:{new_id()}",
            "x-vercel-blob-access": "private",
            "x-content-type": "application/octet-stream",
            "x-add-random-suffix": "0",
            "x-allow-overwrite": "1" if etag else "0",
            "x-cache-control-max-age": "60",
        }
        if etag:
            headers["x-if-match"] = etag
        query = urlencode({"pathname": self.path(identifier)})
        request = Request(f"{API_ROOT}?{query}", data=content, headers=headers, method="PUT")
        try:
            with urlopen(request, timeout=12) as response:
                value = json.load(response)["etag"]
            if not value:
                raise Problem(503, TEMPORARY_STORAGE_ERROR)
            return value
        except HTTPError as error:
            try:
                code = json.loads(error.read(4096)).get("error", {}).get("code")
            except (ValueError, AttributeError):
                code = None
            if error.code in (409, 412) or code == "precondition_failed":
                raise Problem(409, "This workspace changed in another request. Refresh and retry.") from None
            raise Problem(503, TEMPORARY_STORAGE_ERROR) from None
        except (URLError, TimeoutError, ValueError, KeyError):
            raise Problem(503, TEMPORARY_STORAGE_ERROR) from None


@lru_cache(maxsize=1)
def models():
    if os.environ.get("FINDERY_VERCEL_MODELS") == "0":
        return None
    from .encoders import Encoders

    return Encoders(Path(__file__).resolve().parents[1] / "models")


def allowed_hosts():
    names = (os.environ.get(name, "") for name in
             ("VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL", "FINDERY_PUBLIC_HOST"))
    return {name.lower() for name in names if re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", name.lower())}


def configured_workspace(directory):
    secret = os.environ.get("FINDERY_STATE_KEY", "").strip()
    if not re.fullmatch(r"[a-fA-F0-9]{64}", secret):
        raise Problem(503, TEMPORARY_STORAGE_ERROR)
    blob = PrivateBlob(os.environ.get("BLOB_READ_WRITE_TOKEN", ""), os.environ.get("FINDERY_BLOB_STORE_ID", "").strip())
    return PersistentWorkspace(directory, blob, bytes.fromhex(secret), encoders=models())


def route(path):
    request = urlsplit(path)
    if request.path in ("/api/index", "/api/index.py"):
        rewritten = parse_qs(request.query).get("findery_path", ())
        if len(rewritten) == 1 and re.fullmatch(r"/[a-z0-9._/-]*", rewritten[0]):
            return rewritten[0]
    return request.path


class VercelHandler(Handler):
    def serve(self):
        original_server = self.server
        try:
            hosts = allowed_hosts()
            self.path = route(self.path)
            with tempfile.TemporaryDirectory(prefix="findery-vercel-") as directory:
                self.server = SimpleNamespace(
                    hosted=True, demo=True, workflow=None, workspaces=None, hosts=hosts,
                    origins={f"https://{host}" for host in hosts},
                    rate=lambda key, limit: CampusServer.rate(RATE_STATE, key, limit),
                )
                if self.path.startswith("/api/") and self.headers.get("Host") in hosts:
                    self.server.workspaces = configured_workspace(directory)
                super().handle_action()
        except Problem as error:
            self.json_reply({"error": str(error), **error.details}, status=error.status)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            print(f"Findery host unavailable ({type(error).__name__}).", flush=True)
            self.json_reply({"error": TEMPORARY_STORAGE_ERROR}, status=503)
        finally:
            self.server = original_server

    def reply(self, status, content, content_type, cookie=None, workspace=None):
        if (self.command == "POST" and 200 <= status < 300 and self.path != "/api/detective"
                and self.server.workspaces):
            self.server.workspaces.save()
        return super().reply(status, content, content_type, cookie, workspace)

    do_GET = do_HEAD = do_POST = serve
