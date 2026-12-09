"""Loopback HTTP entry point. Run with python -m findery."""

import argparse
import getpass
import http.cookies
import json
import os
import re
import sqlite3
import threading
import time
import tempfile
import webbrowser
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import cases, demo, evidence, intake
from .hosting import HostedWorkspaces, WORKSPACE_SECONDS
from .store import Problem, Store
from .workflow import DESK, SESSION_SECONDS, Workflow

STATIC = Path(__file__).with_name("static")
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
ID = r"[0-9a-f]{24}"
COOKIE = "findery_session"
HTTPS_COOKIE = "__Host-findery_session"
WORKSPACE_COOKIE = "__Host-findery_workspace"
LIMIT = 125_000
SECURITY_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)


class CampusServer(ThreadingHTTPServer):
    def __init__(self, port, workflow, demo_enabled, *, public_host=None, workspaces=None):
        self.workflow = workflow
        self.demo = demo_enabled
        self.workspaces = workspaces
        self.hosted = workspaces is not None
        self.quotas = defaultdict(deque)
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(16)
        super().__init__(("0.0.0.0" if self.hosted else "127.0.0.1", port), Handler)
        port = self.server_port
        self.hosts = {public_host} if self.hosted else {f"localhost:{port}", f"127.0.0.1:{port}"}
        scheme = "https" if self.hosted else "http"
        self.origins = {f"{scheme}://{host}" for host in self.hosts}

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def rate(self, key, maximum):
        now = time.monotonic()
        with self.lock:
            recent = self.quotas[key]
            while recent and recent[0] <= now - 60:
                recent.popleft()
            if len(recent) >= maximum:
                raise Problem(429, "Too many requests. Try again in one minute.")
            recent.append(now)


