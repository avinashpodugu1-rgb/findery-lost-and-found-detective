"""Index report evidence and consume the durable SQLite matching queue."""

import heapq
import json

from . import attributes, cases, evidence
from .store import add_notice, epoch, new_id

MAX_CANDIDATES = 8


class MatchingJobs:
    """Rank candidates from a read snapshot and publish only still-open pairs."""

    def __init__(self, store, encoders=None):
        self.store = store
        self.encoders = encoders

    @staticmethod
    def _features(row):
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

    def _index_report(self, report_id):
        if self.encoders is None:
            return
        model = self.encoders.identifier
        with self.store.connection() as conn:
            row = conn.execute(
                """SELECT r.title, r.description, r.photo, t.model AS text_model, i.model AS image_model
                   FROM reports r LEFT JOIN text_embeddings t ON t.report_id = r.id
                   LEFT JOIN image_embeddings i ON i.report_id = r.id WHERE r.id = ?""", (report_id,),
            ).fetchone()
        if row is None:
            return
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

    def _rank(self, conn, source):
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
                other = self._features(candidate)
                lost, found = (source, other) if kind == "found" else (other, source)
                result = evidence.compare(lost, found)
                if result:
                    yield result, lost, found

        return heapq.nlargest(MAX_CANDIDATES, scored(), key=lambda row: (row[0][0], row[2]["event_at"], row[2]["id"], row[1]["id"]))

    def process_job(self):
        with self.store.connection() as conn:
            job = conn.execute("SELECT report_id FROM jobs ORDER BY queued, rowid LIMIT 1").fetchone()
            if job is None:
                return False
            report_id = job["report_id"]
        self._index_report(report_id)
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
            winners = self._rank(conn, self._features(report)) if report and cases.open_report(report) else []
        with self.store.connection(write=True) as conn:
            deleted = conn.execute("DELETE FROM jobs WHERE report_id = ?", (report_id,))
            if not deleted.rowcount:
                return True
            for evidence_result, lost, found in winners:
                self._record_candidate(conn, evidence_result, lost, found)
        return True

    @staticmethod
    def _record_candidate(conn, result, lost, found):
        score, signals = result
        open_count = conn.execute(
            f"""SELECT count(*) FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                WHERE r.state = 'open' AND r.id IN (?, ?) AND {cases.EXPIRY} > ?""",
            (lost["id"], found["id"], epoch()),
        ).fetchone()[0]
        if open_count != 2:
            return

        signals_json = json.dumps(signals)
        inserted = conn.execute(
            """INSERT INTO matches (id, lost_id, found_id, score, evidence, created) VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(lost_id, found_id) DO NOTHING""",
            (new_id(), lost["id"], found["id"], score, signals_json, epoch()),
        )
        if inserted.rowcount:
            add_notice(conn, lost["user_id"], "match", "Potential match found",
                       f"{lost['title']} has a {score}% match score. Review the evidence and verify ownership.")
            add_notice(conn, found["user_id"], "match", "Potential owner identified",
                       f"{found['title']} has a potential owner. We asked them to verify private details.")
            return

        has_pretrained_evidence = signals["semantic"] is not None or signals["vision"] is not None
        conn.execute(
            """UPDATE matches SET score = ?, evidence = ?, status = 'candidate'
               WHERE lost_id = ? AND found_id = ?
                 AND (status = 'superseded' OR (status = 'candidate' AND ?))
                 AND NOT EXISTS (SELECT 1 FROM dismissals x WHERE x.match_id = matches.id)""",
            (score, signals_json, lost["id"], found["id"], has_pretrained_evidence),
        )
