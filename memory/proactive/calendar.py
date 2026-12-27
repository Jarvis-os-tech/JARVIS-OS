"""Normalize read-only calendar snapshots for bounded proactive cards."""
from __future__ import annotations

from datetime import date, datetime, timezone


def parse_instant(raw) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("timestamp must be a string")
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return value


def normalize_events(raw_events) -> list[dict]:
    """Validate the bounded snapshot before any source reconciliation."""
    if not isinstance(raw_events, list) or len(raw_events) > 500:
        raise ValueError("calendar must contain at most 500 events")
    result = []
    for event in raw_events:
        if not isinstance(event, dict):
            raise ValueError("calendar event must be an object")
        identity = event.get("id")
        start = event.get("start")
        if not isinstance(identity, str) or not identity.strip() or len(identity) > 128:
            raise ValueError("calendar event id is invalid")
        if not isinstance(start, str):
            raise ValueError("calendar event start is invalid")
        try:
            if len(start) == 10:
                date.fromisoformat(start)
            else:
                parse_instant(start)
        except (ValueError, TypeError):
            raise ValueError("calendar event start is invalid") from None
        status = event.get("status", "confirmed")
        if not isinstance(status, str):
            status = "confirmed"
        summary = event.get("summary")
        if not isinstance(summary, str):
            summary = ""
        summary = "".join(ch for ch in summary if ch in "\n\t" or ord(ch) >= 32) if summary else ""
        goal_id = event.get("goal_id")
        if not isinstance(goal_id, str) or not goal_id.strip():
            goal_id = ""
        result.append(
            {
                "id": identity.strip(),
                "summary": " ".join(summary.split())[:200],
                "start": start,
                "end": event.get("end", start),
                "status": status.lower()[:32],
                "calendar_id": str(event.get("calendar_id", "primary"))[:128],
                "goal_id": goal_id[:64],
            }
        )
    return result


def utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")
