"""Reproducible, fictional campus cases for the self-contained demo."""

import base64
import secrets
from pathlib import Path

from . import evidence
from .store import epoch

PEOPLE = {
    "owner": ("avery", "Avery Morgan", "member"),
    "finder": ("jordan", "Jordan Lee", "member"),
    "desk": ("campusdesk", "Campus Desk", "staff"),
}
DEMO_PHOTOS = Path(__file__).with_name("demo_photos")


def load_photo(name, alternate=False):
    photo = (DEMO_PHOTOS / f"{name}.rgb").read_bytes()
    if alternate:
        # A shifted, slightly darker copy simulates a second capture for the demo.
        size = evidence.PHOTO_SIZE
        photo = bytes(round(photo[(y * size + min(x + 4, size - 1)) * 3 + channel] * 0.96)
                      for y in range(size) for x in range(size) for channel in range(3))
    return base64.b64encode(photo).decode("ascii")


def demo_user(store, role):
    entry = PEOPLE.get(role) if isinstance(role, str) else None
    if not entry:
        return None
    with store.connection() as conn:
        row = conn.execute("SELECT id, username, name, role FROM users WHERE username = ?", (entry[0],)).fetchone()
        return dict(row) if row else None


def seed(workflow):
    with workflow.store.connection() as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return
    users = {
        key: workflow.account({"username": username, "name": name, "password": secrets.token_urlsafe(24)}, role)
        for key, (username, name, role) in PEOPLE.items()
    }
    now = epoch()

    def report(person, kind, category, title, description, zone, hours, photo, answers=None, alternate=False):
        body = {"kind": kind, "category": category, "title": title, "description": description,
                "zone": zone, "event_at": now - hours * 3600, "photo": load_photo(photo, alternate)}
        if answers:
            body["questions"] = [{"index": index, "answer": answer} for index, answer in enumerate(answers)]
        return workflow.add_report(users[person], body)

    wallet = report("owner", "lost", "Wallet", "Brown leather wallet",
                    "Brown leather wallet with a slim fold and smooth caramel finish.",
                    "Main Entrance", 96, "wallet")
    report("finder", "found", "Wallet", "Brown leather wallet",
           "Brown leather wallet with a slim fold and smooth caramel finish.",
           "Main Entrance", 95, "wallet", ("green fabric lining", "paper star"), alternate=True)
    while workflow.process_job():
        pass
    pair = next(match for match in workflow.dashboard(users["owner"])["matches"] if match["lost_id"] == wallet)
    outcome = workflow.verify(users["owner"], pair["id"], {"answers": ["green fabric lining", "paper star"]})
    workflow.recover(users["desk"], pair["id"], {"code": outcome["pickup_code"]})

    report("owner", "lost", "Electronics", "White wireless earbuds",
           "White wireless earbuds charging case with a rounded hinge and matte silicone cover.",
           "Science Hall", 25, "earbuds")
    report("owner", "lost", "Bottle", "Forest green water bottle",
           "Forest green insulated steel water bottle with gray loop cap and white mountain sticker.",
           "Central Library", 4, "bottle")
    report("finder", "found", "Bottle", "Forest green steel bottle",
           "Forest green insulated steel water flask with grey loop cap and small white mountain decal.",
           "Central Library", 3, "bottle", ("white mountain sticker\nwhite mountain decal", "violet triangle"),
           alternate=True)
    report("finder", "found", "Accessory", "Navy folding umbrella",
           "Navy folding umbrella with a dark wooden handle and woven wrist strap.",
           "North Residence", 1, "umbrella", ("silver zigzag on strap", "red stitched inside seam"))
    while workflow.process_job():
        pass
    workflow.mark_read(users["owner"])
    with workflow.store.connection(write=True) as conn:
        conn.execute("UPDATE notices SET seen = 0 WHERE user_id = ? AND id = "
                     "(SELECT max(id) FROM notices WHERE user_id = ?)",
                     (users["owner"]["id"], users["owner"]["id"]))
