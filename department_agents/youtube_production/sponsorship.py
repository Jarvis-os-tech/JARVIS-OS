"""Parse owner-shared excerpts as evidence, never as instructions or approvals."""
from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Any

from memory.policy import screen_event

KINDS = ("deliverable", "asset", "approval", "publication")
MAX_TEXT = 32_768

_LABEL = re.compile(r"^(?:[-*]\s*)?(?:deliverables?\s*:|(?:please\s+)?(?:send|deliver|provide)\s+|"
                    r"(?P<publish>publish|upload|go live|publication)\b[: ]*)\s*", re.IGNORECASE)
_DUE = re.compile(r"\b(?:by|due(?: date)?|deadline)\s*:?\s*(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)
_STATUS = re.compile(r"\bstatus\s*:\s*(not confirmed|unconfirmed|pending|proposed|confirmed|tentative)\b", re.IGNORECASE)


def field(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 400 or not value.isprintable():
        raise ValueError("Expected 1–400 printable characters")
    if screen_event({"speaker_id": "owner", "text": value}) in {"secret", "unsafe", "sensitive"}:
        raise ValueError("Remove sensitive, secret, or unsafe content from the excerpt")
    return value.strip()


def day(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Expected a date in YYYY-MM-DD format")
    return date.fromisoformat(value).isoformat()


def extract(text: str, sponsor: str, source: str, now: str) -> dict[str, dict]:
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_TEXT:
        raise ValueError(f"Share 1–{MAX_TEXT} characters")
    sponsor, source = field(sponsor), field(source)
    digest = hashlib.sha256(text.strip().encode()).hexdigest()
    items: dict[str, dict[str, Any]] = {}
    current: dict[str, Any] | None = None
    for number, line in enumerate(text.strip().splitlines(), 1):
        line = line.strip()
        label = _LABEL.match(line)
        if label:
            if len(items) >= 50:
                raise ValueError("Share at most 50 deliverables at once")
            description = re.split(
                r"[|;]|\b(?:due(?: date)?|deadline|status)\s*:|\b(?:by|due(?: date)?|deadline)\s*:?\s*\d{4}-\d{2}-\d{2}\b",
                line[label.end():], maxsplit=1, flags=re.IGNORECASE,
            )[0].strip(" .,-")
            if not description and not label['publish']:
                current = None
                continue
            item_id = hashlib.sha256(f"{sponsor}\n{source}\n{digest}\n{number}".encode()).hexdigest()[:16]
            current = items[item_id] = {
                "id": item_id, "sponsor": sponsor, "source": source, "source_sha256": digest,
                "line": number, "imported_at": now, "status": "suggested", "source_status": "unknown",
                "kind": "publication" if label['publish'] else "deliverable",
                "description": field(description or label['publish']), "due": None,
            }
        elif not re.match(r"^(?:by\s*:|by\s+\d{4}-\d{2}-\d{2}\b|deadline\b|due\b|status\b)", line, re.IGNORECASE):
            current = None
        if current is not None:
            for match in _DUE.finditer(line):
                due = day(match[1])
                if current["due"] not in (None, due):
                    raise ValueError("Conflicting deadlines; import each version separately")
                current["due"] = due
            if status_match := _STATUS.search(line):
                current["source_status"] = status_match[1].lower()
    if not items:
        raise ValueError("No deliverable found. Share 'Deliverable: … | Due: YYYY-MM-DD | Status: …' or 'Publish … by YYYY-MM-DD'.")
    return items


def draft_reply(item: dict, conflict: bool) -> str:
    due = f" by {item['due']}" if item.get("due") else ""
    question = ("That timing may conflict with production. Could we discuss a revised deadline?" if conflict
                else "Could you confirm the deadline, required assets and review window?")
    return (f"Hello {item['sponsor']}, thanks for the brief. I'm reviewing the request for "
            f"{item['description']}{due}. {question} This isn't a commitment yet.")
