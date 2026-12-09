"""Report intake, matching, ownership verification, notification, and pickup."""

import base64
import binascii
import heapq
import hmac
import json
import re
import sqlite3
import threading
from functools import lru_cache

from . import attributes, cases, evidence, intake
from .store import Problem, epoch, new_id, password_hash, password_matches, token_hash

MAX_ATTEMPTS = 3
SESSION_SECONDS = 7 * 86400
DESK = {"name": "Campus Services Desk", "location": "Student Center, ground floor",
        "hours": "Monday–Friday, 9:00 AM–5:00 PM"}
REPORT_FIELDS = """r.id, r.kind, r.category, r.title, r.description, r.zone, r.event_at, r.created,
                   r.state, r.photo IS NOT NULL AS has_photo"""


@lru_cache(maxsize=1)
def dummy_password():
    return password_hash("invalid-account-placeholder")


def field(payload, key, low, high):
    value = payload.get(key)
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise Problem(400, f"Enter {key.replace('_', ' ')} with {low}–{high} characters.")
    if any(ord(character) < 32 and character not in "\n\r\t" for character in value):
        raise Problem(400, f"Remove control characters from {key.replace('_', ' ')}.")
    return value.strip()


def add_notice(conn, user_id, kind, title, body):
    conn.execute(
        "INSERT INTO notices (user_id, kind, title, body, created) VALUES (?, ?, ?, ?, ?)",
        (user_id, kind, title, body, epoch()),
    )


def report_payload(payload):
    kind, category, zone = (payload.get(key) for key in ("kind", "category", "zone"))
    if not isinstance(category, str) or category not in evidence.CATEGORIES:
        raise Problem(400, "Choose an item category.")
    if not isinstance(zone, str) or zone not in evidence.ZONES:
        raise Problem(400, "Choose a campus zone.")
    if kind not in ("lost", "found"):
        raise Problem(400, "Choose Lost or Found.")
    title = field(payload, "title", 3, 80)
    description = field(payload, "description", 12, 700)
    event_at = payload.get("event_at")
    now = epoch()
    if type(event_at) is not int or not now - 365 * 86400 <= event_at <= now + 600:
        raise Problem(400, "Enter a date within the past year and no later than now.")
    rgb = None
    raw_photo = payload.get("photo")
    if raw_photo is not None:
        if not isinstance(raw_photo, str) or len(raw_photo) != evidence.PHOTO_BYTES * 4 // 3:
            raise Problem(400, "Upload a supported photo or remove the attachment.")
        try:
            rgb = base64.b64decode(raw_photo, validate=True)
        except (binascii.Error, ValueError):
            raise Problem(400, "Upload a supported photo or remove the attachment.") from None
        if len(rgb) != evidence.PHOTO_BYTES:
            raise Problem(400, "Invalid photo size.")
    proofs = []
    if kind == "found":
        questions = payload.get("questions")
        if not isinstance(questions, list) or len(questions) != 2:
            raise Problem(400, "Add two private ownership questions.")
        used = set()
        all_answers = set()
        for question in questions:
            if not isinstance(question, dict):
                raise Problem(400, "Choose two different ownership questions.")
            index = question.get("index")
            if type(index) is not int or index not in range(len(evidence.CATEGORIES[category])) or index in used:
                raise Problem(400, "Choose two different ownership questions.")
            used.add(index)
            answers = {evidence.normalize(line) for line in field(question, "answer", 4, 240).splitlines() if line.strip()}
            if (not answers or len(answers) > 4 or any(not 4 <= len(answer) <= 120 for answer in answers)
                    or answers & all_answers):
                raise Problem(400, "Use distinct answers of 4–120 characters, with up to four variants each.")
            all_answers.update(answers)
            proofs.append((evidence.CATEGORIES[category][index], sorted(answers)))
    return kind, category, title, description, zone, event_at, rgb, proofs


