"""Private SQLite state for proactive awareness, follow-ups, and durable cards."""
from __future__ import annotations

import os
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS control (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    paused INTEGER NOT NULL CHECK (paused IN (0, 1)),
    stop_all INTEGER NOT NULL CHECK (stop_all IN (0, 1)),
    revision INTEGER NOT NULL CHECK (revision >= 0),
    updated_at REAL NOT NULL
);
INSERT OR IGNORE INTO control VALUES (1, 0, 0, 0, 0);

CREATE TABLE IF NOT EXISTS routine (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    settings TEXT NOT NULL DEFAULT '{}',
    activity TEXT NOT NULL DEFAULT 'unknown',
    application TEXT NOT NULL DEFAULT '',
    observed_at REAL NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO routine (id) VALUES (1);

CREATE TABLE IF NOT EXISTS goals (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'completed', 'cancelled')),
    generation INTEGER NOT NULL DEFAULT 0,
    checkpoint TEXT NOT NULL DEFAULT '',
    checkpoint_at REAL,
    folder TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS slots (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL REFERENCES goals(id),
    kind TEXT NOT NULL CHECK (kind IN ('checkpoint', 'explicit')),
    due_at REAL NOT NULL,
    grace_seconds INTEGER NOT NULL,
    urgent INTEGER NOT NULL DEFAULT 0 CHECK (urgent IN (0, 1)),
    checkpoint TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('pending', 'done', 'completed', 'cancelled', 'expired', 'suppressed')),
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS slots_due ON slots(status, due_at, id);

CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY,
    occurrence_key TEXT NOT NULL UNIQUE,
    question_key TEXT,
    goal_id TEXT,
    source_id TEXT,
    kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN
        ('pending', 'ready', 'read', 'completed', 'cancelled', 'superseded', 'suppressed', 'expired')),
    due_at REAL NOT NULL,
    expires_at REAL,
    title TEXT NOT NULL,
    what_changed TEXT NOT NULL,
    why_it_matters TEXT NOT NULL,
    prepared TEXT,
    prep_status TEXT NOT NULL DEFAULT 'skipped',
    citations TEXT NOT NULL DEFAULT '[]',
    urgency TEXT NOT NULL DEFAULT 'normal',
    usefulness TEXT NOT NULL DEFAULT 'normal',
    uncertainty TEXT NOT NULL DEFAULT 'low',
    entity_id TEXT,
    meta TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS cards_status ON cards(status, due_at, id);
CREATE INDEX IF NOT EXISTS cards_question ON cards(question_key, status);
CREATE INDEX IF NOT EXISTS cards_goal ON cards(goal_id, status);
CREATE INDEX IF NOT EXISTS cards_entity ON cards(source_id, entity_id, status);

CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('calendar', 'checkpoint', 'battery', 'reminders', 'schedule', 'study')),
    path TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    revoked_at REAL,
    cursor TEXT,
    last_success REAL,
    last_error TEXT,
    outage INTEGER NOT NULL DEFAULT 0 CHECK (outage IN (0, 1)),
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_events (
    source_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    occurrence_key TEXT NOT NULL,
    start TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (source_id, entity_id)
);

CREATE TABLE IF NOT EXISTS receipts (
    source_id TEXT NOT NULL,
    event_key TEXT NOT NULL,
    received_at REAL NOT NULL,
    PRIMARY KEY (source_id, event_key)
);

CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL,
    occurrence_key TEXT,
    source_id TEXT,
    goal_id TEXT
);
"""


def _private_dir(root: Path) -> Path:
    root = Path(root).expanduser().absolute()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Proactive state directory must be private and owned by this user")
    return root


class Store:
    """Open short-lived SQLite connections into one private database."""

    def __init__(self, root: Path, *, clock=time.time):
        self.root = _private_dir(Path(root))
        self.path = self.root / "proactive.db"
        self._clock = clock
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise PermissionError("Proactive state file must be a private owner-owned file")
        finally:
            os.close(fd)
        self.path.chmod(0o600)
        with self.connect() as db:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            if not any(row["name"] == "urgent" for row in db.execute("PRAGMA table_info(slots)")):
                db.execute("ALTER TABLE slots ADD COLUMN urgent INTEGER NOT NULL DEFAULT 0 CHECK (urgent IN (0, 1))")
            db.commit()

    def _secure(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            sidecar = Path(f"{self.path}{suffix}")
            if sidecar.exists():
                try:
                    os.chmod(sidecar, 0o600)
                except OSError:
                    pass

    def _connect(self) -> sqlite3.Connection:
        # ATTACH needs URI handling on the owning connection for the read-only follow-up store.
        db = sqlite3.connect(self.path.as_uri(), uri=True, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout = 30000")
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
        db.execute("PRAGMA foreign_keys = ON")
        self._secure()
        return db

    @contextmanager
    def connect(self, *, write: bool = False):
        db = self._connect()
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.execute("COMMIT")
        except BaseException:
            if write and db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            self._secure()
            db.close()

    def ledger(
        self,
        db: sqlite3.Connection,
        kind: str,
        detail: str,
        *,
        occurrence_key: str | None = None,
        source_id: str | None = None,
        goal_id: str | None = None,
    ) -> None:
        db.execute(
            "INSERT INTO ledger (at, kind, detail, occurrence_key, source_id, goal_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (self._clock(), kind[:64], detail[:1024], occurrence_key, source_id, goal_id),
        )

    def ledger_entries(self, limit: int = 100) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT * FROM ledger ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in reversed(rows)]
