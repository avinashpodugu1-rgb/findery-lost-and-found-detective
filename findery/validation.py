"""Validate report data before storing photos, proofs, or matching jobs."""

import base64
import binascii
from dataclasses import dataclass

from . import evidence
from .store import Problem, epoch


@dataclass(frozen=True, slots=True)
class ReportDraft:
    """A normalized report ready to be indexed and stored."""

    kind: str
    category: str
    title: str
    description: str
    zone: str
    event_at: int
    rgb: bytes | None
    proofs: tuple[tuple[str, tuple[str, ...]], ...]


def field(payload, key, low, high):
    value = payload.get(key)
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise Problem(400, f"Enter {key.replace('_', ' ')} with {low}–{high} characters.")
    if any(ord(character) < 32 and character not in "\n\r\t" for character in value):
        raise Problem(400, f"Remove control characters from {key.replace('_', ' ')}.")
    return value.strip()


def _photo(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) != evidence.PHOTO_BYTES * 4 // 3:
        raise Problem(400, "Upload a supported photo or remove the attachment.")
    try:
        rgb = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise Problem(400, "Upload a supported photo or remove the attachment.") from None
    if len(rgb) != evidence.PHOTO_BYTES:
        raise Problem(400, "Invalid photo size.")
    return rgb


def _answer_variants(question):
    answers = {
        evidence.normalize(line)
        for line in field(question, "answer", 4, 240).splitlines()
        if line.strip()
    }
    if not 1 <= len(answers) <= 4 or any(not 4 <= len(answer) <= 120 for answer in answers):
        raise Problem(400, "Use distinct answers of 4–120 characters, with up to four variants each.")
    return answers


def _ownership_proofs(questions, category):
    if not isinstance(questions, list) or len(questions) != 2:
        raise Problem(400, "Add two private ownership questions.")
    choices = evidence.CATEGORIES[category]
    proofs = []
    used_questions = set()
    used_answers = set()
    for question in questions:
        index = question.get("index") if isinstance(question, dict) else None
        if type(index) is not int or index not in range(len(choices)) or index in used_questions:
            raise Problem(400, "Choose two different ownership questions.")
        answers = _answer_variants(question)
        if answers & used_answers:
            raise Problem(400, "Use distinct answers of 4–120 characters, with up to four variants each.")
        used_questions.add(index)
        used_answers.update(answers)
        proofs.append((choices[index], tuple(sorted(answers))))
    return tuple(proofs)


def parse_report(payload):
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
    rgb = _photo(payload.get("photo"))
    proofs = _ownership_proofs(payload.get("questions"), category) if kind == "found" else ()
    return ReportDraft(
        kind=kind, category=category, title=title, description=description,
        zone=zone, event_at=event_at, rgb=rgb, proofs=proofs,
    )