class Workflow:
    def __init__(self, store, encoders=None):
        self.store = store
        self.encoders = encoders
        self.wake = threading.Event()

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
        kind, category, title, description, zone, at, rgb, proofs = report_payload(payload)
        tokens = evidence.terms(f"{title} {description}")
        details = attributes.describe(f"{title} {description}")
        visual = evidence.photo_features(rgb) if rgb else None
        png = evidence.png_image(rgb) if rgb else None
        with self.store.connection(write=True) as conn:
            if max_reports is not None and conn.execute("SELECT count(*) FROM reports").fetchone()[0] >= max_reports:
                raise Problem(409, "This hosted demo workspace has reached its report limit.")
            if check_duplicates and payload.get("confirm_duplicate") is not True:
                prior = intake.duplicate(conn, user, kind, category, zone, at, tokens, details, visual)
                if prior:
                    raise Problem(409, "A similar open report already exists in your account.", duplicate=prior)
            conn.execute(
                """INSERT INTO reports (id, user_id, kind, category, title, description, zone, event_at,
                   created, terms, visual, photo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (report_id, user["id"], kind, category, title, description, zone, at, epoch(),
                 json.dumps({"words": tokens, "attributes": details}), json.dumps(visual) if visual else None, png),
            )
            for slot, (question, answers) in enumerate(proofs):
                hashes = [self.store.signature("proof", f"{report_id}:{slot}", answer).hex() for answer in answers]
                conn.execute("INSERT INTO proof VALUES (?, ?, ?, ?)", (report_id, slot, question, json.dumps(hashes)))
            conn.execute("INSERT INTO jobs VALUES (?, ?)", (report_id, epoch()))
            body = f"We’re checking open campus reports for {title}."
            add_notice(conn, user["id"], "report", "Report filed", body)
        self.wake.set()
        return report_id

    @staticmethod
    def features(row):
        result = dict(row)
        stored = json.loads(row["terms"])
        if isinstance(stored, list):
            result["terms"] = stored
            result["attributes"] = attributes.describe(f"{row['title']} {row['description']}")
        else:
            result["terms"] = stored["words"]
            result["attributes"] = stored["attributes"]
        result["visual"] = json.loads(row["visual"]) if row["visual"] else None
        for key in ("text_embedding", "image_embedding"):
            result[key] = json.loads(result[key]) if result.get(key) else None
        return result

    def index_report(self, report_id):
        if self.encoders is None:
            return
        model = self.encoders.identifier
        with self.store.connection() as conn:
            row = conn.execute(
                """SELECT r.title, r.description, r.photo, t.model AS text_model, i.model AS image_model
                   FROM reports r LEFT JOIN text_embeddings t ON t.report_id = r.id
                   LEFT JOIN image_embeddings i ON i.report_id = r.id WHERE r.id = ?""", (report_id,),
            ).fetchone()
        vectors = {}
        if row["text_model"] != model:
            vectors["text_embeddings"] = self.encoders.text(f"{row['title']}. {row['description']}")
        if row["photo"] and row["image_model"] != model:
            vectors["image_embeddings"] = self.encoders.image(evidence.stored_rgb(row["photo"]))
        if vectors:
            with self.store.connection(write=True) as conn:
                for table, vector in vectors.items():
                    conn.execute(
                        f"""INSERT INTO {table} VALUES (?, ?, ?)
                            ON CONFLICT(report_id) DO UPDATE SET model = excluded.model, vector = excluded.vector""",
                        (report_id, model, json.dumps(vector, separators=(",", ":"))),
                    )

    def queue_unindexed(self):
        if self.encoders is None:
            return
        model = self.encoders.identifier
        with self.store.connection(write=True) as conn:
            conn.execute(
                f"""INSERT OR IGNORE INTO jobs
                    SELECT r.id, ? FROM reports r LEFT JOIN text_embeddings t ON t.report_id = r.id
                    LEFT JOIN image_embeddings i ON i.report_id = r.id
                    LEFT JOIN report_lifecycle life ON life.report_id = r.id
                    WHERE r.state = 'open' AND {cases.EXPIRY} > ?
                      AND (coalesce(t.model, '') != ? OR (r.photo IS NOT NULL AND coalesce(i.model, '') != ?))""",
                (epoch(), epoch(), model, model),
            )

    def rank(self, conn, source):
        if source["kind"] == "lost":
            kind = "found"
            lower = source["event_at"] - evidence.CLOCK_GRACE_HOURS * 3600
            upper = source["event_at"] + evidence.WINDOW_HOURS * 3600
        else:
            kind = "lost"
            lower = source["event_at"] - evidence.WINDOW_HOURS * 3600
            upper = source["event_at"] + evidence.CLOCK_GRACE_HOURS * 3600
        model = self.encoders.identifier if self.encoders else ""
        candidates = conn.execute(
            f"""SELECT r.id, r.user_id, r.title, r.description, r.category, r.zone, r.event_at, r.terms, r.visual,
                       t.vector AS text_embedding, i.vector AS image_embedding
                FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                LEFT JOIN text_embeddings t ON t.report_id = r.id AND t.model = ?
                LEFT JOIN image_embeddings i ON i.report_id = r.id AND i.model = ?
                WHERE r.category = ? AND r.kind = ? AND r.state = 'open' AND r.event_at BETWEEN ? AND ?
                  AND r.user_id != ? AND {cases.EXPIRY} > ?""",
            (model, model, source["category"], kind, lower, upper, source["user_id"], epoch()),
        )

        def scored():
            for candidate in candidates:
                other = self.features(candidate)
                lost, found = (source, other) if kind == "found" else (other, source)
                result = evidence.compare(lost, found)
                if result:
                    yield result, lost, found

        return heapq.nlargest(8, scored(), key=lambda row: (row[0][0], row[2]["event_at"], row[2]["id"], row[1]["id"]))

    def process_job(self):
        with self.store.connection() as conn:
            job = conn.execute("SELECT report_id FROM jobs ORDER BY queued, rowid LIMIT 1").fetchone()
            if job is None:
                return False
            report_id = job["report_id"]
        self.index_report(report_id)
        model = self.encoders.identifier if self.encoders else ""
        with self.store.connection() as conn:
            report = conn.execute(
                """SELECT r.id, r.user_id, r.kind, r.title, r.description, r.category, r.zone, r.event_at, r.terms, r.visual,
                          r.state, r.created, life.expires, t.vector AS text_embedding, i.vector AS image_embedding
                   FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                   LEFT JOIN text_embeddings t ON t.report_id = r.id AND t.model = ?
                   LEFT JOIN image_embeddings i ON i.report_id = r.id AND i.model = ? WHERE r.id = ?""",
                (model, model, report_id),
            ).fetchone()
            winners = self.rank(conn, self.features(report)) if cases.open_report(report) else []
        with self.store.connection(write=True) as conn:
            deleted = conn.execute("DELETE FROM jobs WHERE report_id = ?", (report_id,))
            if not deleted.rowcount:
                return True
            for (score, signals), lost, found in winners:
                open_count = conn.execute(
                    f"""SELECT count(*) FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                        WHERE r.state = 'open' AND r.id IN (?, ?) AND {cases.EXPIRY} > ?""",
                    (lost["id"], found["id"], epoch()),
                ).fetchone()[0]
                if open_count != 2:
                    continue
                inserted = conn.execute(
                    """INSERT INTO matches (id, lost_id, found_id, score, evidence, created) VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(lost_id, found_id) DO NOTHING""",
                    (new_id(), lost["id"], found["id"], score, json.dumps(signals), epoch()),
                )
                if inserted.rowcount:
                    add_notice(conn, lost["user_id"], "match", "Potential match found",
                               f"{lost['title']} has a {score}% match score. Review the evidence and verify ownership.")
                    add_notice(conn, found["user_id"], "match", "Potential owner identified",
                               f"{found['title']} has a potential owner. We asked them to verify private details.")
                else:
                    conn.execute(
                        """UPDATE matches SET score = ?, evidence = ?, status = 'candidate'
                           WHERE lost_id = ? AND found_id = ?
                             AND (status = 'superseded' OR (status = 'candidate' AND ?))
                             AND NOT EXISTS (SELECT 1 FROM dismissals x WHERE x.match_id = matches.id)""",
                        (score, json.dumps(signals), lost["id"], found["id"],
                         signals["semantic"] is not None or signals["vision"] is not None),
                    )
        return True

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
            for row, answer in zip(proofs, answers):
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
