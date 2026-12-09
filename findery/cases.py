"""Case lifecycle, manual claim review, and privacy-scoped recovery analytics."""

import sqlite3

from .store import Problem, epoch, new_id

REPORT_LIFETIME = 30 * 86400
EXPIRY = f"COALESCE(life.expires, r.created + {REPORT_LIFETIME})"


def expires(row):
    return row["expires"] or row["created"] + REPORT_LIFETIME


def open_report(report):
    return report["state"] == "open" and expires(report) > epoch()


def renew(flow, user, report_id):
    with flow.store.connection(write=True) as conn:
        row = conn.execute(
            """SELECT r.title, r.state, r.created, life.expires FROM reports r
               LEFT JOIN report_lifecycle life ON life.report_id = r.id WHERE r.id = ? AND r.user_id = ?""",
            (report_id, user["id"]),
        ).fetchone()
        if row is None:
            raise Problem(404, "Report unavailable.")
        if row["state"] != "open" or expires(row) > epoch():
            raise Problem(409, "Only expired open reports can be renewed.")
        next_expiry = epoch() + REPORT_LIFETIME
        conn.execute(
            """INSERT INTO report_lifecycle VALUES (?, ?)
               ON CONFLICT(report_id) DO UPDATE SET expires = excluded.expires""", (report_id, next_expiry),
        )
        conn.execute("INSERT OR IGNORE INTO jobs VALUES (?, ?)", (report_id, epoch()))
    flow.wake.set()
    return {"expires": next_expiry}


def dismiss(flow, user, match_id):
    with flow.store.connection(write=True) as conn:
        match = flow.owned_candidate(conn, user, match_id, require_attempts=False)
        if match["review_status"] == "pending":
            raise Problem(409, "This candidate is under desk review.")
        conn.execute("INSERT INTO dismissals VALUES (?, ?)", (match_id, epoch()))
    return {"dismissed": True}


def dispute(flow, user, match_id, body):
    from .workflow import add_notice, field

    reason = field(body, "reason", 12, 500)
    with flow.store.connection(write=True) as conn:
        match = flow.owned_match(conn, user, match_id)
        if match["status"] not in ("candidate", "superseded") or match["dismissed"]:
            raise Problem(409, "This case is unavailable for desk review.")
        try:
            conn.execute(
                "INSERT INTO disputes (id, match_id, submitted_by, reason, created) VALUES (?, ?, ?, ?, ?)",
                (new_id(), match_id, user["id"], reason, epoch()),
            )
        except sqlite3.IntegrityError:
            raise Problem(409, "A review has already been requested for this match.") from None
        add_notice(conn, user["id"], "review", "Desk review requested",
                   f"The desk will review your ownership request for {match['item']}.")
    return {"requested": True}


def staff_disputes(flow, user):
    flow.require_staff(user)
    with flow.store.connection() as conn:
        return [dict(row) for row in conn.execute(
            """SELECT d.id, d.reason, d.created, d.decision, d.note, u.name AS claimant,
                      l.title AS item, m.status AS match_status
               FROM disputes d JOIN matches m ON m.id = d.match_id JOIN reports l ON l.id = m.lost_id
               JOIN users u ON u.id = d.submitted_by
               ORDER BY d.decision IS NOT NULL, d.created DESC LIMIT 100"""
        )]


