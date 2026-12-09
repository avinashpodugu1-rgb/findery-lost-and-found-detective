"""Guided report drafting and account-scoped duplicate detection."""

import json

from . import attributes, evidence
from .cases import EXPIRY
from .store import Problem, epoch
from .validation import field

CATEGORY_HINTS = {
    "Bottle": {"bottle", "flask", "tumbler", "cylinder", "canteen", "thermos"},
    "Electronics": {"earbuds", "laptop", "phone", "charger", "tablet", "keyboard", "headset", "camera", "smartwatch"},
    "Wallet": {"wallet", "purse", "cardholder"},
    "ID": {"badge", "lanyard", "identification", "id", "credential", "pass"},
    "Book": {"book", "notebook", "textbook", "journal", "planner", "novel"},
    "Accessory": {"umbrella", "glasses", "scarf", "ring", "watch", "bracelet", "key", "keys"},
    "Bag": {"bag", "backpack", "briefcase", "satchel", "tote", "pouch"},
}


def draft(payload, encoders=None):
    kind, zone, event_at = (payload.get(key) for key in ("kind", "zone", "event_at"))
    if kind not in ("lost", "found") or not isinstance(zone, str) or zone not in evidence.ZONES:
        raise Problem(400, "Choose a report type and a campus zone.")
    if type(event_at) is not int or not epoch() - 365 * 86400 <= event_at <= epoch() + 600:
        raise Problem(400, "Choose a valid incident time.")
    item = field(payload, "item", 3, 80)
    appearance = field(payload, "appearance", 12, 300)
    detail = field(payload, "detail", 0, 250)
    tokens = set(evidence.terms(item))
    weights = {category: len(tokens & hints) for category, hints in CATEGORY_HINTS.items()}
    best = max(weights, key=weights.get)
    explanation = "Category suggested from item terms."
    if weights[best] == 0:
        best = encoders.suggest_category(item, appearance) if encoders else "Other"
        explanation = "Category suggested by the text encoder." if best != "Other" else "Review the category before filing."
    parts = [part.rstrip(". ") for part in (appearance, detail) if part]
    return {
        "kind": kind, "zone": zone, "event_at": event_at, "title": item, "category": best,
        "description": ". ".join(parts) + ".", "explanation": explanation,
    }


def duplicate(conn, user, report, tokens, details, visual):
    rows = conn.execute(
        f"""SELECT r.id, r.title, r.description, r.terms, r.visual FROM reports r
            LEFT JOIN report_lifecycle life ON life.report_id = r.id
            WHERE r.user_id = ? AND r.kind = ? AND r.category = ? AND r.zone = ?
              AND r.state = 'open' AND {EXPIRY} > ? AND r.event_at BETWEEN ? AND ?
            ORDER BY r.created DESC LIMIT 50""",
        (user["id"], report.kind, report.category, report.zone, epoch(),
         report.event_at - 36 * 3600, report.event_at + 36 * 3600),
    )
    for row in rows:
        prior = json.loads(row["terms"])
        if isinstance(prior, list):
            prior = {"words": prior, "attributes": attributes.describe(f"{row['title']} {row['description']}")}
        _, conflicts = attributes.compare(details, prior["attributes"])
        if conflicts:
            continue
        lexical = evidence.text_similarity(tokens, prior["words"])
        photo = evidence.photo_similarity(visual, json.loads(row["visual"])) if visual and row["visual"] else 0
        if lexical >= 0.79 or (lexical >= 0.43 and photo >= 0.94):
            return {"id": row["id"], "title": row["title"]}
    return None
