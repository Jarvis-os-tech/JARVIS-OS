"""Append-only activity ledger with deterministic status transitions."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from .events import MAX_PAYLOAD_BYTES, _payload

CURRENT_SCHEMA_VERSION = 2


class ActivityStatus(str, Enum):
    OBSERVED = "observed"
    PLANNED = "planned"
    RUNNING = "running"
    UNVERIFIED = "unverified"
    INTERRUPTED = "interrupted"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class Activity:
    id: str
    event_id: str | None
    kind: str
    summary: str
    details: dict[str, Any]
    status: ActivityStatus
    created_at: str
    updated_at: str


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class ActivityLedger:
    """Local persistent log; each method opens an isolated SQLite connection."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        self._lock = threading.RLock()
        self._initialize()

    def _secure_permissions(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            sidecar = Path(f"{self.path}{suffix}")
            if sidecar.exists():
                try:
                    os.chmod(sidecar, 0o600)
                except OSError:
                    pass

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(self.path, timeout=30)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA busy_timeout = 30000")
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = FULL")
            self._secure_permissions()
        except Exception:
            connection.close()
            raise
        return connection

    @contextmanager
    def _session(self):
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._lock, self._session() as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > CURRENT_SCHEMA_VERSION:
                raise RuntimeError(
                    f"unsupported activity ledger schema version {version} > {CURRENT_SCHEMA_VERSION}"
                )
            if version < 0:
                raise RuntimeError(f"invalid activity ledger schema version {version}")
            if version == CURRENT_SCHEMA_VERSION:
                return
            connection.execute("BEGIN IMMEDIATE")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > CURRENT_SCHEMA_VERSION:
                raise RuntimeError(
                    f"unsupported activity ledger schema version {version} > {CURRENT_SCHEMA_VERSION}"
                )
            if version < 0:
                raise RuntimeError(f"invalid activity ledger schema version {version}")
            if version < 1:
                old = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='proactive_activity'"
                ).fetchone()
                if old and "'unverified'" not in old["sql"]:
                    connection.execute("ALTER TABLE proactive_activity RENAME TO proactive_activity_legacy")
                connection.execute("""CREATE TABLE IF NOT EXISTS proactive_activity (
                    id TEXT PRIMARY KEY,
                    event_id TEXT,
                    kind TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    details TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('observed','planned','running','unverified','interrupted','succeeded','failed','cancelled')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )""")
                if old and "'unverified'" not in old["sql"]:
                    connection.execute("INSERT INTO proactive_activity SELECT * FROM proactive_activity_legacy")
                    connection.execute("DROP TABLE proactive_activity_legacy")
                connection.execute("CREATE INDEX IF NOT EXISTS proactive_activity_created ON proactive_activity(created_at, id)")
                connection.execute("CREATE INDEX IF NOT EXISTS proactive_activity_event ON proactive_activity(event_id)")
                connection.execute("PRAGMA user_version = 1")
                version = 1
            if version < 2:
                old_exec = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='proactive_execution'"
                ).fetchone()
                if old_exec and "FOREIGN KEY" not in old_exec["sql"].upper():
                    orphans = connection.execute(
                        "SELECT COUNT(*) FROM proactive_execution e "
                        "LEFT JOIN proactive_activity a ON a.id = e.activity_id "
                        "WHERE a.id IS NULL"
                    ).fetchone()[0]
                    if orphans:
                        raise RuntimeError(
                            f"cannot migrate proactive_execution: {orphans} orphaned activity_id row(s)"
                        )
                    connection.execute("ALTER TABLE proactive_execution RENAME TO proactive_execution_legacy")
                connection.execute("""CREATE TABLE IF NOT EXISTS proactive_execution (
                    activity_id TEXT PRIMARY KEY,
                    record TEXT NOT NULL,
                    FOREIGN KEY (activity_id) REFERENCES proactive_activity(id) ON DELETE CASCADE
                )""")
                if old_exec and "FOREIGN KEY" not in old_exec["sql"].upper():
                    connection.execute(
                        "INSERT INTO proactive_execution (activity_id, record) "
                        "SELECT activity_id, record FROM proactive_execution_legacy"
                    )
                    connection.execute("DROP TABLE proactive_execution_legacy")
                if connection.execute("PRAGMA foreign_key_check").fetchall():
                    raise RuntimeError("foreign key integrity check failed during activity ledger migration")
                connection.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION}")

    def save_execution(self, activity_id: str, record: Mapping[str, Any]) -> None:
        encoded = _payload(record)
        with self._lock, self._session() as connection:
            connection.execute("INSERT OR REPLACE INTO proactive_execution VALUES (?, ?)",
                               (activity_id, encoded))

    def executions(self, *, pending_only=False) -> dict[str, dict[str, Any]]:
        with self._lock, self._session() as connection:
            query = "SELECT e.activity_id, e.record FROM proactive_execution e JOIN proactive_activity a ON a.id=e.activity_id"
            if pending_only:
                query += " WHERE a.status IN ('planned','running')"
            return {row['activity_id']: json.loads(row['record']) for row in connection.execute(query)}

    def execution(self, activity_id: str) -> dict[str, Any] | None:
        with self._lock, self._session() as connection:
            row = connection.execute('SELECT record FROM proactive_execution WHERE activity_id=?',
                                     (activity_id,)).fetchone()
            return json.loads(row['record']) if row else None

    @staticmethod
    def _row(row: sqlite3.Row) -> Activity:
        return Activity(row["id"], row["event_id"], row["kind"], row["summary"],
                        json.loads(row["details"]), ActivityStatus(row["status"]),
                        row["created_at"], row["updated_at"])

    def append(self, kind: str, summary: str, *, details: Mapping[str, Any] | None = None,
               event_id: str | None = None, status: ActivityStatus | str = ActivityStatus.OBSERVED,
               activity_id: str | None = None) -> Activity:
        if not isinstance(kind, str) or not kind.strip() or len(kind.encode("utf-8")) > 128:
            raise ValueError("kind must be non-empty and at most 128 bytes")
        if not isinstance(summary, str) or not summary.strip() or len(summary.encode("utf-8")) > 4096:
            raise ValueError("summary must be non-empty and at most 4096 bytes")
        if event_id is not None and (not isinstance(event_id, str) or not event_id or len(event_id) > 128):
            raise ValueError("event_id must be a non-empty string of at most 128 characters")
        try:
            normalized_status = ActivityStatus(status)
        except ValueError as exc:
            raise ValueError("unknown activity status") from exc
        if normalized_status not in (ActivityStatus.OBSERVED, ActivityStatus.PLANNED):
            raise ValueError("new activity status must be observed or planned")
        encoded = _payload({} if details is None else details)
        if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise ValueError("activity details exceed payload limit")
        identifier = activity_id or str(uuid.uuid4())
        if not isinstance(identifier, str) or not identifier or len(identifier) > 128:
            raise ValueError("activity_id must be a non-empty string of at most 128 characters")
        timestamp = _now()
        with self._lock, self._session() as connection:
            connection.execute(
                "INSERT INTO proactive_activity (id, event_id, kind, summary, details, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (identifier, event_id, kind, summary, encoded,
                 normalized_status.value, timestamp, timestamp))
            return self._row(connection.execute("SELECT * FROM proactive_activity WHERE id=?", (identifier,)).fetchone())

    def get(self, activity_id: str) -> Activity | None:
        with self._lock, self._session() as connection:
            row = connection.execute("SELECT * FROM proactive_activity WHERE id=?", (activity_id,)).fetchone()
            return self._row(row) if row else None

    def list(self, *, limit: int = 100, before: str | None = None,
             before_id: str | None = None, event_id: str | None = None) -> list[Activity]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        if before_id is not None and before is None:
            raise ValueError("before_id requires before")
        query = "SELECT * FROM proactive_activity WHERE 1=1"
        args: list[Any] = []
        if before is not None:
            if before_id is not None:
                query += " AND (created_at, id) < (?, ?)"
                args.extend((before, before_id))
            else:
                query += " AND created_at < ?"
                args.append(before)
        if event_id is not None:
            query += " AND event_id = ?"
            args.append(event_id)
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        args.append(limit)
        with self._lock, self._session() as connection:
            return [self._row(row) for row in connection.execute(query, args)]

    def transition(
        self,
        activity_id: str,
        status: ActivityStatus | str,
        *,
        expected_status: ActivityStatus | str | None = None,
        allow_retry: bool = False,
    ) -> Activity:
        try:
            target = ActivityStatus(status)
        except ValueError as exc:
            raise ValueError("unknown activity status") from exc
        expected: ActivityStatus | None = None
        if expected_status is not None:
            try:
                expected = ActivityStatus(expected_status)
            except ValueError as exc:
                raise ValueError("unknown expected activity status") from exc
        allowed = {
            ActivityStatus.OBSERVED: {ActivityStatus.PLANNED, ActivityStatus.CANCELLED},
            ActivityStatus.PLANNED: {ActivityStatus.RUNNING, ActivityStatus.CANCELLED, ActivityStatus.FAILED, ActivityStatus.INTERRUPTED},
            ActivityStatus.RUNNING: {ActivityStatus.SUCCEEDED, ActivityStatus.FAILED, ActivityStatus.CANCELLED,
                                     ActivityStatus.UNVERIFIED, ActivityStatus.INTERRUPTED},
            ActivityStatus.UNVERIFIED: set(),
            ActivityStatus.INTERRUPTED: set(),
            ActivityStatus.SUCCEEDED: set(),
            ActivityStatus.FAILED: {ActivityStatus.PLANNED, ActivityStatus.CANCELLED},
            ActivityStatus.CANCELLED: set(),
        }
        with self._lock, self._session() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM proactive_activity WHERE id=?", (activity_id,)).fetchone()
            if row is None:
                raise KeyError(activity_id)
            current = ActivityStatus(row["status"])
            if expected is not None and current != expected:
                raise ValueError(
                    f"activity status conflict: expected {expected.value}, found {current.value}"
                )
            if current == ActivityStatus.FAILED and target == ActivityStatus.PLANNED and not allow_retry:
                raise ValueError("invalid activity transition: failed -> planned requires allow_retry=True")
            if target != current and target not in allowed[current]:
                raise ValueError(f"invalid activity transition: {current.value} -> {target.value}")
            if target != current:
                cursor = connection.execute(
                    "UPDATE proactive_activity SET status=?, updated_at=? WHERE id=? AND status=?",
                    (target.value, _now(), activity_id, current.value),
                )
                if cursor.rowcount != 1:
                    raise ValueError(f"activity status conflict while transitioning {activity_id}")
            return self._row(connection.execute("SELECT * FROM proactive_activity WHERE id=?", (activity_id,)).fetchone())