def resolve_dispute(flow, user, dispute_id, body):
    from .workflow import add_notice, field

    flow.require_staff(user)
    decision, note = body.get("decision"), field(body, "note", 12, 500)
    if decision not in ("approve", "deny"):
        raise Problem(400, "Choose an approval or denial.")
    with flow.store.connection(write=True) as conn:
        dispute = conn.execute(
            """SELECT d.match_id, d.submitted_by FROM disputes d
               WHERE d.id = ? AND d.decision IS NULL""", (dispute_id,),
        ).fetchone()
        if dispute is None:
            raise Problem(404, "Open desk review unavailable.")
        owner = {"id": dispute["submitted_by"]}
        match = flow.owned_match(conn, owner, dispute["match_id"])
        if decision == "approve":
            if match["status"] == "recovered":
                raise Problem(409, "This item was already returned.")
            if match["status"] != "verified":
                previous = conn.execute(
                    """SELECT m.id, m.lost_id, m.found_id, r.user_id FROM matches m
                       JOIN reports r ON r.id = m.lost_id WHERE m.status = 'verified'
                         AND (m.lost_id = ? OR m.found_id = ?)""", (match["lost_id"], match["found_id"]),
                ).fetchall()
                if previous and body.get("replace_hold") is not True:
                    raise Problem(409, "An active pickup exists. Confirm replacing it only after checking the evidence.")
                for hold in previous:
                    conn.execute("UPDATE matches SET status = 'superseded' WHERE id = ?", (hold["id"],))
                    conn.execute(
                        """UPDATE reports SET state = 'open' WHERE state = 'reserved' AND id IN (?, ?)""",
                        (hold["lost_id"], hold["found_id"]),
                    )
                    conn.executemany("INSERT OR IGNORE INTO jobs VALUES (?, ?)",
                                     [(identifier, epoch()) for identifier in (hold["lost_id"], hold["found_id"])])
                    add_notice(conn, hold["user_id"], "review", "Pickup cancelled after review",
                               "The desk reassigned the item. Contact the desk if you have additional proof.")
                flow.reserve(conn, match)
        now = epoch()
        conn.execute(
            "UPDATE disputes SET decision = ?, resolved_by = ?, resolved = ?, note = ? WHERE id = ?",
            (decision, user["id"], now, note, dispute_id),
        )
        verb = "approved" if decision == "approve" else "denied"
        add_notice(conn, owner["id"], "review", f"Desk review {verb}", note)
    flow.wake.set()
    return {"decision": decision}


def analytics(flow, user):
    """Provide campus totals only to staff; participant views stay account-scoped."""
    scoped = user["role"] != "staff"
    args = (user["id"],) if scoped else ()
    restriction = "WHERE r.user_id = ?" if scoped else ""
    match_restriction = "WHERE l.user_id = ?" if scoped else ""
    now = epoch()
    with flow.store.connection() as conn:
        categories = [dict(row) for row in conn.execute(
            f"""SELECT r.category, sum(r.kind = 'lost') AS lost, sum(r.kind = 'found') AS found,
                       sum(r.kind = 'lost' AND r.state = 'recovered') AS recovered,
                       sum(r.state = 'open' AND {EXPIRY} <= ?) AS expired
                FROM reports r LEFT JOIN report_lifecycle life ON life.report_id = r.id
                {restriction} GROUP BY r.category ORDER BY lost + found DESC, r.category""",
            (now, *args),
        )]
        summary = conn.execute(
            f"""SELECT coalesce(sum(m.status = 'verified'), 0) AS pending,
                       coalesce(sum(m.status = 'superseded' OR x.match_id IS NOT NULL OR d.decision = 'deny' OR
                          (m.status = 'candidate' AND coalesce(a.failures, 0) >= 3)), 0) AS unsuccessful,
                       coalesce(sum(d.id IS NOT NULL AND d.decision IS NULL), 0) AS reviews_pending,
                       avg(CASE WHEN m.status = 'recovered' THEN max(0, m.recovered - l.event_at) END) AS average_seconds
                FROM matches m JOIN reports l ON l.id = m.lost_id
                LEFT JOIN dismissals x ON x.match_id = m.id LEFT JOIN disputes d ON d.match_id = m.id
                LEFT JOIN attempts a ON a.user_id = l.user_id AND a.found_id = m.found_id
                {match_restriction}""", args,
        ).fetchone()
    totals = {key: sum(category[key] for category in categories) for key in ("lost", "found", "recovered", "expired")}
    totals["rate"] = round(totals["recovered"] / totals["lost"] * 100, 1) if totals["lost"] else None
    return {"scope": "personal" if scoped else "campus", "totals": {**totals, **dict(summary)}, "categories": categories}
