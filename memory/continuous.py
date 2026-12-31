"""Continuous logical memory namespace, durable task state, and entity registry.

Implements:
- FR-01: Continuous logical memory namespace (session_ids are diagnostic only).
- FR-02 / FR-03: Durable working_memory and task_state tables with optimistic
  locking (state_version) and idempotency_key deduplication.
- FR-04: Entity Registry with stable entity_id, canonical_name, aliases, paths,
  relationships, resolve_entity(), and register_rename().
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import DEFAULT_CONFIG_DIR


class OptimisticLockError(RuntimeError):
    """Raised when a task_state update fails the state_version check."""


@dataclass(slots=True)
class WorkingMemoryEntry:
    key: str
    value: Any
    session_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    updated_at: float = 0.0
    state_version: int = 1


@dataclass(slots=True)
class TaskState:
    task_id: str
    objective: str
    related_entities: list[str] = field(default_factory=list)
    status: str = "pending"
    completed_steps: list[str] = field(default_factory=list)
    pending_steps: list[str] = field(default_factory=list)
    current_step: str = ""
    resume_checkpoint: str = ""
    last_updated: float = 0.0
    state_version: int = 1
    session_id: str = ""
    idempotency_key: str = ""


@dataclass(slots=True)
class EntityRecord:
    entity_id: str
    canonical_name: str
    aliases: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    relationships: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = 0.0
    updated_at: float = 0.0


@dataclass(slots=True)
class EntityResolution:
    status: str  # "matched" | "ambiguous" | "not_found"
    entity: EntityRecord | None = None
    candidates: list[EntityRecord] = field(default_factory=list)


class ContinuousMemoryStore:
    """SQLite-backed continuous memory, task state, and entity registry."""

    def __init__(
        self,
        db_path: str | Path = DEFAULT_CONFIG_DIR / "continuous_memory.db",
    ) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        import os as _os
        fd = _os.open(self._db_path, _os.O_RDWR | _os.O_CREAT | _os.O_NOFOLLOW, 0o600)
        _os.close(fd)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), timeout=30.0, check_same_thread=False)
        _os.chmod(self._db_path, 0o600)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=30000")
        self._conn.row_factory = sqlite3.Row
        self._create_tables()

    def _create_tables(self) -> None:
        with self._lock:
            self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS working_memory (
                key           TEXT PRIMARY KEY,
                value_json    TEXT NOT NULL,
                session_id    TEXT DEFAULT '',
                metadata_json TEXT DEFAULT '{}',
                updated_at    REAL NOT NULL,
                state_version INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS task_state (
                task_id           TEXT PRIMARY KEY,
                objective         TEXT NOT NULL,
                related_entities  TEXT DEFAULT '[]',
                status            TEXT NOT NULL DEFAULT 'pending',
                completed_steps   TEXT DEFAULT '[]',
                pending_steps     TEXT DEFAULT '[]',
                current_step      TEXT DEFAULT '',
                resume_checkpoint TEXT DEFAULT '',
                last_updated      REAL NOT NULL,
                state_version     INTEGER NOT NULL DEFAULT 1,
                session_id        TEXT DEFAULT '',
                idempotency_key   TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS task_idempotency (
                idempotency_key TEXT PRIMARY KEY,
                task_id         TEXT NOT NULL,
                state_version   INTEGER NOT NULL,
                created_at      REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS entities (
                entity_id      TEXT PRIMARY KEY,
                canonical_name TEXT NOT NULL,
                aliases        TEXT DEFAULT '[]',
                paths          TEXT DEFAULT '[]',
                relationships  TEXT DEFAULT '{}',
                metadata       TEXT DEFAULT '{}',
                created_at     REAL NOT NULL,
                updated_at     REAL NOT NULL
            );
        """)

    # ------------------------------------------------------------------
    # Working Memory (FR-01, FR-02) - session_id is diagnostic only
    # ------------------------------------------------------------------

    def put_working_memory(
        self,
        key: str,
        value: Any,
        *,
        session_id: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> WorkingMemoryEntry:
        now = time.time()
        val_json = json.dumps(value, ensure_ascii=False)
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT state_version FROM working_memory WHERE key = ?",
                (key,),
            ).fetchone()
            new_version = (row["state_version"] + 1) if row else 1
            self._conn.execute(
                """
                INSERT INTO working_memory
                    (key, value_json, session_id, metadata_json, updated_at, state_version)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    session_id = excluded.session_id,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at,
                    state_version = excluded.state_version
                """,
                (key, val_json, session_id, meta_json, now, new_version),
            )
        return WorkingMemoryEntry(
            key=key,
            value=value,
            session_id=session_id,
            metadata=metadata or {},
            updated_at=now,
            state_version=new_version,
        )

    def get_working_memory(self, key: str) -> WorkingMemoryEntry | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM working_memory WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        return WorkingMemoryEntry(
            key=row["key"],
            value=json.loads(row["value_json"]),
            session_id=row["session_id"] or "",
            metadata=json.loads(row["metadata_json"] or "{}"),
            updated_at=row["updated_at"],
            state_version=row["state_version"],
        )

    def list_working_memory(self) -> list[WorkingMemoryEntry]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM working_memory ORDER BY updated_at DESC"
            ).fetchall()
        return [
            WorkingMemoryEntry(
                key=r["key"],
                value=json.loads(r["value_json"]),
                session_id=r["session_id"] or "",
                metadata=json.loads(r["metadata_json"] or "{}"),
                updated_at=r["updated_at"],
                state_version=r["state_version"],
            )
            for r in rows
        ]

    def delete_working_memory(self, key: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM working_memory WHERE key = ?", (key,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Task State (FR-02, FR-03) - Optimistic locking + Idempotency
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> TaskState:
        return TaskState(
            task_id=row["task_id"],
            objective=row["objective"],
            related_entities=json.loads(row["related_entities"] or "[]"),
            status=row["status"],
            completed_steps=json.loads(row["completed_steps"] or "[]"),
            pending_steps=json.loads(row["pending_steps"] or "[]"),
            current_step=row["current_step"] or "",
            resume_checkpoint=row["resume_checkpoint"] or "",
            last_updated=row["last_updated"],
            state_version=row["state_version"],
            session_id=row["session_id"] or "",
            idempotency_key=row["idempotency_key"] or "",
        )

    def create_task(
        self,
        task_id: str,
        objective: str,
        *,
        related_entities: list[str] | None = None,
        status: str = "pending",
        completed_steps: list[str] | None = None,
        pending_steps: list[str] | None = None,
        current_step: str = "",
        resume_checkpoint: str = "",
        session_id: str = "",
        idempotency_key: str = "",
    ) -> TaskState:
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                existing_key = self._conn.execute(
                    "SELECT task_id FROM task_idempotency WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if existing_key is not None:
                    existing = self.get_task(existing_key["task_id"])
                    if existing is not None:
                        return existing

            self._conn.execute(
                """
                INSERT INTO task_state (
                    task_id, objective, related_entities, status,
                    completed_steps, pending_steps, current_step,
                    resume_checkpoint, last_updated, state_version,
                    session_id, idempotency_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    task_id,
                    objective,
                    json.dumps(related_entities or [], ensure_ascii=False),
                    status,
                    json.dumps(completed_steps or [], ensure_ascii=False),
                    json.dumps(pending_steps or [], ensure_ascii=False),
                    current_step,
                    resume_checkpoint,
                    now,
                    session_id,
                    idempotency_key,
                ),
            )
            if idempotency_key:
                self._conn.execute(
                    "INSERT INTO task_idempotency (idempotency_key, task_id, state_version, created_at) "
                    "VALUES (?, ?, 1, ?)",
                    (idempotency_key, task_id, now),
                )
        task = self.get_task(task_id)
        assert task is not None
        return task

    def get_task(self, task_id: str) -> TaskState | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM task_state WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return self._row_to_task(row) if row is not None else None

    def list_tasks(
        self,
        *,
        status: str | None = None,
        include_completed: bool = True,
    ) -> list[TaskState]:
        sql = "SELECT * FROM task_state"
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        elif not include_completed:
            clauses.append("status != 'completed'")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY last_updated DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_task(r) for r in rows]

    def update_task(
        self,
        task_id: str,
        *,
        expected_version: int,
        objective: str | None = None,
        related_entities: list[str] | None = None,
        status: str | None = None,
        completed_steps: list[str] | None = None,
        pending_steps: list[str] | None = None,
        current_step: str | None = None,
        resume_checkpoint: str | None = None,
        session_id: str | None = None,
        idempotency_key: str = "",
    ) -> TaskState:
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                seen = self._conn.execute(
                    "SELECT task_id FROM task_idempotency WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if seen is not None:
                    existing = self.get_task(seen["task_id"])
                    if existing is not None:
                        return existing

            row = self._conn.execute(
                "SELECT * FROM task_state WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Task {task_id!r} not found")

            new_version = expected_version + 1
            cur = self._conn.execute(
                """
                UPDATE task_state SET
                    objective = ?,
                    related_entities = ?,
                    status = ?,
                    completed_steps = ?,
                    pending_steps = ?,
                    current_step = ?,
                    resume_checkpoint = ?,
                    last_updated = ?,
                    state_version = ?,
                    session_id = ?,
                    idempotency_key = ?
                WHERE task_id = ? AND state_version = ?
                """,
                (
                    objective if objective is not None else row["objective"],
                    json.dumps(related_entities, ensure_ascii=False)
                    if related_entities is not None
                    else row["related_entities"],
                    status if status is not None else row["status"],
                    json.dumps(completed_steps, ensure_ascii=False)
                    if completed_steps is not None
                    else row["completed_steps"],
                    json.dumps(pending_steps, ensure_ascii=False)
                    if pending_steps is not None
                    else row["pending_steps"],
                    current_step if current_step is not None else row["current_step"],
                    resume_checkpoint if resume_checkpoint is not None else row["resume_checkpoint"],
                    now,
                    new_version,
                    session_id if session_id is not None else row["session_id"],
                    idempotency_key or row["idempotency_key"],
                    task_id,
                    expected_version,
                ),
            )
            if cur.rowcount == 0:
                raise OptimisticLockError(
                    f"Version mismatch for task {task_id!r}: expected {expected_version}"
                )
            if idempotency_key:
                self._conn.execute(
                    "INSERT INTO task_idempotency (idempotency_key, task_id, state_version, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (idempotency_key, task_id, new_version, now),
                )

        updated = self.get_task(task_id)
        assert updated is not None
        return updated

    # ------------------------------------------------------------------
    # Entity Registry (FR-04)
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_entity(row: sqlite3.Row) -> EntityRecord:
        return EntityRecord(
            entity_id=row["entity_id"],
            canonical_name=row["canonical_name"],
            aliases=json.loads(row["aliases"] or "[]"),
            paths=json.loads(row["paths"] or "[]"),
            relationships=json.loads(row["relationships"] or "{}"),
            metadata=json.loads(row["metadata"] or "{}"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def register_entity(
        self,
        canonical_name: str,
        *,
        entity_id: str | None = None,
        aliases: list[str] | None = None,
        paths: list[str] | None = None,
        relationships: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> EntityRecord:
        eid = entity_id or f"ent_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO entities (
                    entity_id, canonical_name, aliases, paths,
                    relationships, metadata, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_id) DO UPDATE SET
                    canonical_name = excluded.canonical_name,
                    aliases = excluded.aliases,
                    paths = excluded.paths,
                    relationships = excluded.relationships,
                    metadata = excluded.metadata,
                    updated_at = excluded.updated_at
                """,
                (
                    eid,
                    canonical_name,
                    json.dumps(aliases or [], ensure_ascii=False),
                    json.dumps(paths or [], ensure_ascii=False),
                    json.dumps(relationships or {}, ensure_ascii=False),
                    json.dumps(metadata or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        rec = self.get_entity(eid)
        assert rec is not None
        return rec

    def get_entity(self, entity_id: str) -> EntityRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM entities WHERE entity_id = ?",
                (entity_id,),
            ).fetchone()
        return self._row_to_entity(row) if row is not None else None

    def resolve_entity(self, query: str) -> EntityResolution:
        q = query.strip().lower()
        if not q:
            return EntityResolution(status="not_found", entity=None, candidates=[])

        with self._lock:
            rows = self._conn.execute("SELECT * FROM entities").fetchall()
        entities = [self._row_to_entity(r) for r in rows]

        exact: list[EntityRecord] = []
        partial: list[EntityRecord] = []
        for ent in entities:
            tokens = [ent.entity_id, ent.canonical_name, *ent.aliases, *ent.paths]
            lowered = [t.lower() for t in tokens if t]
            if q in lowered:
                exact.append(ent)
            elif any(q in t for t in lowered):
                partial.append(ent)

        matches = exact if exact else partial
        if len(matches) == 1:
            return EntityResolution(status="matched", entity=matches[0], candidates=matches)
        if len(matches) > 1:
            return EntityResolution(status="ambiguous", entity=None, candidates=matches)
        return EntityResolution(status="not_found", entity=None, candidates=[])

    def register_rename(self, old_path: str, new_path: str) -> list[EntityRecord]:
        now = time.time()
        updated: list[EntityRecord] = []
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            rows = self._conn.execute("SELECT * FROM entities").fetchall()
            for row in rows:
                ent = self._row_to_entity(row)
                if old_path not in ent.paths:
                    continue
                new_paths = [new_path if p == old_path else p for p in ent.paths]
                # Deduplicate while preserving order
                dedup_paths = list(dict.fromkeys(new_paths))
                new_aliases = list(ent.aliases)
                if old_path not in new_aliases:
                    new_aliases.append(old_path)
                self._conn.execute(
                    "UPDATE entities SET paths = ?, aliases = ?, updated_at = ? WHERE entity_id = ?",
                    (
                        json.dumps(dedup_paths, ensure_ascii=False),
                        json.dumps(new_aliases, ensure_ascii=False),
                        now,
                        ent.entity_id,
                    ),
                )
                refreshed = self.get_entity(ent.entity_id)
                if refreshed is not None:
                    updated.append(refreshed)
        return updated

    def close(self) -> None:
        with self._lock:
            self._conn.close()


__all__ = [
    "ContinuousMemoryStore",
    "EntityRecord",
    "EntityResolution",
    "OptimisticLockError",
    "TaskState",
    "WorkingMemoryEntry",
]
