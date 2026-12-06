"""Durable administrative execution journal.

Records privileged intent before execution. A retry never replays an action,
including when the daemon stopped before the result could be recorded.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class AdminExecutionBlocked(Exception):
    """Raised when another execution blocks a new one."""
    def __init__(self, existing_id: str, message: str):
        self.existing_id = existing_id
        super().__init__(message)


class AdminExecutionJournal:
    """SQLite-backed journal for administrative executions with global reservation.

    Guarantees:
    - begin() atomically reserves the journal for one command across threads/processes/restarts
    - finish() only moves running->final, never replays or auto-resolves unknown
    - unknown state survives restarts and blocks all mutations until explicitly finished
    - corrupted/unwritable ledger fails closed (never silently disables journaling)
    """

    def __init__(self, path: Optional[Path] = None):
        if path is None:
            state_dir = Path(os.environ.get("XDG_STATE_HOME", f"{Path.home()}/.local/state")) / "jarvis"
            path = state_dir / "admin-execution.sqlite3"
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        except PermissionError:
            raise
        except OSError as exc:
            raise PermissionError(f"Cannot create journal directory: {exc}") from exc
        self._init_db()

    def _init_db(self) -> None:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS executions (
                execution_id TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                command_json TEXT NOT NULL,
                executable TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('running','returned','unknown')),
                returncode INTEGER,
                created_at REAL NOT NULL,
                finished_at REAL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_exec_state ON executions(state)")
        conn.commit()
        conn.close()
        self.path.chmod(0o600)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _canonical_fingerprint(self, argv: List[str]) -> str:
        """Stable hash of canonical argv (executable basename + args)."""
        canonical = [Path(argv[0]).name] + argv[1:]
        return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()

    def _filter_sensitive_argv(self, argv: List[str]) -> List[str]:
        """Filter potential secrets from argv for storage."""
        filtered = []
        skip_next = False
        for i, arg in enumerate(argv):
            if i > 0 and argv[i-1] in ("-p", "--password", "--passwd", "--token", "--key", "--secret"):
                filtered.append("***")
                continue
            if "=" in arg and not arg.startswith("-"):
                k, _, _ = arg.partition("=")
                if k.lower() in ("password", "passwd", "token", "key", "secret", "apikey", "api_key"):
                    filtered.append(f"{k}=***")
                else:
                    filtered.append(arg)
            else:
                filtered.append(arg)
        return filtered

    def begin(self, argv: List[str]) -> Tuple[str, str]:
        """Reserve execution globally. Returns (execution_id, fingerprint).

        Raises AdminExecutionBlocked if another running/unknown execution exists.
        """
        if not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("argv must be non-empty list of strings")

        fingerprint = self._canonical_fingerprint(argv)

        conn = self._connect()
        try:
            # Use IMMEDIATE transaction for proper locking across threads/processes
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Check for conflicting execution
                row = conn.execute(
                    "SELECT execution_id, state FROM executions WHERE state IN ('running', 'unknown') ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                if row:
                    existing_id, state = row
                    conn.rollback()
                    raise AdminExecutionBlocked(existing_id,
                        f"Another execution ({existing_id}) is {state}; cannot start new action")

                # Store filtered argv (without sensitive args) in command_json
                filtered_argv = self._filter_sensitive_argv(argv)
                exec_id = hashlib.sha256(f"{time.time()}:{os.getpid()}:{os.urandom(8).hex()}".encode()).hexdigest()[:16]
                now = time.time()
                conn.execute(
                    "INSERT INTO executions (execution_id, fingerprint, command_json, executable, state, created_at) VALUES (?, ?, ?, ?, 'running', ?)",
                    (exec_id, self._canonical_fingerprint(argv), json.dumps(filtered_argv, ensure_ascii=False), Path(argv[0]).name, time.time())
                )
                conn.commit()
                return exec_id, self._canonical_fingerprint(filtered_argv)
            except:
                conn.rollback()
                raise
        finally:
            conn.close()

    def finish(self, execution_id: str, state: str, returncode: Optional[int] = None) -> None:
        """Move execution to final state. Only 'returned' or 'unknown' accepted."""
        if state not in ("returned", "unknown"):
            raise ValueError(f"Invalid terminal state: {state}. Must be 'returned' or 'unknown'")
        if state == "returned" and returncode is None:
            raise ValueError("returncode required for 'returned' state")
        if state == "returned" and returncode is not None and returncode != 0:
            raise ValueError("'returned' requires returncode=0")

        conn = self._connect()
        try:
            with conn:
                row = conn.execute("SELECT state FROM executions WHERE execution_id = ?", (execution_id,)).fetchone()
                if not row:
                    raise ValueError(f"Execution {execution_id} not found")
                current = row[0]
                if current != "running":
                    raise ValueError(f"Execution {execution_id} is {current}; cannot finish")
                now = time.time()
                if state == "returned":
                    if returncode is None or returncode != 0:
                        raise ValueError("'returned' requires returncode=0")
                    conn.execute("UPDATE executions SET state='returned', returncode=?, finished_at=? WHERE execution_id=?",
                                 (returncode, time.time(), execution_id))
                else:  # unknown
                    if returncode is not None:
                        raise ValueError("'unknown' state must not have a returncode")
                    conn.execute("UPDATE executions SET state='unknown', finished_at=? WHERE execution_id=?",
                                 (time.time(), execution_id))
        finally:
            conn.close()

    def get_state(self, execution_id: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT execution_id, fingerprint, command_json, executable, state, returncode, created_at, finished_at "
                "FROM executions WHERE execution_id = ?", (execution_id,)
            ).fetchone()
            if not row:
                return None
            return {
                "execution_id": row[0],
                "fingerprint": row[1],
                "argv": json.loads(row[2]),
                "executable": row[3],
                "state": row[4],
                "returncode": row[5],
                "created_at": row[6],
                "finished_at": row[7],
            }
        finally:
            conn.close()

    def get_blocking(self) -> Optional[Dict[str, Any]]:
        """Return the running/unknown execution blocking new commands, if any."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT execution_id, fingerprint, command_json, executable, state, returncode, created_at, finished_at "
                "FROM executions WHERE state IN ('running', 'unknown') ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            return {
                "execution_id": row[0],
                "fingerprint": row[1],
                "argv": json.loads(row[2]),
                "executable": row[3],
                "state": row[4],
                "returncode": row[5],
                "created_at": row[6],
                "finished_at": row[7],
            }
        finally:
            conn.close()

    def list_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT execution_id, fingerprint, command_json, executable, state, returncode, created_at, finished_at "
                "FROM executions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [{
                "execution_id": r[0], "fingerprint": r[1], "argv": json.loads(r[2]),
                "executable": r[3], "state": r[4], "returncode": r[5],
                "created_at": r[6], "finished_at": r[7],
            } for r in rows]
        finally:
            conn.close()

    def cleanup_corrupted(self) -> int:
        """Delete executions with corrupted JSON or missing required fields. Returns count removed."""
        conn = self._connect()
        removed = 0
        try:
            with conn:
                rows = conn.execute("SELECT execution_id, command_json FROM executions").fetchall()
                for exec_id, cmd_json in rows:
                    try:
                        json.loads(cmd_json)
                    except (json.JSONDecodeError, TypeError):
                        conn.execute("DELETE FROM executions WHERE execution_id = ?", (exec_id,))
                        removed += 1
        finally:
            conn.close()
        return removed