class Handler(BaseHTTPRequestHandler):
    server_version = "Findery"
    sys_version = ""
    timeout = 10

    def log_message(self, fmt, *args):
        """Do not record user input, cookies, or item URLs."""

    def reply(self, status, content, content_type, cookie=None, workspace=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", SECURITY_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if cookie is not None:
            lifetime = SESSION_SECONDS if cookie else 0
            name, secure = (HTTPS_COOKIE, "; Secure") if self.server.hosted else (COOKIE, "")
            self.send_header("Set-Cookie", f"{name}={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={lifetime}{secure}")
        if workspace is not None:
            self.send_header("Set-Cookie", f"{WORKSPACE_COOKIE}={workspace}; HttpOnly; SameSite=Strict; Path=/; "
                             f"Max-Age={WORKSPACE_SECONDS}; Secure")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def json_reply(self, value, status=200, cookie=None, workspace=None):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.reply(status, data, "application/json; charset=utf-8", cookie, workspace)

    def body(self):
        origins = self.headers.get_all("Origin") or []
        if len(origins) != 1 or origins[0] not in self.server.origins or self.headers.get("X-Findery") != "1":
            raise Problem(403, "Open Findery at the configured app address.")
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise Problem(415, "Send a JSON request.")
        sizes = self.headers.get_all("Content-Length") or []
        if len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,8}", sizes[0]):
            raise Problem(411, "A valid content length is required.")
        size = int(sizes[0])
        if size > LIMIT:
            raise Problem(413, "Request is too large.")
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("Incomplete request body.")
            payload = json.loads(raw.decode("utf-8"))
            json.dumps(payload, ensure_ascii=False).encode("utf-8")
        except (UnicodeError, ValueError, RecursionError):
            raise Problem(400, "Invalid JSON request.") from None
        if not isinstance(payload, dict):
            raise Problem(400, "Send a JSON object.")
        return payload

    def token(self, name):
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
            value = jar[name].value
        except (http.cookies.CookieError, KeyError):
            return None
        return value if re.fullmatch(r"[a-f0-9]{48}", value) else None

    def dispatch(self):
        if self.command in ("GET", "HEAD") and self.path == "/healthz":
            return self.json_reply({"status": "ok"})
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in self.server.hosts:
            raise Problem(403, "Use the configured app address.")
        path = urlsplit(self.path).path
        method = self.command
        if method in ("GET", "HEAD") and path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            return self.reply(200, (STATIC / filename).read_bytes(), content_type)
        hosted = self.server.hosted
        token = self.token(HTTPS_COOKIE if hosted else COOKIE)
        workspace = self.token(WORKSPACE_COOKIE) if hosted else None
        workflow = self.server.workspaces.get(workspace) if hosted else self.server.workflow

        if method == "GET" and path == "/api/bootstrap":
            encoders = self.server.workspaces.encoders if hosted else workflow.encoders
            return self.json_reply({"user": workflow.actor(token) if workflow else None, "demo": self.server.demo,
                                    "hosted": hosted, "desk": DESK, "pretrained": bool(encoders),
                                    "zones": list(evidence.ZONES), "categories": evidence.CATEGORIES,
                                    "photo_size": evidence.PHOTO_SIZE})
        payload = self.body() if method == "POST" else None
        if method == "POST" and path in ("/api/login", "/api/signup", "/api/demo"):
            if hosted and path != "/api/demo":
                raise Problem(404, "Account registration is unavailable in the public demo.")
            self.server.rate("authentication", 120 if hosted else 24)
            new_workspace = None
            if path == "/api/demo":
                role = payload.get("role")
                if not self.server.demo or not isinstance(role, str) or role not in demo.PEOPLE:
                    raise Problem(404, "Demo account unavailable.")
                if hosted and workflow is None:
                    self.server.rate("new hosted workspaces", 32)
                    new_workspace, workflow = self.server.workspaces.create()
                user = demo.demo_user(workflow.store, role)
                if user is None:
                    raise Problem(404, "Demo account unavailable.")
            else:
                user = workflow.login(payload) if path == "/api/login" else workflow.account(payload)
            return self.json_reply({"user": user}, cookie=workflow.session(user["id"], token), workspace=new_workspace)

        if method == "POST" and path == "/api/logout":
            if workflow:
                workflow.logout(token)
            return self.json_reply({"ok": True}, cookie="")
        user = workflow.actor(token) if workflow else None
        if user is None:
            raise Problem(401, "Sign in to continue.")
        if method == "GET" and path == "/api/state":
            return self.json_reply(workflow.dashboard(user))
        if method == "GET" and path == "/api/desk":
            return self.json_reply({"queue": workflow.staff_queue(user), "disputes": cases.staff_disputes(workflow, user)})
        if method == "GET" and path == "/api/analytics":
            return self.json_reply(cases.analytics(workflow, user))
        if method == "POST" and path == "/api/detective":
            self.server.rate("report drafts", 120 if hosted else 40)
            return self.json_reply(intake.draft(payload, workflow.encoders))
        if method == "POST" and path == "/api/reports":
            self.server.rate("report submission", 96 if hosted else 32)
            report_id = workflow.add_report(user, payload, max_reports=32 if hosted else None, check_duplicates=True)
            # Request-billed Cloud Run instances may suspend CPU after the reply.
            if hosted:
                while workflow.process_job():
                    pass
            return self.json_reply({"id": report_id}, status=201)
        renewal = re.fullmatch(rf"/api/reports/({ID})/renew", path)
        if method == "POST" and renewal:
            result = cases.renew(workflow, user, renewal[1])
            if hosted:
                while workflow.process_job():
                    pass
            return self.json_reply(result)
        review = re.fullmatch(rf"/api/disputes/({ID})/resolve", path)
        if method == "POST" and review:
            workflow.require_staff(user)
            self.server.rate("desk review decisions", 24)
            result = cases.resolve_dispute(workflow, user, review[1], payload)
            if hosted:
                while workflow.process_job():
                    pass
            return self.json_reply(result)
        if method == "POST" and path == "/api/notices/read":
            workflow.mark_read(user)
            return self.json_reply({"ok": True})
        match = re.fullmatch(rf"/api/matches/({ID})/(questions|verify|recover|dismiss|dispute)", path)
        if match:
            identifier, action = match.groups()
            if method == "GET" and action == "questions":
                return self.json_reply(workflow.questions(user, identifier))
            if method == "POST" and action == "verify":
                self.server.rate("ownership checks", 36)
                return self.json_reply(workflow.verify(user, identifier, payload))
            if method == "POST" and action == "recover":
                workflow.require_staff(user)
                self.server.rate("pickup checks", 16)
                return self.json_reply(workflow.recover(user, identifier, payload))
            if method == "POST" and action == "dismiss":
                return self.json_reply(cases.dismiss(workflow, user, identifier))
            if method == "POST" and action == "dispute":
                self.server.rate("desk review requests", 32)
                return self.json_reply(cases.dispute(workflow, user, identifier, payload))
        photo = re.fullmatch(rf"/api/photos/({ID})", path)
        if method == "GET" and photo:
            return self.reply(200, workflow.photo(user, photo[1]), "image/png")
        raise Problem(404, "Page unavailable.")

    def handle_action(self):
        try:
            self.dispatch()
        except Problem as error:
            self.json_reply({"error": str(error), **error.details}, status=error.status)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except sqlite3.OperationalError:
            self.json_reply({"error": "The data store is busy. Please try again."}, status=503)
        except Exception as error:
            print(f"Request failed ({type(error).__name__}).", flush=True)
            self.json_reply({"error": "Something went wrong. Please try again."}, status=500)

    do_GET = do_HEAD = do_POST = handle_action


