"""Report intake, matching, ownership verification, notification, and pickup."""

import hmac
import json
import re
import sqlite3
import threading
from functools import lru_cache

from . import attributes, cases, evidence, intake
from .matching import MatchingJobs
from .store import (
    Problem,
    add_notice,
    epoch,
    new_id,
    password_hash,
    password_matches,
    token_hash,
)
from .validation import field, parse_report

MAX_ATTEMPTS = 3
SESSION_SECONDS = 7 * 86400
DESK = {"name": "Campus Services Desk", "location": "Student Center, ground floor",
        "hours": "Monday–Friday, 9:00 AM–5:00 PM"}
REPORT_FIELDS = """r.id, r.kind, r.category, r.title, r.description, r.zone, r.event_at, r.created,
                   r.state, r.photo IS NOT NULL AS has_photo"""


@lru_cache(maxsize=1)
def dummy_password():
    return password_hash("invalid-account-placeholder")


class Workflow:
    def __init__(self, store, encoders=None):
        self.store = store
        self.encoders = encoders
        self.wake = threading.Event()
        self._matching = MatchingJobs(store, encoders)

    def account(self, payload, role="member"):
        username = field(payload, "username", 3, 32).lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", username):
            raise Problem(400, "Use letters, numbers, dots, underscores or hyphens for the username.")
        name = field(payload, "name", 2, 60)
        password = payload.get("password")
        if not isinstance(password, str) or not 12 <= len(password) <= 128:
            raise Problem(400, "Use a password of 12–128 characters.")
        user = {"id": new_id(), "username": username, "name": name, "role": role}
        secret = password_hash(password)
        try:
            with self.store.connection(write=True) as conn:
                conn.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?)",
                             (user["id"], username, name, secret, role))
        except sqlite3.IntegrityError:
            raise Problem(409, "That username is unavailable.") from None
        return user

    def login(self, payload):
        username, password = payload.get("username"), payload.get("password")
        if not isinstance(username, str) or len(username) > 32 or not isinstance(password, str) or len(password) > 128:
            raise Problem(401, "The username or password is incorrect.")
        with self.store.connection() as conn:
            user = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip().lower(),)).fetchone()
        if not password_matches(password, user["secret"] if user else dummy_password()) or user is None:
            raise Problem(401, "The username or password is incorrect.")
        return {key: user[key] for key in ("id", "username", "name", "role")}

    def session(self, user_id, old_token=None):
        token = new_id() + new_id()
        with self.store.connection(write=True) as conn:
            conn.execute("DELETE FROM sessions WHERE expires <= ?", (epoch(),))
            if old_token:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(old_token),))
            conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token_hash(token), user_id, epoch() + SESSION_SECONDS))
        return token

    def logout(self, token):
        if token:
            with self.store.connection(write=True) as conn:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))

    def actor(self, token):
        if not token:
            return None
        with self.store.connection() as conn:
            user = conn.execute(
                """SELECT u.id, u.username, u.name, u.role FROM users u
                   JOIN sessions s ON s.user_id = u.id WHERE s.token_hash = ? AND s.expires > ?""",
                (token_hash(token), epoch()),
            ).fetchone()
        return dict(user) if user else None

    def add_report(self, user, payload, max_reports=None, check_duplicates=False):
        report_id = new_id()
        report = parse_report(payload)
        text = f"{report.title} {report.description}"
        tokens = evidence.terms(text)
        details = attributes.describe(text)
        visual = evidence.photo_features(report.rgb) if report.rgb else None
        png = evidence.png_image(report.rgb) if report.rgb else None
        with self.store.connection(write=True) as conn:
            if max_reports is not None and conn.execute("SELECT count(*) FROM reports").fetchone()[0] >= max_reports:
                raise Problem(409, "This hosted demo workspace has reached its report limit.")
            if check_duplicates and payload.get("confirm_duplicate") is not True:
                prior = intake.duplicate(conn, user, report, tokens, details, visual)
                if prior:
                    raise Problem(409, "A similar open report already exists in your account.", duplicate=prior)
            conn.execute(
                """INSERT INTO reports (id, user_id, kind, category, title, description, zone, event_at,
                   created, terms, visual, photo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (report_id, user["id"], report.kind, report.category, report.title, report.description,
                 report.zone, report.event_at, epoch(),
                 json.dumps({"words": tokens, "attributes": details}), json.dumps(visual) if visual else None, png),
            )
            for slot, (question, answers) in enumerate(report.proofs):
                hashes = [self.store.signature("proof", f"{report_id}:{slot}", answer).hex() for answer in answers]
                conn.execute("INSERT INTO proof VALUES (?, ?, ?, ?)", (report_id, slot, question, json.dumps(hashes)))
            conn.execute("INSERT INTO jobs VALUES (?, ?)", (report_id, epoch()))
            body = f"We’re checking open campus reports for {report.title}."
            add_notice(conn, user["id"], "report", "Report filed", body)
        self.wake.set()
        return report_id

    def queue_unindexed(self):
        self._matching.queue_unindexed()

    def process_job(self):
        return self._matching.process_job()

    def dashboard(self, user):
        with self.store.connection() as conn:
            reports = []
            for row in conn.execute(
                f"""SELECT {REPORT_FIELDS}, {cases.EXPIRY} AS expires
                    FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                    WHERE r.user_id = ? ORDER BY r.created DESC, r.rowid DESC""", (user["id"],),
            ):
                report = dict(row)
                if report["state"] == "open" and report["expires"] <= epoch():
                    report["state"] = "expired"
                reports.append(report)
            notices = [dict(row) for row in conn.execute(
                "SELECT id, kind, title, body, created, seen FROM notices WHERE user_id = ? ORDER BY id DESC LIMIT 60",
                (user["id"],),
            )]
            unread = conn.execute("SELECT count(*) FROM notices WHERE user_id = ? AND seen = 0", (user["id"],)).fetchone()[0]
            rows = conn.execute(
                f"""SELECT m.id, m.lost_id, m.score, m.evidence, m.status, f.zone AS found_zone,
                          f.category, l.title, l.photo IS NOT NULL AS has_photo, coalesce(p.nonce, '') AS pickup_nonce,
                          COALESCE(a.failures, 0) AS failures,
                          CASE WHEN d.id IS NOT NULL THEN coalesce(d.decision, 'pending') END AS review_status,
                          coalesce(ll.expires, l.created + {cases.REPORT_LIFETIME}) AS lost_expires,
                          coalesce(fl.expires, f.created + {cases.REPORT_LIFETIME}) AS found_expires
                   FROM matches m JOIN reports l ON m.lost_id = l.id JOIN reports f ON m.found_id = f.id
                   LEFT JOIN attempts a ON a.user_id = l.user_id AND a.found_id = f.id
                   LEFT JOIN dismissals x ON x.match_id = m.id LEFT JOIN disputes d ON d.match_id = m.id
                   LEFT JOIN pickup_tokens p ON p.match_id = m.id
                   LEFT JOIN report_lifecycle ll ON ll.report_id = l.id LEFT JOIN report_lifecycle fl ON fl.report_id = f.id
                   WHERE l.user_id = ? AND x.match_id IS NULL
                   ORDER BY CASE m.status WHEN 'verified' THEN 0 WHEN 'candidate' THEN 1 ELSE 2 END,
                            m.score DESC, m.created DESC, m.id""", (user["id"],)
            ).fetchall()
            matches = []
            for row in rows:
                match = dict(row)
                nonce = match.pop("pickup_nonce")
                match["evidence"] = json.loads(match["evidence"])
                if match["status"] == "candidate" and min(match["lost_expires"], match["found_expires"]) <= epoch():
                    match["status"] = "expired"
                if row["status"] == "verified":
                    match["pickup_code"] = self.store.pickup_code(row["id"], nonce)
                matches.append(match)
            queued = conn.execute(
                "SELECT count(*) FROM jobs j JOIN reports r ON r.id = j.report_id WHERE r.user_id = ?", (user["id"],)
            ).fetchone()[0]
        return {"user": user, "reports": reports, "matches": matches, "notices": notices,
                "unread": unread, "queued": queued}

    @staticmethod
    def owned_match(conn, user, match_id):
        row = conn.execute(
            """SELECT m.*, l.user_id AS owner, f.user_id AS finder, l.title AS item,
                      f.title AS found_title, COALESCE(a.failures, 0) AS failures,
                      x.match_id IS NOT NULL AS dismissed,
                      CASE WHEN d.id IS NOT NULL THEN coalesce(d.decision, 'pending') END AS review_status
               FROM matches m JOIN reports l ON m.lost_id = l.id JOIN reports f ON m.found_id = f.id
               LEFT JOIN attempts a ON a.user_id = l.user_id AND a.found_id = f.id
               LEFT JOIN dismissals x ON x.match_id = m.id LEFT JOIN disputes d ON d.match_id = m.id
               WHERE m.id = ? AND l.user_id = ?""", (match_id, user["id"])
        ).fetchone()
        if not row:
            raise Problem(404, "Match unavailable.")
        return row

    def owned_candidate(self, conn, user, match_id, require_attempts=True):
        row = self.owned_match(conn, user, match_id)
        if row["status"] != "candidate" or row["dismissed"]:
            raise Problem(409, "This match is no longer available for verification.")
        active = conn.execute(
            f"""SELECT count(*) FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                WHERE r.id IN (?, ?) AND {cases.EXPIRY} > ?""",
            (row["lost_id"], row["found_id"], epoch()),
        ).fetchone()[0]
        if active != 2:
            raise Problem(409, "A report in this match has expired.")
        if require_attempts and row["failures"] >= MAX_ATTEMPTS:
            raise Problem(429, "This claim is locked. Contact the Campus Services Desk for help.")
        return row

    def questions(self, user, match_id):
        with self.store.connection() as conn:
            match = self.owned_candidate(conn, user, match_id)
            rows = conn.execute("SELECT question FROM proof WHERE report_id = ? ORDER BY slot", (match["found_id"],))
            return {"questions": [row["question"] for row in rows], "remaining": MAX_ATTEMPTS - match["failures"]}

    def verify(self, user, match_id, payload):
        answers = payload.get("answers")
        if (not isinstance(answers, list) or len(answers) != 2
                or any(not isinstance(answer, str) or not 1 <= len(answer.strip()) <= 120 for answer in answers)):
            raise Problem(400, "Answer both questions using up to 120 characters each.")
        with self.store.connection(write=True) as conn:
            match = self.owned_candidate(conn, user, match_id)
            proofs = conn.execute("SELECT * FROM proof WHERE report_id = ? ORDER BY slot", (match["found_id"],)).fetchall()
            checks = []
            for row, answer in zip(proofs, answers, strict=False):
                digest = self.store.signature("proof", f"{match['found_id']}:{row['slot']}", evidence.normalize(answer)).hex()
                checks.append(any([hmac.compare_digest(digest, saved) for saved in json.loads(row["answer_hashes"])]))
            if len(checks) != 2 or not all(checks):
                conn.execute(
                    """INSERT INTO attempts VALUES (?, ?, 1)
                       ON CONFLICT(user_id, found_id) DO UPDATE SET failures = failures + 1""",
                    (user["id"], match["found_id"]),
                )
                return {"verified": False, "remaining": MAX_ATTEMPTS - match["failures"] - 1}
            nonce = self.reserve(conn, match)
        return {"verified": True, "pickup_code": self.store.pickup_code(match_id, nonce)}

    @staticmethod
    def reserve(conn, match):
        updated = conn.execute(
            f"""UPDATE reports SET state = 'reserved' WHERE state = 'open' AND id IN (
                   SELECT r.id FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                   WHERE r.id IN (?, ?) AND {cases.EXPIRY} > ?
               )""", (match["lost_id"], match["found_id"], epoch()),
        )
        if updated.rowcount != 2:
            raise Problem(409, "An item in this match is expired, reserved, or returned.")
        conn.execute("UPDATE matches SET status = 'verified', verified = ? WHERE id = ?", (epoch(), match["id"]))
        nonce = new_id()
        conn.execute(
            """INSERT INTO pickup_tokens VALUES (?, ?)
               ON CONFLICT(match_id) DO UPDATE SET nonce = excluded.nonce""", (match["id"], nonce),
        )
        conn.execute(
            """UPDATE matches SET status = 'superseded' WHERE status = 'candidate'
               AND (lost_id = ? OR found_id = ?)""", (match["lost_id"], match["found_id"]),
        )
        add_notice(conn, match["owner"], "verified", "Ownership verified",
                   f"{match['item']} is reserved. Your pickup code is ready in Matches.")
        add_notice(conn, match["finder"], "verified", "Owner verified",
                   f"An owner was verified for {match['found_title']}. Hand the item to the Campus Services Desk.")
        return nonce

    def staff_queue(self, user):
        self.require_staff(user)
        with self.store.connection() as conn:
            return [dict(row) for row in conn.execute(
                """SELECT m.id, m.status, m.verified, m.recovered, f.id AS found_id, f.title, f.category, f.zone,
                          f.photo IS NOT NULL AS has_photo, l.name AS owner, u.name AS finder
                   FROM matches m JOIN reports f ON f.id = m.found_id JOIN reports r ON r.id = m.lost_id
                   JOIN users l ON l.id = r.user_id JOIN users u ON u.id = f.user_id
                   WHERE m.status IN ('verified', 'recovered')
                   ORDER BY m.status DESC, m.verified DESC LIMIT 100"""
            )]

    @staticmethod
    def require_staff(user):
        if user["role"] != "staff":
            raise Problem(403, "This action requires a desk account.")

    def recover(self, user, match_id, payload):
        self.require_staff(user)
        code = field(payload, "code", 8, 8).upper()
        with self.store.connection(write=True) as conn:
            match = conn.execute(
                """SELECT m.*, l.title AS item, l.user_id AS owner, f.user_id AS finder,
                          coalesce(p.nonce, '') AS pickup_nonce
                   FROM matches m JOIN reports l ON l.id = m.lost_id JOIN reports f ON f.id = m.found_id
                   LEFT JOIN pickup_tokens p ON p.match_id = m.id
                   WHERE m.id = ? AND m.status = 'verified'""", (match_id,)
            ).fetchone()
            if not match:
                raise Problem(404, "Pickup is unavailable or already completed.")
            if not code.isascii() or not hmac.compare_digest(code, self.store.pickup_code(match_id, match["pickup_nonce"])):
                raise Problem(400, "The pickup code does not match this reservation.")
            conn.execute("UPDATE matches SET status = 'recovered', recovered = ?, recovered_by = ? WHERE id = ?",
                         (epoch(), user["id"], match_id))
            conn.execute("UPDATE reports SET state = 'recovered' WHERE id IN (?, ?)", (match["lost_id"], match["found_id"]))
            for person in (match["owner"], match["finder"]):
                add_notice(conn, person, "recovered", "Item returned",
                           f"The Campus Services Desk recorded the return of {match['item']}.")
        return {"recovered": True}

    def mark_read(self, user):
        with self.store.connection(write=True) as conn:
            conn.execute("UPDATE notices SET seen = 1 WHERE user_id = ? AND seen = 0", (user["id"],))

    def photo(self, user, report_id):
        with self.store.connection() as conn:
            row = conn.execute(
                """SELECT r.photo FROM reports r WHERE r.id = ? AND
                   (r.user_id = ? OR (? = 'staff' AND EXISTS (
                      SELECT 1 FROM matches m WHERE m.found_id = r.id AND m.status IN ('verified','recovered')
                   )))""", (report_id, user["id"], user["role"])
            ).fetchone()
        if row is None or row["photo"] is None:
            raise Problem(404, "Photo unavailable.")
        return row["photo"]
