"""Durable, local commitment inbox, independent of live voice."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time, timezone
from pathlib import Path
import os
import re
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

from .control import AutonomyControl

_UNSET = object()


def _stamp(value: datetime) -> float:
    if value.utcoffset() is None:
        raise ValueError("time must include a UTC offset")
    return value.timestamp()


def _text(value: str, *, maximum: int, required=False) -> str:
    if not isinstance(value, str):
        raise ValueError("text must be a string")
    value = " ".join(value.split())
    if len(value) > maximum or (required and not value):
        raise ValueError(f"text must be {'1' if required else '0'}–{maximum} characters")
    return value


@dataclass(frozen=True)
class QuietHours:
    start: time
    end: time
    zone: ZoneInfo

    @classmethod
    def parse(cls, value: str, zone: str) -> QuietHours:
        if not re.fullmatch(r"\d{2}:\d{2}-\d{2}:\d{2}", value):
            raise ValueError("quiet hours must be HH:MM-HH:MM")
        start, end = map(time.fromisoformat, value.split("-"))
        if start == end:
            raise ValueError("quiet hours must have distinct start and end times")
        return cls(start, end, ZoneInfo(zone))

    def contains(self, instant: datetime) -> bool:
        _stamp(instant)
        current = instant.astimezone(self.zone).time()
        if self.start < self.end:
            return self.start <= current < self.end
        return current >= self.start or current < self.end


@dataclass(frozen=True)
class Followup:
    id: str
    goal: str
    checkpoint: str
    due_at: float
    grace_seconds: int
    status: str
    message: str | None
    updated_at: float


class Followups:
    """One transaction both records a due follow-up and publishes its inbox item."""

    def __init__(self, root: Path):
        self.root = Path(root).expanduser().absolute()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.root / "followups.db"
        # Create with private permissions before SQLite opens it.
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        self.path.chmod(0o600)
        self.control = AutonomyControl(self.root / "control.db")
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS followup (
                id TEXT PRIMARY KEY, goal TEXT NOT NULL, checkpoint TEXT NOT NULL,
                due_at REAL NOT NULL, grace_seconds INTEGER NOT NULL,
                status TEXT NOT NULL CHECK(status IN
                    ('pending','ready','read','completed','cancelled','expired')),
                message TEXT, updated_at REAL NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS followup_due ON followup(status, due_at)")

    @contextmanager
    def _db(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def _get(db, id: str) -> Followup:
        row = db.execute("SELECT * FROM followup WHERE id = ?", (id,)).fetchone()
        if row is None:
            raise ValueError("unknown follow-up ID")
        return Followup(**dict(row))

    def get(self, id: str) -> Followup:
        with self._db() as db:
            return self._get(db, id)

    def add(self, goal: str, due: datetime, *, checkpoint: str = "", grace_minutes=120) -> Followup:
        if type(grace_minutes) is not int or not 1 <= grace_minutes <= 1440:
            raise ValueError("grace period must be 1–1440 minutes")
        id = uuid4().hex
        with self._db(write=True) as db:
            db.execute(
                "INSERT INTO followup VALUES (?,?,?,?,?,'pending',NULL,?)",
                (id, _text(goal, maximum=240, required=True), _text(checkpoint, maximum=1200),
                 _stamp(due), 60 * grace_minutes, datetime.now(timezone.utc).timestamp()),
            )
            return self._get(db, id)

    def update(self, id: str, *, checkpoint=_UNSET, due: datetime | None = None) -> Followup:
        with self._db(write=True) as db:
            item = self._get(db, id)
            if item.status != "pending" and not (item.status in {"ready", "read"} and due):
                raise ValueError("only pending follow-ups can be edited; snooze a delivered one")
            db.execute("""UPDATE followup SET checkpoint=?, due_at=?, status='pending',
                message=NULL, updated_at=? WHERE id=?""",
                (item.checkpoint if checkpoint is _UNSET else _text(checkpoint, maximum=1200),
                 item.due_at if due is None else _stamp(due),
                 datetime.now(timezone.utc).timestamp(), id))
            return self._get(db, id)

    def close(self, id: str, status: str) -> Followup:
        if status not in {"completed", "cancelled"}:
            raise ValueError("invalid closing status")
        with self._db(write=True) as db:
            item = self._get(db, id)
            if item.status in {"completed", "cancelled", "expired"} and item.status != status:
                raise ValueError("follow-up is already closed")
            db.execute("UPDATE followup SET status=?, message=NULL, updated_at=? WHERE id=?",
                       (status, datetime.now(timezone.utc).timestamp(), id))
            return self._get(db, id)

    def ack(self, id: str) -> Followup:
        with self._db(write=True) as db:
            item = self._get(db, id)
            if item.status not in {"ready", "read"}:
                raise ValueError("follow-up is not in the inbox")
            db.execute("UPDATE followup SET status='read', updated_at=? WHERE id=?",
                       (datetime.now(timezone.utc).timestamp(), id))
            return self._get(db, id)

    def _list(self, clause: str) -> list[Followup]:
        with self._db() as db:
            return [Followup(**dict(row)) for row in db.execute(
                f"SELECT * FROM followup {clause} ORDER BY due_at, id")]

    def inbox(self) -> list[Followup]:
        return self._list("WHERE status='ready'")

    def history(self) -> list[Followup]:
        return self._list("")

    def tick(self, now: datetime | None = None, *, quiet: QuietHours | None = None) -> list[str]:
        now = now or datetime.now(timezone.utc)
        instant = _stamp(now)
        if not self.control.get_state().can_run:
            return []
        published = []
        with self._db(write=True) as db:
            if not self.control.get_state().can_run:
                return []
            db.execute("""UPDATE followup SET status='expired', updated_at=?
                WHERE status='pending' AND due_at + grace_seconds <= ?""", (instant, instant))
            if quiet and quiet.contains(now):
                return []
            rows = db.execute("""SELECT * FROM followup WHERE status='pending' AND due_at <= ?
                ORDER BY due_at, id LIMIT 32""", (instant,)).fetchall()
            for row in rows:
                item = Followup(**dict(row))
                message = (f"{item.goal}: resume from {item.checkpoint}." if item.checkpoint else
                           f"{item.goal}: where did you stop last time?")
                db.execute("""UPDATE followup SET status='ready', message=?, updated_at=?
                    WHERE id=?""", (message, instant, item.id))
                published.append(item.id)
        return published