def background_agent(workflow, halt):
    while not halt.is_set():
        workflow.wake.wait(0.7)
        workflow.wake.clear()
        try:
            while not halt.is_set() and workflow.process_job():
                pass
        except Exception as error:
            print(f"Matching paused after {type(error).__name__}. Queued work will retry.", flush=True)
            halt.wait(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="enable isolated, fictional demo roles")
    parser.add_argument("--cloud-demo", action="store_true", help="serve browser-isolated hosted demos")
    parser.add_argument("--models", type=Path, help="directory with the pinned optional inference models")
    parser.add_argument("--open", action="store_true", help="open the browser when the app is ready")
    parser.add_argument("--port", type=int, default=8765, help="local HTTP port (default 8765)")
    parser.add_argument("--data", type=Path, help="SQLite database path")
    parser.add_argument("--create-staff", metavar="USERNAME", help="provision a desk account and exit")
    options = parser.parse_args()
    encoders = None
    model_path = options.models or os.environ.get("FINDERY_MODELS")
    if model_path:
        from .encoders import Encoders

        try:
            encoders = Encoders(Path(model_path))
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            parser.exit(1, f"Could not load Findery model profile: {error}\n")
    if options.cloud_demo:
        if options.data or options.open or options.demo or options.create_staff:
            parser.error("--cloud-demo is a standalone deployment mode.")
        host = os.environ.get("FINDERY_PUBLIC_HOST") or os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.(?:run\.app|onrender\.com)", host):
            parser.error("Set FINDERY_PUBLIC_HOST to the Cloud Run or Render hostname.")
        with tempfile.TemporaryDirectory(prefix="findery-cloud-") as directory:
            workspaces = HostedWorkspaces(Path(directory), encoders=encoders)
            with CampusServer(int(os.environ.get("PORT", "8080")), None, True,
                              public_host=host, workspaces=workspaces) as server:
                print("Findery hosted demo is ready.", flush=True)
                server.serve_forever()
        return
    if options.demo and options.create_staff:
        parser.error("Use --create-staff with a regular database.")
    if not 0 <= options.port <= 65535:
        parser.error("--port must be between 0 and 65535.")
    database = options.data or Path.cwd() / "data" / ("demo.sqlite3" if options.demo else "findery.sqlite3")
    try:
        store = Store(database)
        store.set_mode("demo" if options.demo else "standard")
        workflow = Workflow(store, encoders)
        if options.create_staff:
            person = input("Display name: ").strip()
            password = getpass.getpass("Password (12+ characters): ")
            if password != getpass.getpass("Repeat password: "):
                parser.error("The passwords did not match.")
            workflow.account({"name": person, "username": options.create_staff, "password": password}, role="staff")
            print(f"Desk account {options.create_staff} created.")
            return
        if options.demo:
            demo.seed(workflow)
        workflow.queue_unindexed()
        with CampusServer(options.port, workflow, options.demo) as server:
            halt = threading.Event()
            worker = threading.Thread(target=background_agent, args=(workflow, halt), daemon=True)
            worker.start()
            url = f"http://127.0.0.1:{server.server_port}"
            print(f"Findery is ready at {url} ({'demo' if options.demo else 'standard'} mode)", flush=True)
            if options.open:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nFindery stopped.")
            finally:
                halt.set()
                workflow.wake.set()
                worker.join(timeout=6)
    except (OSError, Problem, ValueError) as error:
        parser.exit(1, f"Findery could not start: {error}\n")


if __name__ == "__main__":
    main()
