"""Opt-in, read-only connectors with revocation and outage markers."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

MAX_FEED_BYTES = 256 * 1024


class SourceRevoked(PermissionError):
    """Raised before reading whenever a subscription is not enabled."""


def _read_json(path: Path):
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise OSError(f"source unavailable: {error.strerror or type(error).__name__}") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError("source is not a regular file")
        if info.st_uid != os.getuid():
            raise OSError("source is not owned by this user")
        if info.st_size > MAX_FEED_BYTES:
            raise ValueError("source feed exceeds size limit")
        with os.fdopen(fd, encoding="utf-8") as stream:
            raw = stream.read(MAX_FEED_BYTES + 1)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    if len(raw.encode("utf-8")) > MAX_FEED_BYTES:
        raise ValueError("source feed exceeds size limit")
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("source feed is not valid JSON") from None


def read_feed(path: Path):
    """Single bounded read boundary used by every connector."""
    return _read_json(path)


def calendar_records(payload, scope: dict | None = None) -> list[dict]:
    """Accept either a list or {"events": [...]} and apply the scoped calendar."""
    if isinstance(payload, dict):
        payload = payload.get("events")
    if not isinstance(payload, list):
        raise TypeError("calendar feed must contain an events list")
    wanted = (scope or {}).get("calendar_id")
    records = []
    for event in payload:
        if not isinstance(event, dict):
            raise TypeError("calendar event must be an object")
        if wanted and str(event.get("calendar_id", "primary")) != wanted:
            continue
        records.append(event)
    return records


def checkpoint_records(payload, scope: dict | None = None) -> list[dict]:
    """Accept a list or {"checkpoints": [...]}, apply optional goal scope."""
    if isinstance(payload, dict):
        payload = payload.get("checkpoints", payload.get("events"))
    if not isinstance(payload, list):
        raise TypeError("checkpoint feed must contain a checkpoints list")
    wanted = (scope or {}).get("goal_id")
    records = []
    for record in payload:
        if not isinstance(record, dict):
            continue
        if wanted and record.get("goal_id") != wanted:
            continue
        records.append(record)
    return records


def battery_records(payload, scope: dict | None = None) -> list[dict]:
    """Accept battery status payload: {percent, status, charging, timestamp}."""
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        raise TypeError("battery feed must contain a list of battery status objects")
    records = []
    for record in payload:
        if not isinstance(record, dict):
            continue
        # Validate required fields
        if "percent" not in record or "status" not in record:
            continue
        records.append(record)
    return records


def reminders_records(payload, scope: dict | None = None) -> list[dict]:
    """Accept reminders payload: list of {id, title, due_at, source, message}."""
    if isinstance(payload, dict):
        payload = payload.get("reminders", payload.get("events"))
    if not isinstance(payload, list):
        raise TypeError("reminders feed must contain a reminders list")
    wanted_source = (scope or {}).get("source")
    records = []
    for record in payload:
        if not isinstance(record, dict):
            continue
        if wanted_source and record.get("source") != wanted_source:
            continue
        if "id" not in record or "title" not in record or "due_at" not in record:
            continue
        records.append(record)
    return records


def schedule_records(payload, scope: dict | None = None) -> list[dict]:
    """Accept schedule payload: list of {id, title, start, end, type, source}."""
    if isinstance(payload, dict):
        payload = payload.get("schedule", payload.get("events"))
    if not isinstance(payload, list):
        raise TypeError("schedule feed must contain a schedule list")
    wanted_type = (scope or {}).get("type")
    records = []
    for record in payload:
        if not isinstance(record, dict):
            continue
        if wanted_type and record.get("type") != wanted_type:
            continue
        if "id" not in record or "title" not in record or "start" not in record:
            continue
        records.append(record)
    return records


def study_records(payload, scope: dict | None = None) -> list[dict]:
    """Accept study tracking payload: list of {goal_id, session_start, session_end, topic, progress}."""
    if isinstance(payload, dict):
        payload = payload.get("sessions", payload.get("events"))
    if not isinstance(payload, list):
        raise TypeError("study feed must contain a sessions list")
    wanted_goal = (scope or {}).get("goal_id")
    records = []
    for record in payload:
        if not isinstance(record, dict):
            continue
        if wanted_goal and record.get("goal_id") != wanted_goal:
            continue
        if "goal_id" not in record or "topic" not in record:
            continue
        records.append(record)
    return records
