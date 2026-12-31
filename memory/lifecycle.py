"""Revisioned erasure (7-day trash), consent queue, capture controls, and projection outbox.

Uses dedicated tables inside knowledge.db so existing KnowledgeStore.entries
schema and contracts remain intact.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from itertools import chain
from pathlib import Path
from uuid import uuid4

from .knowledge import KnowledgeStore
from .policy import clean_text, screen_event

TRASH_RETENTION_DAYS = 7
CONSENT_TTL_SECONDS = 300
MAX_PENDING_CONSENT = 32

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id TEXT PRIMARY KEY, text TEXT NOT NULL, kind TEXT NOT NULL,
    key TEXT NOT NULL, source TEXT NOT NULL, evidence TEXT,
    confidence REAL NOT NULL, status TEXT NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, family TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'user', author TEXT NOT NULL DEFAULT '',
    agent_id TEXT NOT NULL DEFAULT '', observed_at REAL,
    expires_at REAL, authority TEXT NOT NULL DEFAULT 'agent',
    sensitivity TEXT NOT NULL DEFAULT 'private', superseded_by TEXT,
    source_hash TEXT NOT NULL DEFAULT '', evidence_refs TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS revisions (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT, family TEXT NOT NULL,
    snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trash_entries (
    id TEXT PRIMARY KEY,
    family TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    text TEXT NOT NULL,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    scope TEXT NOT NULL,
    sensitivity TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    deleted_at REAL NOT NULL,
    purge_after REAL NOT NULL,
    edited_at REAL
);
CREATE INDEX IF NOT EXISTS idx_trash_purge ON trash_entries(purge_after);

CREATE TABLE IF NOT EXISTS tombstones (
    item_key TEXT PRIMARY KEY,
    erased_at REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS consent_queue (
    event_id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    category TEXT NOT NULL,
    scope TEXT NOT NULL,
    reason TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_consent_expires ON consent_queue(expires_at);

CREATE TABLE IF NOT EXISTS capture_controls (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    paused INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
INSERT OR IGNORE INTO capture_controls(id, paused, updated_at) VALUES (1, 0, 0);

CREATE TABLE IF NOT EXISTS private_sessions (
    session_id TEXT PRIMARY KEY,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS vault_projections (
    day TEXT PRIMARY KEY,
    zone TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    applied INTEGER NOT NULL DEFAULT 0,
    checksum TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_highlights (
    day TEXT PRIMARY KEY,
    source_digest TEXT NOT NULL,
    model TEXT NOT NULL,
    highlights_json TEXT NOT NULL,
    omitted INTEGER NOT NULL DEFAULT 0,
    records_considered INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
"""


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


