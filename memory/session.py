"""Session management — cross-channel persistent sessions.

Supports consolidation and decay.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import DEFAULT_CONFIG_DIR

_MESSAGE_TABLE = """
    CREATE TABLE IF NOT EXISTS session_messages (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT NOT NULL,
        role       TEXT NOT NULL,
        content    TEXT NOT NULL,
        channel    TEXT DEFAULT '',
        timestamp  REAL,
        metadata   TEXT DEFAULT '{}',
        FOREIGN KEY (session_id) REFERENCES sessions(session_id)
    )
"""


@dataclass(slots=True)
class SessionIdentity:
    """Canonical user identity across channels."""

    user_id: str
    display_name: str = ""
    # channel_type -> channel_user_id
    channel_ids: dict[str, str] = field(
        default_factory=dict,
    )


@dataclass(slots=True)
class SessionMessage:
    """A single message within a session."""

    role: str  # "user" | "assistant" | "system"
    content: str
    channel: str = ""
    timestamp: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Session:
    """A conversation session with cross-channel message history."""

    session_id: str = ""
    identity: SessionIdentity | None = None
    messages: list[SessionMessage] = field(default_factory=list)
    created_at: float = 0.0
    last_activity: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_message(self, role: str, content: str, *, channel: str = "", timestamp: float | None = None) -> None:
        self.messages.append(
            SessionMessage(
                role=role,
                content=content,
                channel=channel,
                timestamp=time.time() if timestamp is None else timestamp,
            )
        )
        self.last_activity = time.time()


class SessionStore:
    """SQLite-backed session persistence with consolidation and decay."""

    def __init__(
        self,
        db_path: str | Path = DEFAULT_CONFIG_DIR / "sessions.db",
        *,
        max_age_hours: float = float("inf"),
        consolidation_threshold: int = 0,
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self._db_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), timeout=30.0, check_same_thread=False)
        os.chmod(self._db_path, 0o600)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=30000")
        self._max_age_hours = max_age_hours
        self._consolidation_threshold = consolidation_threshold
        self._create_tables()

    def _create_tables(self) -> None:
        with self._lock:
            self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id    TEXT PRIMARY KEY,
                user_id       TEXT,
                display_name  TEXT DEFAULT '',
                channel_ids   TEXT DEFAULT '{}',
                created_at    REAL,
                last_activity REAL,
                metadata      TEXT DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_user
                ON sessions(user_id);
            CREATE TABLE IF NOT EXISTS companion_message_ids (
                external_id TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (external_id, role)
            );
        """)
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in self._conn.execute("PRAGMA table_info(companion_message_ids)")}
            if columns == {"external_id"}:
                self._conn.execute("ALTER TABLE companion_message_ids RENAME TO companion_message_ids_legacy")
                self._conn.execute(
                    "CREATE TABLE companion_message_ids (external_id TEXT NOT NULL, role TEXT NOT NULL DEFAULT '', "
                    "PRIMARY KEY (external_id, role))")
                self._conn.execute("INSERT INTO companion_message_ids (external_id) "
                                   "SELECT external_id FROM companion_message_ids_legacy")
                self._conn.execute("DROP TABLE companion_message_ids_legacy")
            schema = self._conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'session_messages'"
            ).fetchone()
            if schema and 'AUTOINCREMENT' not in schema[0].upper():
                self._conn.execute("ALTER TABLE session_messages RENAME TO session_messages_legacy")
                self._conn.execute(_MESSAGE_TABLE)
                self._conn.execute("""
                    INSERT INTO session_messages (id, session_id, role, content, channel, timestamp, metadata)
                    SELECT id, session_id, role, content, channel, timestamp, metadata
                    FROM session_messages_legacy
                """)
                self._conn.execute("CREATE TABLE session_message_migration (last_legacy_id INTEGER NOT NULL)")
                self._conn.execute("""
                    INSERT INTO session_message_migration
                    SELECT coalesce(max(id), 0) FROM session_messages_legacy
                """)
                self._conn.execute("DROP TABLE session_messages_legacy")
            else:
                self._conn.execute(_MESSAGE_TABLE)
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON session_messages(session_id)")

    def count_messages(self, user_id: str | None = None) -> int:
        """Count total conversation messages across continuous history."""
        with self._lock:
            if user_id:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM session_messages m "
                    "JOIN sessions s ON s.session_id = m.session_id "
                    "WHERE s.user_id = ?",
                    (user_id,),
                ).fetchone()
                return row[0] if row else 0
            row = self._conn.execute("SELECT COUNT(*) FROM session_messages").fetchone()
            return row[0] if row else 0

    def get_or_create(
        self,
        user_id: str,
        *,
        channel: str = "",
        channel_user_id: str = "",
        display_name: str = "",
    ) -> Session:
        """Get existing session for user or create a new one."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT session_id, user_id, display_name,"
                " channel_ids, created_at, last_activity,"
                " metadata "
                "FROM sessions WHERE user_id = ?"
                " ORDER BY last_activity DESC LIMIT 1",
                (user_id,),
            ).fetchone()

            if row:
                session_id = row[0]
                # Check age only if finite max_age_hours explicitly configured
                if self._max_age_hours < float("inf"):
                    age_hours = (time.time() - (row[5] or 0)) / 3600
                    if age_hours > self._max_age_hours:
                        # Session expired, create new
                        return self._create_session(
                            user_id,
                            channel,
                            channel_user_id,
                            display_name,
                        )

                channel_ids = json.loads(row[3]) if row[3] else {}
                if channel and channel_user_id:
                    channel_ids[channel] = channel_user_id
                    self._conn.execute(
                        "UPDATE sessions SET channel_ids = ?,"
                        " last_activity = ?"
                        " WHERE session_id = ?",
                        (json.dumps(channel_ids), time.time(), session_id),
                    )

                # Load messages
                messages = self._load_messages(session_id)

                return Session(
                    session_id=session_id,
                    identity=SessionIdentity(
                        user_id=row[1],
                        display_name=row[2] or display_name,
                        channel_ids=channel_ids,
                    ),
                    messages=messages,
                    created_at=row[4] or 0.0,
                    last_activity=row[5] or 0.0,
                    metadata=json.loads(row[6]) if row[6] else {},
                )

            return self._create_session(user_id, channel, channel_user_id, display_name)

    def _create_session(
        self,
        user_id: str,
        channel: str,
        channel_user_id: str,
        display_name: str,
    ) -> Session:
        session_id = uuid.uuid4().hex[:16]
        now = time.time()
        channel_ids = {channel: channel_user_id} if channel and channel_user_id else {}
        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (session_id, user_id,"
                " display_name, channel_ids,"
                " created_at, last_activity) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, user_id, display_name, json.dumps(channel_ids), now, now),
            )
        return Session(
            session_id=session_id,
            identity=SessionIdentity(
                user_id=user_id,
                display_name=display_name,
                channel_ids=channel_ids,
            ),
            created_at=now,
            last_activity=now,
        )

    def save_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        channel: str = "",
        metadata: dict[str, Any] | None = None,
        external_id: str = "",
        timestamp: float | None = None,
    ) -> bool:
        """Persist one message, deduplicated by external ID and role."""
        return bool(self.save_messages(
            session_id, [(role, content)], channel=channel, metadata=metadata,
            external_id=external_id, timestamp=timestamp))

    def save_messages(
        self,
        session_id: str,
        messages: list[tuple[str, str]],
        *,
        channel: str = "",
        metadata: dict[str, Any] | None = None,
        external_id: str = "",
        timestamp: float | None = None,
    ) -> list[str]:
        """Atomically persist the not-yet-seen roles for one external exchange."""
        saved = []
        with self._lock:
            with self._conn:
                for role, content in messages:
                    if external_id:
                        inserted = self._conn.execute(
                            "INSERT INTO companion_message_ids (external_id, role) SELECT ?, ? "
                            "WHERE NOT EXISTS (SELECT 1 FROM companion_message_ids WHERE external_id=? AND role='') "
                            "ON CONFLICT(external_id, role) DO NOTHING",
                            (external_id, role, external_id))
                        if not inserted.rowcount:
                            continue
                    self._conn.execute(
                        "INSERT INTO session_messages (session_id, role, content, channel, timestamp, metadata) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (session_id, role, content, channel,
                         timestamp if timestamp is not None else time.time(), json.dumps(metadata or {})))
                    saved.append(role)
                if saved:
                    self._conn.execute(
                        "UPDATE sessions SET last_activity=? WHERE session_id=?", (time.time(), session_id))
            if saved and self._consolidation_threshold > 0:
                count = self._conn.execute(
                    "SELECT COUNT(*) FROM session_messages WHERE session_id=?", (session_id,)).fetchone()[0]
                if count > self._consolidation_threshold:
                    self.consolidate(session_id)
        return saved

    @staticmethod
    def _is_protected_message(role: str, metadata: dict[str, Any]) -> bool:
        """Return True if a message holds an unfinished objective or task checkpoint."""
        if metadata.get("protected") or metadata.get("checkpoint") or metadata.get("resume_checkpoint"):
            return True
        if metadata.get("objective") and metadata.get("status") not in {"completed", "done", "cancelled"}:
            return True
        return bool(metadata.get("task_id") and metadata.get("status") in {"pending", "in_progress", "paused", "unfinished", None})

    def consolidate(self, session_id: str) -> None:
        """Consolidate old messages: summarize oldest half, keep recent half and protected state."""
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT id, role, content, channel, timestamp, metadata "
                "FROM session_messages WHERE session_id = ? ORDER BY timestamp, id",
                (session_id,),
            ).fetchall()
            if len(rows) <= self._consolidation_threshold // 2:
                return

            split = len(rows) // 2
            old_rows = rows[:split]

            summary_parts: list[str] = []
            delete_ids: list[int] = []
            for row_id, role, content, _channel, _ts, meta_raw in old_rows:
                meta = json.loads(meta_raw) if meta_raw else {}
                if self._is_protected_message(role, meta):
                    continue
                delete_ids.append(row_id)
                if len(summary_parts) < 10:
                    summary_parts.append(f"[{role}] {content[:100]}")

            if not delete_ids:
                return

            summary = "Session history summary:\n" + "\n".join(summary_parts)
            placeholders = ",".join("?" for _ in delete_ids)
            self._conn.execute(
                f"DELETE FROM session_messages WHERE id IN ({placeholders})",
                delete_ids,
            )
            self._conn.execute(
                "INSERT INTO session_messages"
                " (session_id, role, content,"
                " channel, timestamp) "
                "VALUES (?, 'system', ?, '', ?)",
                (session_id, summary, time.time()),
            )

    def decay(self, max_age_hours: float | None = None) -> int:
        """Remove sessions older than max_age_hours. Returns count removed."""
        age = max_age_hours if max_age_hours is not None else self._max_age_hours
        if age == float("inf"):
            return 0
        cutoff = time.time() - (age * 3600)
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            cur = self._conn.execute(
                "SELECT session_id FROM sessions WHERE last_activity < ?",
                (cutoff,),
            )
            session_ids = [row[0] for row in cur.fetchall()]
            for sid in session_ids:
                self._conn.execute(
                    "DELETE FROM session_messages WHERE session_id = ?",
                    (sid,),
                )
                self._conn.execute(
                    "DELETE FROM sessions WHERE session_id = ?",
                    (sid,),
                )
        return len(session_ids)

    def link_channel(self, session_id: str, channel: str, channel_user_id: str) -> None:
        """Link a channel identity to an existing session."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT channel_ids FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row:
                channel_ids = json.loads(row[0]) if row[0] else {}
                channel_ids[channel] = channel_user_id
                self._conn.execute(
                    "UPDATE sessions SET channel_ids = ? WHERE session_id = ?",
                    (json.dumps(channel_ids), session_id),
                )

    def list_sessions(
        self,
        *,
        active_only: bool = True,
        limit: int = 50,
    ) -> list[Session]:
        """List sessions, optionally filtering to active only."""
        sql = (
            "SELECT session_id, user_id, display_name,"
            " channel_ids, created_at, last_activity,"
            " metadata FROM sessions"
        )
        params: list = []
        if active_only:
            cutoff = time.time() - (self._max_age_hours * 3600)
            sql += " WHERE last_activity >= ?"
            params.append(cutoff)
        sql += " ORDER BY last_activity DESC LIMIT ?"
        params.append(limit)

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        sessions = []
        for row in rows:
            sessions.append(
                Session(
                    session_id=row[0],
                    identity=SessionIdentity(
                        user_id=row[1],
                        display_name=row[2] or "",
                        channel_ids=json.loads(row[3]) if row[3] else {},
                    ),
                    created_at=row[4] or 0.0,
                    last_activity=row[5] or 0.0,
                    metadata=json.loads(row[6]) if row[6] else {},
                )
            )
        return sessions

    def _load_messages(self, session_id: str) -> list[SessionMessage]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT role, content, channel, timestamp, metadata "
                "FROM session_messages WHERE session_id = ? ORDER BY timestamp",
                (session_id,),
            ).fetchall()
        return [
            SessionMessage(
                role=row[0],
                content=row[1],
                channel=row[2] or "",
                timestamp=row[3] or 0.0,
                metadata=json.loads(row[4]) if row[4] else {},
            )
            for row in rows
        ]

    def close(self) -> None:
        with self._lock:
            self._conn.close()


__all__ = ["Session", "SessionIdentity", "SessionMessage", "SessionStore"]
