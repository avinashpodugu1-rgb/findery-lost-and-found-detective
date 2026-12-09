"""HTTP transport shared by the local server and hosted deployments."""

import http.cookies
import json
import re
import sqlite3
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import cases, demo, evidence, intake
from .hosting import WORKSPACE_SECONDS
from .store import Problem
from .workflow import DESK, SESSION_SECONDS

STATIC = Path(__file__).with_name("static")
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
    "/views.js": ("views.js", "text/javascript; charset=utf-8"),
    "/dialog.js": ("dialog.js", "text/javascript; charset=utf-8"),
    "/report-forms.js": ("report-forms.js", "text/javascript; charset=utf-8"),
    "/case-dialogs.js": ("case-dialogs.js", "text/javascript; charset=utf-8"),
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


class RateLimiter:
    """Track requests in a rolling one-minute window per operation."""

    def __init__(self):
        self.quotas = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key, maximum):
        now = time.monotonic()
        with self.lock:
            recent = self.quotas[key]
            while recent and recent[0] <= now - 60:
                recent.popleft()
            if len(recent) >= maximum:
                raise Problem(429, "Too many requests. Try again in one minute.")
            recent.append(now)


class CampusServer(ThreadingHTTPServer):
    def __init__(self, port, workflow, demo_enabled, *, public_host=None, workspaces=None):
        self.workflow = workflow
        self.demo = demo_enabled
        self.workspaces = workspaces
        self.hosted = workspaces is not None
        self.rate = RateLimiter().check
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
        try:
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def json_reply(self, value, status=200, cookie=None, workspace=None):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.reply(status, data, "application/json; charset=utf-8", cookie, workspace)

    def body_length(self):
        origins = self.headers.get_all("Origin") or []
        if (len(origins) != 1 or origins[0] not in self.server.origins
                or self.headers.get_all("X-Findery") != ["1"]):
            raise Problem(403, "Open Findery at the configured app address.")
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise Problem(415, "Send a JSON request.")
        sizes = self.headers.get_all("Content-Length") or []
        if len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,8}", sizes[0]):
            raise Problem(411, "A valid content length is required.")
        size = int(sizes[0])
        if size > LIMIT:
            raise Problem(413, "Request is too large.")
        return size

    def body(self):
        size = self.body_length()
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("Incomplete request body.")
            payload = json.loads(raw.decode("utf-8"))
            json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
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
        method = self.command
        if method in ("GET", "HEAD") and self.path == "/healthz":
            return self.json_reply({"status": "ok"})
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in self.server.hosts:
            raise Problem(403, "Use the configured app address.")
        path = urlsplit(self.path).path
        if method in ("GET", "HEAD") and path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            return self.reply(200, (STATIC / filename).read_bytes(), content_type)

        return self.dispatch_api(method, path)

    def workspace_session(self):
        if not self.server.hosted:
            return self.server.workflow, self.token(COOKIE)
        workspace = self.token(WORKSPACE_COOKIE)
        return self.server.workspaces.get(workspace), self.token(HTTPS_COOKIE)

    def dispatch_api(self, method, path):
        payload = self.body() if method == "POST" else None
        workflow, token = self.workspace_session()
        if method == "GET" and path == "/api/bootstrap":
            return self.bootstrap(workflow, token)
        if method == "POST" and path in ("/api/login", "/api/signup", "/api/demo"):
            return self.start_session(path, workflow, token, payload)
        if method == "POST" and path == "/api/logout":
            if workflow:
                workflow.logout(token)
            return self.json_reply({"ok": True}, cookie="")

        return self.dispatch_member(method, path, workflow, token, payload)

    def dispatch_member(self, method, path, workflow, token, payload):
        user = workflow.actor(token) if workflow else None
        if user is None:
            raise Problem(401, "Sign in to continue.")
        if method == "GET":
            return self.read_route(path, workflow, user)
        if method == "POST":
            return self.write_route(path, workflow, user, payload)
        raise Problem(404, "Page unavailable.")

    def bootstrap(self, workflow, token):
        hosted = self.server.hosted
        encoders = self.server.workspaces.encoders if hosted else workflow.encoders
        return self.json_reply({
            "user": workflow.actor(token) if workflow else None,
            "demo": self.server.demo,
            "hosted": hosted,
            "desk": DESK,
            "pretrained": bool(encoders),
            "zones": list(evidence.ZONES),
            "categories": evidence.CATEGORIES,
            "photo_size": evidence.PHOTO_SIZE,
        })

    def start_session(self, path, workflow, token, payload):
        hosted = self.server.hosted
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
        session = workflow.session(user["id"], token)
        return self.json_reply({"user": user}, cookie=session, workspace=new_workspace)

    def read_route(self, path, workflow, user):
        if path == "/api/state":
            return self.json_reply(workflow.dashboard(user))
        if path == "/api/desk":
            return self.json_reply({
                "queue": workflow.staff_queue(user),
                "disputes": cases.staff_disputes(workflow, user),
            })
        if path == "/api/analytics":
            return self.json_reply(cases.analytics(workflow, user))
        match = re.fullmatch(rf"/api/matches/({ID})/questions", path)
        if match:
            return self.json_reply(workflow.questions(user, match[1]))
        photo = re.fullmatch(rf"/api/photos/({ID})", path)
        if photo:
            return self.reply(200, workflow.photo(user, photo[1]), "image/png")
        raise Problem(404, "Page unavailable.")

    def write_route(self, path, workflow, user, payload):
        hosted = self.server.hosted
        if path == "/api/detective":
            self.server.rate("report drafts", 120 if hosted else 40)
            return self.json_reply(intake.draft(payload, workflow.encoders))
        if path == "/api/reports":
            self.server.rate("report submission", 96 if hosted else 32)
            report_id = workflow.add_report(
                user, payload, max_reports=32 if hosted else None, check_duplicates=True,
            )
            return self.after_matching(workflow, {"id": report_id}, status=201)
        if path == "/api/notices/read":
            workflow.mark_read(user)
            return self.json_reply({"ok": True})
        renewal = re.fullmatch(rf"/api/reports/({ID})/renew", path)
        if renewal:
            return self.after_matching(workflow, cases.renew(workflow, user, renewal[1]))
        review = re.fullmatch(rf"/api/disputes/({ID})/resolve", path)
        if review:
            workflow.require_staff(user)
            self.server.rate("desk review decisions", 24)
            result = cases.resolve_dispute(workflow, user, review[1], payload)
            return self.after_matching(workflow, result)
        match = re.fullmatch(rf"/api/matches/({ID})/(verify|recover|dismiss|dispute)", path)
        if match:
            identifier, action = match.groups()
            return self.match_action(workflow, user, identifier, action, payload)
        raise Problem(404, "Page unavailable.")

    def match_action(self, workflow, user, identifier, action, payload):
        if action == "verify":
            self.server.rate("ownership checks", 36)
            return self.json_reply(workflow.verify(user, identifier, payload))
        if action == "recover":
            workflow.require_staff(user)
            self.server.rate("pickup checks", 16)
            return self.json_reply(workflow.recover(user, identifier, payload))
        if action == "dismiss":
            return self.json_reply(cases.dismiss(workflow, user, identifier))
        self.server.rate("desk review requests", 32)
        return self.json_reply(cases.dispute(workflow, user, identifier, payload))

    def after_matching(self, workflow, result, status=200):
        # Hosted runtimes may suspend execution once the response is sent.
        if self.server.hosted:
            while workflow.process_job():
                pass
        return self.json_reply(result, status=status)

    def handle_action(self):
        try:
            self.dispatch()
        except Problem as error:
            self.json_reply({"error": str(error), **error.details}, status=error.status)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except sqlite3.OperationalError:
            self.json_reply({"error": "The data store is busy. Please try again."}, status=503)
        except Exception as error:
            print(f"Request failed ({type(error).__name__}).", flush=True)
            self.json_reply({"error": "Something went wrong. Please try again."}, status=500)

    do_GET = do_HEAD = do_POST = handle_action