class MemoryLifecycle:
    """SQLite lifecycle manager for trash, tombstones, consent, capture gates, and projections."""

    def __init__(self, db_path: Path | str, *, clock=time.time) -> None:
        self.path = Path(db_path)
        self._clock = clock

    @contextmanager
    def _connection(self, write: bool = False):
        if not write and not self.path.exists():
            yield None
            return
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
            os.chmod(self.path, 0o600)
        uri = self.path.resolve().as_uri() + ("?mode=rw" if write else "?mode=ro")
        conn = sqlite3.connect(uri, uri=True, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            if write:
                conn.execute("PRAGMA secure_delete=ON")
                conn.execute("BEGIN IMMEDIATE")
                for stmt in _SCHEMA.split(";"):
                    if stmt.strip():
                        conn.execute(stmt)
            else:
                # Read-only callers may inspect an older knowledge.db that lacks lifecycle tables.
                existing = {
                    r[0]
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                if "trash_entries" not in existing:
                    yield None
                    return
            yield conn
            if write:
                conn.commit()
        except BaseException:
            if write:
                conn.rollback()
            raise
        finally:
            conn.close()

    # ---- Consent queue -----------------------------------------------------

    def queue_consent(
        self,
        *,
        text: str,
        category: str,
        scope: str,
        reason: str,
        payload: dict,
        event_id: str | None = None,
    ) -> dict:
        now = self._clock()
        eid = event_id or ("evt_" + uuid4().hex)
        expires = now + CONSENT_TTL_SECONDS
        with self._connection(write=True) as conn:
            if "correction_id" in payload and not conn.execute(
                    "SELECT 1 FROM entries WHERE id=? AND scope=? AND updated_at=? AND status='active'",
                    (payload["correction_id"], scope, payload["updated_at"])).fetchone():
                raise ValueError("memory changed before confirmation")
            conn.execute("DELETE FROM consent_queue WHERE expires_at <= ?", (now,))
            count = conn.execute("SELECT COUNT(*) FROM consent_queue").fetchone()[0]
            if count >= MAX_PENDING_CONSENT:
                raise ValueError("consent queue full")
            conn.execute(
                "INSERT OR REPLACE INTO consent_queue "
                "(event_id, text, category, scope, reason, payload_json, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    eid,
                    text,
                    category,
                    scope,
                    reason,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    expires,
                ),
            )
        return {
            "status": "confirmation_required",
            "operation": "REQUEST_CONFIRMATION",
            "event_id": eid,
            "reason": reason,
            "expires_at": _iso(expires),
            "recallable": False,
            "quarantined": False,
        }

    def pending_consent(self) -> list[dict]:
        now = self._clock()
        with self._connection(write=False) as conn:
            if conn is None:
                return []
            rows = conn.execute(
                "SELECT event_id, text, category, scope, reason, created_at, expires_at "
                "FROM consent_queue WHERE expires_at > ? ORDER BY created_at, event_id",
                (now,),
            ).fetchall()
            return [
                {
                    "event_id": r["event_id"],
                    "text": r["text"],
                    "category": r["category"],
                    "scope": r["scope"],
                    "reason": r["reason"],
                    "created_at": _iso(r["created_at"]),
                    "expires_at": _iso(r["expires_at"]),
                }
                for r in rows
            ]

    def consume_consent(self, event_id: str, allow: bool, *, scope: str = "user") -> dict | None:
        if type(allow) is not bool:
            raise ValueError("explicit boolean allow is required")
        now = self._clock()
        with self._connection(write=True) as conn:
            row = conn.execute(
                "SELECT * FROM consent_queue WHERE event_id=? AND scope=?", (event_id, scope)
            ).fetchone()
            if row is None:
                raise KeyError(event_id)
            conn.execute("DELETE FROM consent_queue WHERE event_id=?", (event_id,))
            if not allow or row["expires_at"] <= now:
                return None
            payload = json.loads(row["payload_json"])
            payload["event_id"] = event_id
            payload["reason"] = row["reason"]
            return payload

    # ---- Soft delete / 7-day trash / restore / purge -----------------------

    @staticmethod
    def _remove_active(conn, entry):
        row = conn.execute(
            "SELECT family FROM entries WHERE id=? AND scope=? AND updated_at=? AND status='active'",
            (entry["id"], entry["scope"], entry["updated_at"])).fetchone()
        if row is None:
            raise ValueError("memory changed before erasure")
        KnowledgeStore._delete_family(conn, row["family"])

    def move_to_trash(
        self,
        entry: dict,
        *,
        revisions: list[dict] | None = None,
        facts: list[dict] | None = None,
        version: int = 1,
    ) -> dict:
        now = self._clock()
        purge_at = now + TRASH_RETENTION_DAYS * 86400
        mid = entry["id"]
        snapshot = {
            "entry": entry,
            "revisions": revisions or [],
            "facts": facts or [],
        }
        with self._connection(write=True) as conn:
            self._remove_active(conn, entry)
            existing = conn.execute(
                "SELECT version, purge_after FROM trash_entries WHERE id=?", (mid,)
            ).fetchone()
            next_version = (existing["version"] + 1) if existing else max(1, int(version))
            effective_purge = existing["purge_after"] if existing else purge_at
            conn.execute(
                "INSERT OR REPLACE INTO trash_entries "
                "(id, family, snapshot_json, text, kind, key, scope, sensitivity, version, deleted_at, purge_after, edited_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    mid,
                    mid,
                    json.dumps(snapshot, ensure_ascii=False),
                    entry["text"],
                    entry["kind"],
                    entry.get("key", ""),
                    entry.get("scope", "user"),
                    entry.get("sensitivity", "private"),
                    next_version,
                    now,
                    effective_purge,
                ),
            )
        return {
            "operation": "SOFT_DELETE",
            "memory_id": mid,
            "version": next_version,
            "deleted_at": _iso(now),
            "purge_after": _iso(effective_purge),
            "recoverable_days": TRASH_RETENTION_DAYS,
            "message": "Removed from active memory; recoverable for seven days from removal.",
        }

    def list_trash(self, *, offset: int = 0, limit: int = 50, scope: str | None = None) -> list[dict]:
        now = self._clock()
        with self._connection(write=False) as conn:
            if conn is None:
                return []
            rows = conn.execute(
                "SELECT id, text, kind, key, scope, sensitivity, version, deleted_at, purge_after, edited_at, "
                "json_extract(snapshot_json, '$.entry.evidence.sensitive') AS sensitive "
                "FROM trash_entries WHERE purge_after > ? AND (? IS NULL OR scope=?) "
                "ORDER BY deleted_at DESC, id LIMIT ? OFFSET ?",
                (now, scope, scope, limit, offset),
            ).fetchall()
            return [
                {
                    "memory_id": r["id"],
                    "text": r["text"],
                    "kind": r["kind"],
                    "key": r["key"],
                    "scope": r["scope"],
                    "sensitive": bool(r["sensitive"]),
                    "sensitivity": r["sensitivity"],
                    "version": r["version"],
                    "deleted_at": _iso(r["deleted_at"]),
                    "purge_after": _iso(r["purge_after"]),
                    "edited_at": _iso(r["edited_at"]),
                }
                for r in rows
            ]

    def get_trash(self, memory_id: str) -> dict | None:
        now = self._clock()
        with self._connection(write=False) as conn:
            if conn is None:
                return None
            row = conn.execute(
                "SELECT * FROM trash_entries WHERE id=?", (memory_id,)
            ).fetchone()
            if row is None:
                return None
            if row["purge_after"] <= now:
                raise ValueError("recovery period ended")
            data = dict(row)
            data["snapshot"] = json.loads(data.pop("snapshot_json"))
            return data

    def edit_trash(self, memory_id: str, new_text: str) -> dict:
        if not isinstance(new_text, str) or not 1 <= len(new_text.strip()) <= 1000:
            raise ValueError("replacement text must be 1 to 1000 characters")
        cleaned = clean_text(new_text)
        verdict = screen_event({"text": cleaned, "source_type": "user", "speaker_id": "owner"})
        if verdict in ("secret", "unsafe", "ambiguous"):
            raise ValueError(f"replacement rejected ({verdict})")
        now = self._clock()
        with self._connection(write=True) as conn:
            row = conn.execute(
                "SELECT * FROM trash_entries WHERE id=?", (memory_id,)
            ).fetchone()
            if row is None:
                raise KeyError(memory_id)
            if row["purge_after"] <= now:
                raise ValueError("recovery period ended")
            snapshot = json.loads(row["snapshot_json"])
            ev = snapshot.get("entry", {}).get("evidence") or {}
            was_sensitive = row["sensitivity"] == "sensitive" or (isinstance(ev, dict) and ev.get("sensitive") is True)
            if verdict == "sensitive" and not was_sensitive:
                raise ValueError("sensitivity escalation requires restore and consent")
            snapshot["entry"]["text"] = cleaned
            next_version = row["version"] + 1
            conn.execute(
                "UPDATE trash_entries SET text=?, snapshot_json=?, version=?, edited_at=? WHERE id=?",
                (cleaned, json.dumps(snapshot, ensure_ascii=False), next_version, now, memory_id),
            )
        return {
            "operation": "EDIT_TRASH",
            "memory_id": memory_id,
            "version": next_version,
            "text": cleaned,
            "edited_at": _iso(now),
        }

    def restore_decision(self, item: dict) -> None:
        """Move the entire audited family back atomically, preserving IDs and evidence."""
        entry = item["snapshot"]["entry"]
        revisions = item["snapshot"]["revisions"]
        with self._connection(write=True) as conn:
            if conn.execute("SELECT 1 FROM entries WHERE scope=? AND status='active' "
                            "AND ((key<>'' AND key=?) OR (text=? AND kind='decision'))",
                            (entry["scope"], entry["key"], entry["text"])).fetchone():
                raise ValueError("conflicting current memory prevents restore")
            if not conn.execute("DELETE FROM trash_entries WHERE id=? AND version=? AND purge_after>?",
                                (entry["id"], item["version"], self._clock())).rowcount:
                raise ValueError("decision no longer available in trash")
            retired = (revision for revision in revisions if revision['status'] == 'superseded')
            for row in chain(retired, (entry,)):
                conn.execute(
                    "INSERT INTO entries (id,text,kind,key,source,evidence,confidence,status,created_at,updated_at,"
                    "family,scope,author,agent_id,observed_at,expires_at,authority,sensitivity,superseded_by,"
                    "source_hash,evidence_refs) VALUES (:id,:text,:kind,:key,:source,:evidence,:confidence,:status,"
                    ":created_at,:updated_at,:family,:scope,:author,:agent_id,:observed_at,:expires_at,:authority,"
                    ":sensitivity,:superseded_by,:source_hash,:evidence_refs)",
                    dict(row, family=entry["id"], evidence=json.dumps(row["evidence"]),
                         evidence_refs=json.dumps(row["evidence_refs"])))
            conn.executemany("INSERT INTO revisions(family,snapshot) VALUES (?,?)",
                             ((entry["id"], json.dumps(r)) for r in revisions))

    def pop_trash(self, memory_id: str) -> dict:
        now = self._clock()
        with self._connection(write=True) as conn:
            row = conn.execute(
                "SELECT * FROM trash_entries WHERE id=?", (memory_id,)
            ).fetchone()
            if row is None:
                raise KeyError(memory_id)
            if row["purge_after"] <= now:
                raise ValueError("recovery period ended")
            snapshot = json.loads(row["snapshot_json"])
            conn.execute("DELETE FROM trash_entries WHERE id=?", (memory_id,))
            return {
                "memory_id": memory_id,
                "version": row["version"],
                "snapshot": snapshot,
            }

    def purge_trash(self, memory_id: str, *, reason: str = "manual purge", active: dict | None = None) -> dict:
        now = self._clock()
        with self._connection(write=True) as conn:
            if active is not None:
                self._remove_active(conn, active)
            row = conn.execute(
                "SELECT id FROM trash_entries WHERE id=?", (memory_id,)
            ).fetchone()
            deleted = 0
            if row is not None:
                deleted = conn.execute(
                    "DELETE FROM trash_entries WHERE id=?", (memory_id,)
                ).rowcount
            conn.execute(
                "INSERT OR REPLACE INTO tombstones (item_key, erased_at, reason) VALUES (?, ?, ?)",
                (memory_id, now, reason[:200]),
            )
        return {"operation": "PURGED", "memory_id": memory_id, "deleted": deleted}

    def record_tombstone(self, item_key: str, *, reason: str = "purged") -> None:
        now = self._clock()
        with self._connection(write=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO tombstones (item_key, erased_at, reason) VALUES (?, ?, ?)",
                (item_key, now, reason[:200]),
            )

    def is_tombstoned(self, item_key: str) -> bool:
        with self._connection(write=False) as conn:
            if conn is None:
                return False
            return (
                conn.execute(
                    "SELECT 1 FROM tombstones WHERE item_key=?", (item_key,)
                ).fetchone()
                is not None
            )

    def maintain(self) -> dict:
        now = self._clock()
        with self._connection(write=True) as conn:
            expired_rows = conn.execute(
                "SELECT id FROM trash_entries WHERE purge_after <= ?", (now,)
            ).fetchall()
            purged = 0
            for row in expired_rows:
                conn.execute(
                    "INSERT OR REPLACE INTO tombstones (item_key, erased_at, reason) VALUES (?, ?, ?)",
                    (row["id"], now, "7-day retention elapsed"),
                )
            if expired_rows:
                purged = conn.execute(
                    "DELETE FROM trash_entries WHERE purge_after <= ?", (now,)
                ).rowcount
            expired_consent = conn.execute(
                "DELETE FROM consent_queue WHERE expires_at <= ?", (now,)
            ).rowcount
        return {
            "purged_trash": purged,
            "expired_consent": expired_consent,
            "checked_at": _iso(now),
        }

    # ---- Capture controls & private sessions -------------------------------

    def set_capture_paused(self, paused: bool) -> dict:
        now = self._clock()
        with self._connection(write=True) as conn:
            conn.execute(
                "INSERT INTO capture_controls (id, paused, updated_at) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET paused=excluded.paused, updated_at=excluded.updated_at",
                (int(bool(paused)), now),
            )
        return {"paused": bool(paused), "updated_at": _iso(now)}

    def mark_private_session(self, session_id: str) -> dict:
        if not session_id or not isinstance(session_id, str):
            raise ValueError("session_id must be a nonempty string")
        now = self._clock()
        with self._connection(write=True) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO private_sessions (session_id, created_at) VALUES (?, ?)",
                (session_id, now),
            )
        return {"private_session": session_id}

    def is_capture_permitted(self, session_id: str = "") -> bool:
        with self._connection(write=False) as conn:
            if conn is None:
                return True
            row = conn.execute("SELECT paused FROM capture_controls WHERE id=1").fetchone()
            if row is not None and row["paused"]:
                return False
            if session_id:
                priv = conn.execute(
                    "SELECT 1 FROM private_sessions WHERE session_id=?", (session_id,)
                ).fetchone()
                if priv is not None:
                    return False
        return True

    def capture_status(self) -> dict:
        with self._connection(write=False) as conn:
            if conn is None:
                return {"paused": False, "private_sessions": []}
            row = conn.execute("SELECT paused, updated_at FROM capture_controls WHERE id=1").fetchone()
            sessions = [
                r[0]
                for r in conn.execute(
                    "SELECT session_id FROM private_sessions ORDER BY created_at"
                ).fetchall()
            ]
            return {
                "paused": bool(row["paused"]) if row else False,
                "updated_at": _iso(row["updated_at"]) if row and row["updated_at"] else None,
                "private_sessions": sessions,
            }

    # ---- Obsidian projection outbox & daily NIM highlights -----------------

    def mark_projection(self, day: str, zone: str, checksum: str | None, *, error: str | None = None) -> None:
        now = self._clock()
        with self._connection(write=True) as conn:
            if error:
                conn.execute(
                    "INSERT INTO vault_projections (day, zone, revision, applied, checksum, attempts, last_error, updated_at) "
                    "VALUES (?, ?, 1, 0, ?, 1, ?, ?) "
                    "ON CONFLICT(day) DO UPDATE SET revision=revision+1, attempts=attempts+1, last_error=?, updated_at=?",
                    (day, zone, checksum, error[:200], now, error[:200], now),
                )
            else:
                conn.execute(
                    "INSERT INTO vault_projections (day, zone, revision, applied, checksum, attempts, last_error, updated_at) "
                    "VALUES (?, ?, 1, 1, ?, 0, NULL, ?) "
                    "ON CONFLICT(day) DO UPDATE SET zone=excluded.zone, revision=revision+1, applied=revision+1, "
                    "checksum=excluded.checksum, attempts=0, last_error=NULL, updated_at=excluded.updated_at",
                    (day, zone, checksum, now),
                )

    def projection_status(self) -> list[dict]:
        with self._connection(write=False) as conn:
            if conn is None:
                return []
            rows = conn.execute(
                "SELECT day, zone, revision, applied, checksum, attempts, last_error, updated_at "
                "FROM vault_projections ORDER BY day DESC LIMIT 30"
            ).fetchall()
            return [dict(r) for r in rows]

    @staticmethod
    def _is_unfinished_highlight(item: dict) -> bool:
        """Return True if a highlight item represents an unfinished objective or task checkpoint."""
        if not isinstance(item, dict):
            return False
        status = str(item.get("status", "")).lower()
        if status in {"pending", "in_progress", "paused", "unfinished"}:
            return True
        if item.get("unfinished") is True or item.get("resume_checkpoint"):
            return True
        kind = str(item.get("type", "")).lower()
        if kind in {"objective", "checkpoint", "task_checkpoint"} and status not in {"completed", "done", "cancelled"}:
            return True
        return False

    def save_highlights(
        self,
        day: str,
        *,
        source_digest: str,
        model: str,
        highlights: list[dict],
        omitted: int = 0,
        records_considered: int = 0,
    ) -> None:
        now = self._clock()
        with self._connection(write=True) as conn:
            merged = list(highlights)
            row = conn.execute(
                "SELECT highlights_json FROM daily_highlights WHERE day=?",
                (day,),
            ).fetchone()
            if row is not None and row["highlights_json"]:
                existing = json.loads(row["highlights_json"])
                seen_ids = {
                    item.get("task_id") or item.get("id")
                    for item in merged
                    if isinstance(item, dict) and (item.get("task_id") or item.get("id"))
                }
                seen_serialized = {
                    json.dumps(item, sort_keys=True, ensure_ascii=False)
                    for item in merged
                }
                for item in existing:
                    if not self._is_unfinished_highlight(item):
                        continue
                    item_id = item.get("task_id") or item.get("id")
                    if item_id and item_id in seen_ids:
                        continue
                    serialized = json.dumps(item, sort_keys=True, ensure_ascii=False)
                    if serialized in seen_serialized:
                        continue
                    merged.append(item)

            conn.execute(
                "INSERT OR REPLACE INTO daily_highlights "
                "(day, source_digest, model, highlights_json, omitted, records_considered, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    day,
                    source_digest,
                    model,
                    json.dumps(merged, ensure_ascii=False),
                    int(omitted),
                    int(records_considered),
                    now,
                ),
            )

    def get_highlights(self, day: str) -> dict | None:
        with self._connection(write=False) as conn:
            if conn is None:
                return None
            row = conn.execute(
                "SELECT * FROM daily_highlights WHERE day=?", (day,)
            ).fetchone()
            if row is None:
                return None
            return {
                "day": row["day"],
                "source_digest": row["source_digest"],
                "model": row["model"],
                "highlights": json.loads(row["highlights_json"]),
                "omitted": row["omitted"],
                "records_considered": row["records_considered"],
                "created_at": _iso(row["created_at"]),
            }


__all__ = [
    "CONSENT_TTL_SECONDS",
    "MAX_PENDING_CONSENT",
    "MemoryLifecycle",
    "TRASH_RETENTION_DAYS",
]
