"""Observe -> revalidate -> relate to goal -> decide -> persist -> present."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

from ..config import load_config
from ..paths import get_config_dir
from .attention import QuietHours
from .calendar import normalize_events, parse_instant, utc_iso
from .policy import Decision, classify_calendar, classify_checkpoint, classify_explicit
from .prep import PrepResult, prepare
from .routine import (
    ACTIVITIES,
    DEFAULTS,
    PROTECTED,
    Routine,
    priority,
    routine_settings,
)
from .sources import (
    SourceRevoked,
    battery_records,
    calendar_records,
    checkpoint_records,
    read_feed,
    reminders_records,
    schedule_records,
    study_records,
)
from .store import Store

_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def default_root(memory_root=None) -> Path:
    data = os.environ.get("JARVIS_PROACTIVE_ROOT")
    if data:
        return Path(data).expanduser()
    if memory_root:
        return Path(memory_root).expanduser() / "proactive"
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    shared_config = config_home / "jarvis-voice" / "config.toml"
    cfg = load_config(shared_config if shared_config.is_file() else None)
    return Path(cfg.memory.path or get_config_dir()).expanduser() / "proactive"


def _stamp(value: datetime) -> float:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("time must include a UTC offset")
    return value.timestamp()


def _iso(value: float | None) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value, UTC).isoformat(timespec="seconds")


def _text(value, name: str, maximum: int, *, required: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    value = " ".join("".join(ch for ch in value if ch == "\n" or ch == "\t" or ord(ch) >= 32).split())
    if len(value) > maximum or (required and not value):
        raise ValueError(f"{name} must be {'1' if required else '0'}–{maximum} characters")
    return value


def _identifier(value, name="ID") -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{name} must use 1–64 letters, digits, dot, dash or underscore")
    return value


def _digest(parts) -> str:
    encoded = json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ProactiveRuntime:
    """One local proactive engine; each operation uses short SQLite transactions."""

    def __init__(self, root=None, *, clock=time.time, runtime_dir=None):
        self.clock = clock
        self.store = Store(Path(root) if root is not None else default_root(), clock=clock)
        self.root = self.store.root
        if runtime_dir is not None:
            self.runtime_dir = Path(runtime_dir)
        else:
            base = os.environ.get("XDG_RUNTIME_DIR")
            self.runtime_dir = Path(base) / "jarvis" if base else None

    def _instant(self, value=None) -> datetime:
        if value is None:
            return datetime.fromtimestamp(self.clock(), UTC)
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("time must include a UTC offset")
            return value
        if type(value) in (int, float):
            return datetime.fromtimestamp(float(value), UTC)
        if isinstance(value, str):
            return parse_instant(value)
        raise ValueError("time must be an aware datetime")

    @staticmethod
    def _goal(row) -> dict:
        return {
            "id": row["id"], "title": row["title"], "status": row["status"],
            "generation": row["generation"], "checkpoint": row["checkpoint"],
            "checkpoint_at": _iso(row["checkpoint_at"]), "folder": row["folder"],
            "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"]),
        }

    @staticmethod
    def _slot(row) -> dict:
        return {
            "id": row["id"], "goal_id": row["goal_id"], "kind": row["kind"],
            "due_at": _iso(row["due_at"]), "grace_seconds": row["grace_seconds"],
            "checkpoint": row["checkpoint"], "prompt": row["prompt"], "status": row["status"],
            "urgent": bool(row["urgent"]),
            "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"]),
        }

    @staticmethod
    def _card(row) -> dict:
        return {
            "id": row["id"], "occurrence_key": row["occurrence_key"],
            "question_key": row["question_key"], "goal_id": row["goal_id"],
            "source_id": row["source_id"], "kind": row["kind"], "status": row["status"],
            "due_at": _iso(row["due_at"]), "expires_at": _iso(row["expires_at"]),
            "title": row["title"], "what_changed": row["what_changed"],
            "why_it_matters": row["why_it_matters"], "prepared": row["prepared"],
            "prep_status": row["prep_status"], "citations": json.loads(row["citations"]),
            "urgency": row["urgency"], "usefulness": row["usefulness"],
            "uncertainty": row["uncertainty"], "entity_id": row["entity_id"],
            "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"]),
        }

    @staticmethod
    def _source(row) -> dict:
        return {
            "source_id": row["source_id"], "kind": row["kind"], "path": row["path"],
            "scope": json.loads(row["scope"]), "enabled": bool(row["enabled"]),
            "revoked_at": _iso(row["revoked_at"]), "cursor": row["cursor"],
            "last_success": _iso(row["last_success"]), "last_error": row["last_error"],
            "outage": bool(row["outage"]), "updated_at": _iso(row["updated_at"]),
        }

    def _goal_row(self, db, goal_id):
        row = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
        if row is None:
            raise ValueError("unknown goal ID")
        return row

    # ---- global controls ---------------------------------------------------
    def control_state(self) -> dict:
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM control WHERE id=1").fetchone()
        return {
            "paused": bool(row["paused"]), "stop_all": bool(row["stop_all"]),
            "revision": row["revision"],
            "can_run": not bool(row["paused"]) and not bool(row["stop_all"]),
            "updated_at": _iso(row["updated_at"]),
        }

    def _set_control(self, *, paused=None, stop_all=None) -> dict:
        with self.store.connect(write=True) as db:
            row = db.execute("SELECT * FROM control WHERE id=1").fetchone()
            next_paused = bool(row["paused"]) if paused is None else bool(paused)
            next_stop = bool(row["stop_all"]) if stop_all is None else bool(stop_all)
            if next_paused != bool(row["paused"]) or next_stop != bool(row["stop_all"]):
                revision = row["revision"] + 1
                db.execute(
                    "UPDATE control SET paused=?, stop_all=?, revision=?, updated_at=? WHERE id=1",
                    (int(next_paused), int(next_stop), revision, self.clock()),
                )
                self.store.ledger(db, "control_changed", f"paused={int(next_paused)} stop_all={int(next_stop)}")
        return self.control_state()

    def pause(self):
        state = self._set_control(paused=True)
        self.publish()
        return state

    def resume(self):
        state = self._set_control(paused=False, stop_all=False)
        self.publish()
        return state

    def stop_all(self):
        state = self._set_control(paused=False, stop_all=True)
        self.publish()
        return state

    def routine(self, **changes) -> dict:
        """Read or atomically edit the owner's schedule; the worker reloads it each tick."""
        with self.store.connect(write=bool(changes)) as db:
            row = db.execute("SELECT * FROM routine WHERE id=1").fetchone()
            saved = json.loads(row["settings"])
            current = routine_settings(saved)
            settings = {**current, **changes}
            schedule = Routine.parse(settings)
            if settings != current or ("owner_timezone" in changes and "owner_timezone" not in saved):
                db.execute("UPDATE routine SET settings=? WHERE id=1", (json.dumps({**saved, **changes}),))
                self._withdraw_focus(db, self.clock())
                if any(settings[k] != current[k] for k in DEFAULTS if k != "discipline_mode"):
                    db.execute("UPDATE cards SET status='superseded', updated_at=? "
                               "WHERE kind='daily_briefing' AND status='ready'", (self.clock(),))
                    zone = schedule.personal.zone
                    day = datetime.fromtimestamp(self.clock(), zone).date()
                    previous = Routine.parse(current)
                    db.execute("UPDATE cards SET due_at=?, expires_at=? WHERE kind='daily_briefing' "
                               "AND status='pending' AND occurrence_key=? AND due_at=?",
                               (datetime.combine(day, schedule.start, zone).timestamp(),
                                datetime.combine(day, schedule.review, zone).timestamp(),
                                f"routine:daily_briefing:{day}",
                                datetime.combine(day, previous.start, previous.personal.zone).timestamp()))
                self.store.ledger(db, "routine_changed", json.dumps(settings, sort_keys=True))
        if changes:
            self.publish()
        return settings

    def activity(self, state=None, *, application: str = "") -> dict:
        """Owner report only. No feed, URL, title or process name can assert off-task use."""
        with self.store.connect(write=state is not None) as db:
            if state is not None:
                if state not in ACTIVITIES:
                    raise ValueError("unknown activity")
                if application != "" or state == "off-task":
                    _identifier(application, "application ID")
                instant = self.clock()
                db.execute("UPDATE routine SET activity=?, application=?, observed_at=? WHERE id=1",
                           (state, application, instant))
                if state != "off-task":
                    self._withdraw_focus(db, instant)
                self.store.ledger(db, "owner_activity", state)
            row = db.execute("SELECT activity, application, observed_at FROM routine WHERE id=1").fetchone()
        if state is not None:
            self.publish()
        return {"activity": row["activity"], "application": row["application"],
                "observed_at": _iso(row["observed_at"]) if row["observed_at"] else None}

    @staticmethod
    def _withdraw_focus(db, instant):
        db.execute("UPDATE cards SET status='suppressed', updated_at=? "
                   "WHERE kind='focus_review' AND status IN ('pending','ready')", (instant,))

    @staticmethod
    def _withdraw_slot_cards(db, slot_id, instant):
        # A pending briefing reselects its priority at release, not when a slot changes.
        db.execute("UPDATE cards SET status='suppressed', updated_at=? WHERE entity_id=? "
                   "AND ((kind='focus_review' AND status IN ('pending','ready')) "
                   "OR (kind='daily_briefing' AND status='ready'))", (instant, slot_id))

    # ---- goals, slots, checkpoint, completion ------------------------------
    def add_goal(self, goal_id: str, title: str, *, folder: str | None = None, checkpoint: str = "", now=None) -> dict:
        goal_id = _identifier(goal_id, "goal ID")
        title = _text(title, "goal title", 240, required=True)
        checkpoint = _text(checkpoint, "checkpoint", 1200)
        if folder is not None:
            folder = _text(folder, "folder", 4096)
            if not Path(folder).expanduser().is_absolute():
                raise ValueError("folder must be an absolute path")
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            if db.execute("SELECT 1 FROM goals WHERE id=?", (goal_id,)).fetchone():
                raise ValueError("goal ID already exists")
            db.execute(
                "INSERT INTO goals (id, title, status, generation, checkpoint, checkpoint_at, "
                "folder, created_at, updated_at) VALUES (?, ?, 'open', ?, ?, ?, ?, ?, ?)",
                (goal_id, title, 1 if checkpoint else 0, checkpoint, instant if checkpoint else None, folder, instant, instant),
            )
            self.store.ledger(db, "goal_added", title, goal_id=goal_id)
            return self._goal(self._goal_row(db, goal_id))

    def get_goal(self, goal_id: str) -> dict:
        with self.store.connect() as db:
            return self._goal(self._goal_row(db, goal_id))

    def add_slot(
        self,
        goal_id: str,
        due,
        *,
        checkpoint: str = "",
        prompt: str = "",
        grace_minutes: int = 120,
        urgent: bool = False,
        now=None,
    ) -> dict:
        if type(grace_minutes) is not int or not 1 <= grace_minutes <= 1440:
            raise ValueError("grace period must be 1–1440 minutes")
        if type(urgent) is not bool:
            raise ValueError("urgent must be a boolean")
        due_at = _stamp(self._instant(due))
        checkpoint = _text(checkpoint, "checkpoint", 1200)
        prompt = _text(prompt, "prompt", 1200)
        kind = "explicit" if prompt else "checkpoint"
        instant = _stamp(self._instant(now))
        slot_id = uuid.uuid4().hex
        with self.store.connect(write=True) as db:
            goal_row = self._goal_row(db, goal_id)
            if goal_row["status"] != "open":
                raise ValueError("goal is not open")
            db.execute(
                "INSERT INTO slots (id, goal_id, kind, due_at, grace_seconds, urgent, checkpoint, "
                "prompt, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                (slot_id, goal_id, kind, due_at, grace_minutes * 60, urgent, checkpoint, prompt, instant, instant),
            )
            self.store.ledger(db, "slot_added", f"{kind} due {_iso(due_at)}", goal_id=goal_id)
            return self._slot(db.execute("SELECT * FROM slots WHERE id=?", (slot_id,)).fetchone())

    def _slot_row(self, db, identifier):
        row = db.execute("SELECT * FROM slots WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("unknown slot ID")
        return row

    def set_checkpoint(self, goal_id: str, text: str, now=None) -> dict:
        text = _text(text, "checkpoint", 1200, required=True)
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            row = self._goal_row(db, goal_id)
            if row["status"] != "open":
                raise ValueError("goal is not open")
            if row["checkpoint"] == text:
                return self._goal(row)
            generation = row["generation"] + 1
            db.execute(
                "UPDATE goals SET checkpoint=?, checkpoint_at=?, generation=?, updated_at=? WHERE id=?",
                (text, instant, generation, instant, goal_id),
            )
            db.execute(
                "UPDATE cards SET status='superseded', updated_at=? WHERE goal_id=? "
                "AND status IN ('pending','ready','read') AND question_key IS NOT NULL",
                (instant, goal_id),
            )
            db.execute(
                "UPDATE cards SET status='superseded', updated_at=? WHERE goal_id=? "
                "AND status IN ('pending','ready') AND kind='next_step'",
                (instant, goal_id),
            )
            self.store.ledger(db, "checkpoint_recorded", text[:200], goal_id=goal_id)
            return self._goal(self._goal_row(db, goal_id))

    def checkpoint(self, identifier: str, text: str, now=None) -> dict:
        instant = _stamp(self._instant(now))
        with self.store.connect() as db:
            is_goal = db.execute("SELECT 1 FROM goals WHERE id=?", (identifier,)).fetchone()
            is_slot = db.execute("SELECT * FROM slots WHERE id=?", (identifier,)).fetchone()
        if is_goal:
            return self.set_checkpoint(identifier, text, now)
        if is_slot:
            checkpoint = _text(text, "checkpoint", 1200, required=True)
            with self.store.connect(write=True) as db:
                slot = self._slot_row(db, identifier)
                if slot["status"] != "pending":
                    raise ValueError("only pending follow-ups can be edited")
                db.execute(
                    "UPDATE slots SET checkpoint=?, updated_at=? WHERE id=?",
                    (checkpoint, instant, identifier),
                )
                self.store.ledger(db, "slot_checkpoint", checkpoint[:200], goal_id=slot["goal_id"])
                return self._slot(self._slot_row(db, identifier))
        raise ValueError("unknown goal or slot ID")

    def complete(self, identifier: str, now=None) -> dict:
        return self._close_identifier(identifier, "completed", now)

    def cancel(self, identifier: str, now=None) -> dict:
        return self._close_identifier(identifier, "cancelled", now)

    def _close_identifier(self, identifier: str, state: str, now=None) -> dict:
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            goal = db.execute("SELECT * FROM goals WHERE id=?", (identifier,)).fetchone()
            if goal is not None:
                slot_status = "suppressed" if state == "completed" else "cancelled"
                card_status = "suppressed" if state == "completed" else "cancelled"
                db.execute("UPDATE goals SET status=?, updated_at=? WHERE id=?", (state, instant, identifier))
                db.execute(
                    "UPDATE slots SET status=?, updated_at=? WHERE goal_id=? AND status='pending'",
                    (slot_status, instant, identifier),
                )
                db.execute(
                    "UPDATE cards SET status=?, updated_at=? WHERE goal_id=? AND status IN ('pending','ready')",
                    (card_status, instant, identifier),
                )
                self.store.ledger(db, "goal_" + state, goal["title"], goal_id=identifier)
                return {"kind": "goal", "item": self._goal(self._goal_row(db, identifier))}
            slot = db.execute("SELECT * FROM slots WHERE id=?", (identifier,)).fetchone()
            if slot is not None:
                if slot["status"] != "pending":
                    raise ValueError("only pending follow-ups can be closed")
                db.execute("UPDATE slots SET status=?, updated_at=? WHERE id=?", (state, instant, identifier))
                self._withdraw_slot_cards(db, identifier, instant)
                self.store.ledger(db, "slot_" + state, identifier, goal_id=slot["goal_id"])
                return {"kind": "slot", "item": self._slot(self._slot_row(db, identifier))}
            card = self._card_row(db, identifier)
            if card["status"] not in ("pending", "ready", "read"):
                raise ValueError("card is already closed")
            meta = json.loads(card["meta"] or "{}")
            if state == "cancelled":
                meta["cancelled_by"] = "user"
            db.execute(
                "UPDATE cards SET status=?, meta=?, updated_at=? WHERE id=?",
                (state, json.dumps(meta, sort_keys=True), instant, card["id"]),
            )
            self.store.ledger(db, "card_" + state, card["title"], occurrence_key=card["occurrence_key"])
            return {"kind": "card", "item": self._card(self._card_row(db, card["id"]))}

    # ---- cards -------------------------------------------------------------
    def _card_rows(self, db, clause: str, args: tuple = ()):
        rows = db.execute(f"SELECT * FROM cards {clause}", args).fetchall()
        return [self._card(row) for row in rows]

    def _card_row(self, db, identifier):
        row = db.execute(
            "SELECT * FROM cards WHERE id=? OR occurrence_key=?",
            (identifier, identifier),
        ).fetchone()
        if row is None:
            raise ValueError("unknown card ID")
        return row

    def inbox(self) -> list[dict]:
        with self.store.connect() as db:
            return self._card_rows(db, "WHERE status='ready' ORDER BY due_at, id")

    def history(self) -> list[dict]:
        with self.store.connect() as db:
            return self._card_rows(db, "ORDER BY due_at, id")

    def show(self, identifier: str) -> dict:
        with self.store.connect() as db:
            row = db.execute(
                "SELECT * FROM cards WHERE id=? OR occurrence_key=?",
                (identifier, identifier),
            ).fetchone()
            if row is not None:
                return {"kind": "card", "item": self._card(row)}
            row = db.execute("SELECT * FROM slots WHERE id=?", (identifier,)).fetchone()
            if row is not None:
                return {"kind": "slot", "item": self._slot(row)}
            row = db.execute("SELECT * FROM goals WHERE id=?", (identifier,)).fetchone()
            if row is not None:
                return {"kind": "goal", "item": self._goal(row)}
        raise ValueError("unknown ID")

    def ack(self, identifier: str, now=None) -> dict:
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            row = self._card_row(db, identifier)
            if row["status"] != "ready":
                raise ValueError("card is not in the inbox")
            db.execute("UPDATE cards SET status='read', updated_at=? WHERE id=?", (instant, row["id"]))
            return self._card(self._card_row(db, row["id"]))

    def snooze(self, identifier: str, due, now=None) -> dict:
        due_at = _stamp(self._instant(due))
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            row = self._card_row(db, identifier)
            if row["status"] not in ("pending", "ready", "read"):
                raise ValueError("card cannot be snoozed")
            if row["expires_at"] is not None and due_at >= row["expires_at"]:
                raise ValueError("snooze must be before the card expires")
            db.execute("UPDATE cards SET status='pending', due_at=?, updated_at=? WHERE id=?", (due_at, instant, row["id"]))
            self.store.ledger(db, "card_snoozed", _iso(due_at) or "", occurrence_key=row["occurrence_key"])
            return self._card(self._card_row(db, row["id"]))

    def reschedule(self, identifier: str, due, now=None) -> dict:
        due_at = _stamp(self._instant(due))
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            slot = db.execute("SELECT * FROM slots WHERE id=?", (identifier,)).fetchone()
            if slot is not None:
                if slot["status"] != "pending":
                    raise ValueError("only pending follow-ups can be rescheduled")
                db.execute("UPDATE slots SET due_at=?, updated_at=? WHERE id=?", (due_at, instant, identifier))
                if slot["due_at"] != due_at:
                    self._withdraw_slot_cards(db, identifier, instant)
                self.store.ledger(db, "slot_rescheduled", _iso(due_at) or "", goal_id=slot["goal_id"])
                return {"kind": "slot", "item": self._slot(self._slot_row(db, identifier))}
            row = db.execute(
                "SELECT * FROM cards WHERE id=? OR occurrence_key=?",
                (identifier, identifier),
            ).fetchone()
            if row is None:
                raise ValueError("unknown ID")
        return {"kind": "card", "item": self.snooze(identifier, due, now)}

    # ---- sources -----------------------------------------------------------
    def source_add(self, source_id: str, kind: str, path: str, *, scope: dict | None = None, enabled: bool = False, now=None) -> dict:
        source_id = _identifier(source_id, "source ID")
        if kind not in ("calendar", "checkpoint", "battery", "reminders", "schedule", "study"):
            raise ValueError("source kind must be calendar, checkpoint, battery, reminders, schedule, or study")
        path = _text(path, "path", 4096, required=True)
        path = str(Path(path).expanduser().absolute())
        scope = {} if scope is None else scope
        if not isinstance(scope, dict):
            raise TypeError("scope must be a JSON object")
        allowed_scope = {"calendar_id"} if kind == "calendar" else {"goal_id"}
        if kind in ("battery", "reminders", "schedule", "study"):
            allowed_scope = set()
        if set(scope) - allowed_scope:
            raise ValueError(f"scope may only contain {sorted(allowed_scope)}")
        for key, value in scope.items():
            if not isinstance(value, str) or not 1 <= len(value) <= 128:
                raise ValueError(f"scope.{key} must be a nonempty string of at most 128 characters")
        encoded_scope = json.dumps(scope, ensure_ascii=False, sort_keys=True, allow_nan=False)
        if len(encoded_scope.encode("utf-8")) > 4096:
            raise ValueError("scope exceeds size limit")
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            if db.execute("SELECT 1 FROM sources WHERE source_id=?", (source_id,)).fetchone():
                raise ValueError("source ID already exists")
            db.execute(
                "INSERT INTO sources (source_id, kind, path, scope, enabled, revoked_at, "
                "cursor, last_success, last_error, outage, updated_at) "
                "VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, 0, ?)",
                (source_id, kind, path, encoded_scope, int(bool(enabled)), instant),
            )
            self.store.ledger(db, "source_added", f"{kind}:{source_id}")
            return self._source(db.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone())

    def source_list(self) -> list[dict]:
        with self.store.connect() as db:
            rows = db.execute("SELECT * FROM sources ORDER BY source_id").fetchall()
        return [self._source(row) for row in rows]

    def source_enable(self, source_id: str, now=None) -> dict:
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            row = db.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone()
            if row is None:
                raise ValueError("unknown source ID")
            db.execute(
                "UPDATE sources SET enabled=1, revoked_at=NULL, outage=0, last_error=NULL, updated_at=? WHERE source_id=?",
                (instant, source_id),
            )
            self.store.ledger(db, "source_enabled", source_id, source_id=source_id)
            return self._source(db.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone())

    def source_disable(self, source_id: str, now=None) -> dict:
        instant = _stamp(self._instant(now))
        with self.store.connect(write=True) as db:
            row = db.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone()
            if row is None:
                raise ValueError("unknown source ID")
            db.execute(
                "UPDATE sources SET enabled=0, revoked_at=?, updated_at=? WHERE source_id=?",
                (instant, instant, source_id),
            )
            self.store.ledger(db, "source_revoked", source_id, source_id=source_id)
            return self._source(db.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone())

    def _source_row(self, db, source_id):
        row = db.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone()
        if row is None:
            raise ValueError("unknown source ID")
        if not row["enabled"]:
            raise SourceRevoked("source is disabled or revoked")
        return row

    @staticmethod
    def _can_run(db) -> bool:
        control = db.execute("SELECT paused, stop_all FROM control WHERE id=1").fetchone()
        return not control["paused"] and not control["stop_all"]

    def _mark_outage(self, source_id, instant, message) -> bool:
        with self.store.connect(write=True) as db:
            self._source_row(db, source_id)
            if not self._can_run(db):
                return False
            db.execute(
                "UPDATE sources SET outage=1, last_error=?, updated_at=? WHERE source_id=?",
                (message, instant, source_id),
            )
            self.store.ledger(db, "source_outage", message, source_id=source_id)
        return True

    def source_ingest(self, source_id: str, now=None) -> dict:
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone()
            if row is None:
                raise ValueError("unknown source ID")
            if not row["enabled"]:
                raise SourceRevoked("source is disabled or revoked")
            if not self._can_run(db):
                return {"status": "paused", "source_id": source_id}
            source = self._source(row)
        instant_dt = self._instant(now)
        instant = _stamp(instant_dt)
        try:
            payload = read_feed(Path(source["path"]))
        except (OSError, ValueError) as error:
            message = str(error)[:300]
            if self._mark_outage(source_id, instant, message):
                return {"status": "outage", "source_id": source_id, "error": message}
            return {"status": "paused", "source_id": source_id}
        try:
            if source["kind"] == "calendar":
                records = normalize_events(calendar_records(payload, source["scope"]))
                return self._ingest_calendar(source, records, payload, instant_dt, instant)
            if source["kind"] == "battery":
                records = battery_records(payload, source["scope"])
                return self._ingest_battery(source, records, payload, instant_dt, instant)
            if source["kind"] == "reminders":
                records = reminders_records(payload, source["scope"])
                return self._ingest_reminders(source, records, payload, instant_dt, instant)
            if source["kind"] == "schedule":
                records = schedule_records(payload, source["scope"])
                return self._ingest_schedule(source, records, payload, instant_dt, instant)
            if source["kind"] == "study":
                records = study_records(payload, source["scope"])
                return self._ingest_study(source, records, payload, instant_dt, instant)
            records = checkpoint_records(payload, source["scope"])
            return self._ingest_checkpoints(source, records, payload, instant)
        except ValueError as error:
            message = str(error)[:300]
            if self._mark_outage(source_id, instant, message):
                return {"status": "outage", "source_id": source_id, "error": message}
            return {"status": "paused", "source_id": source_id}

    def _ingest_calendar(self, source, records, payload, now_dt, instant) -> dict:
        source_id = source["source_id"]
        created = updated = invalidated = 0
        with self.store.connect(write=True) as db:
            current = self._source_row(db, source_id)
            if not self._can_run(db):
                return {"status": "paused", "source_id": source_id}
            cache = {
                row["entity_id"]: row
                for row in db.execute("SELECT * FROM calendar_events WHERE source_id=?", (source_id,))
            }
            seen = set()
            for record in records:
                entity_id = record["id"]
                seen.add(entity_id)
                cached = cache.get(entity_id)
                if record["status"] == "cancelled":
                    if cached is not None:
                        invalidated += self._cancel_entity_cards(
                            db, source_id, entity_id, None, "cancelled", instant, "calendar event cancelled"
                        )
                        db.execute(
                            "UPDATE calendar_events SET status='cancelled', summary=?, updated_at=? "
                            "WHERE source_id=? AND entity_id=?",
                            (record["summary"], instant, source_id, entity_id),
                        )
                    continue
                raw_start = record["start"]
                try:
                    if len(raw_start) == 10:
                        start = datetime.combine(date.fromisoformat(raw_start), datetime.min.time(), tzinfo=UTC)
                    else:
                        start = parse_instant(raw_start)
                except (ValueError, TypeError):
                    continue
                start_iso = utc_iso(start)
                occurrence = "cal:" + _digest([source_id, entity_id, start_iso])[:40]
                if cached is not None and cached["occurrence_key"] != occurrence:
                    invalidated += self._cancel_entity_cards(
                        db, source_id, entity_id, None, "superseded", instant, "calendar event rescheduled"
                    )
                db.execute(
                    "INSERT INTO calendar_events (source_id, entity_id, occurrence_key, start, "
                    "status, summary, updated_at) VALUES (?, ?, ?, ?, 'confirmed', ?, ?) "
                    "ON CONFLICT(source_id, entity_id) DO UPDATE SET occurrence_key=excluded.occurrence_key, "
                    "start=excluded.start, status='confirmed', summary=excluded.summary, updated_at=excluded.updated_at",
                    (source_id, entity_id, occurrence, start_iso, record["summary"], instant),
                )
                seconds = (start - now_dt).total_seconds()
                if not (0 < seconds <= 600):
                    continue
                goal = self._related_goal(db, record)
                minutes = max(1, int((seconds + 59) // 60))
                decision = classify_calendar(goal, minutes_until=minutes)
                if decision.action == "silent":
                    continue
                card_row = db.execute("SELECT * FROM cards WHERE occurrence_key=?", (occurrence,)).fetchone()
                title = record["summary"] or "(no title)"
                local_time = start.astimezone(now_dt.tzinfo or UTC).strftime("%H:%M")
                what = f"Upcoming in {minutes} min: {title} at {local_time}."
                why = f"Relates to open goal “{goal['title']}”."
                citations = json.dumps([{"source_id": source_id, "path": current["path"], "event_id": entity_id, "start": start_iso}])
                if card_row is None:
                    db.execute(
                        "INSERT INTO cards (id, occurrence_key, question_key, goal_id, source_id, "
                        "kind, status, due_at, expires_at, title, what_changed, why_it_matters, "
                        "prepared, prep_status, citations, urgency, usefulness, uncertainty, "
                        "entity_id, meta, created_at, updated_at) "
                        "VALUES (?, ?, NULL, ?, ?, 'calendar', 'pending', ?, ?, ?, ?, ?, NULL, "
                        "'not_applicable', ?, ?, ?, ?, ?, '{}', ?, ?)",
                        (
                            uuid.uuid4().hex, occurrence, goal["id"], source_id, instant, _stamp(start),
                            title, what, why, citations, decision.urgency, decision.usefulness,
                            decision.uncertainty, entity_id, instant, instant,
                        ),
                    )
                    created += 1
                    self.store.ledger(db, "calendar_reminder", title, occurrence_key=occurrence, source_id=source_id, goal_id=goal["id"])
                elif card_row["status"] in ("pending", "ready"):
                    db.execute(
                        "UPDATE cards SET expires_at=?, title=?, what_changed=?, why_it_matters=?, citations=?, updated_at=? WHERE id=?",
                        (_stamp(start), title, what, why, citations, instant, card_row["id"]),
                    )
                    updated += 1
                elif card_row["status"] in ("cancelled", "superseded", "expired"):
                    meta = json.loads(card_row["meta"] or "{}")
                    if card_row["status"] == "cancelled" and meta.get("cancelled_by") == "user":
                        continue
                    db.execute(
                        "UPDATE cards SET status='pending', due_at=?, expires_at=?, title=?, what_changed=?, why_it_matters=?, citations=?, updated_at=? WHERE id=?",
                        (instant, _stamp(start), title, what, why, citations, instant, card_row["id"]),
                    )
                    updated += 1

            for entity_id, cached in list(cache.items()):
                if entity_id in seen or cached is None:
                    continue
                invalidated += self._cancel_entity_cards(
                    db, source_id, entity_id, None, "superseded", instant, "calendar event deleted"
                )
                db.execute("DELETE FROM calendar_events WHERE source_id=? AND entity_id=?", (source_id, entity_id))

            cursor = _digest(payload)
            db.execute(
                "UPDATE sources SET outage=0, last_error=NULL, last_success=?, cursor=?, updated_at=? WHERE source_id=?",
                (instant, cursor, instant, source_id),
            )
            self.store.ledger(db, "source_observed", f"created={created} updated={updated} invalidated={invalidated}", source_id=source_id)
        return {"status": "ok", "source_id": source_id, "created": created, "updated": updated, "invalidated": invalidated}

    def _ingest_checkpoints(self, source, records, payload, instant) -> dict:
        source_id = source["source_id"]
        updated = 0
        with self.store.connect(write=True) as db:
            self._source_row(db, source_id)
            if not self._can_run(db):
                return {"status": "paused", "source_id": source_id}
            for record in records:
                if record.get("status", "active") == "cancelled":
                    continue
                identity = record.get("id")
                goal_id = record.get("goal_id")
                text = record.get("checkpoint", record.get("text"))
                if not isinstance(identity, str) or not identity.strip() or len(identity) > 128:
                    continue
                if not isinstance(goal_id, str) or not goal_id:
                    continue
                if not isinstance(text, str):
                    continue
                try:
                    text = _text(text, "checkpoint", 1200, required=True)
                except ValueError:
                    continue
                event_key = _digest([identity.strip(), goal_id, text])
                if db.execute("SELECT 1 FROM receipts WHERE source_id=? AND event_key=?", (source_id, event_key)).fetchone():
                    continue
                goal = db.execute("SELECT * FROM goals WHERE id=?", (goal_id,)).fetchone()
                if goal is not None and goal["status"] == "open" and goal["checkpoint"] != text:
                    generation = goal["generation"] + 1
                    db.execute(
                        "UPDATE goals SET checkpoint=?, checkpoint_at=?, generation=?, updated_at=? WHERE id=?",
                        (text, instant, generation, instant, goal_id),
                    )
                    db.execute(
                        "UPDATE cards SET status='superseded', updated_at=? WHERE goal_id=? "
                        "AND status IN ('pending','ready','read') AND question_key IS NOT NULL",
                        (instant, goal_id),
                    )
                    db.execute(
                        "UPDATE cards SET status='superseded', updated_at=? WHERE goal_id=? "
                        "AND status IN ('pending','ready') AND kind='next_step'",
                        (instant, goal_id),
                    )
                    self.store.ledger(db, "checkpoint_recorded", f"source={source_id} " + text[:160], source_id=source_id, goal_id=goal_id)
                    updated += 1
                db.execute("INSERT INTO receipts (source_id, event_key, received_at) VALUES (?, ?, ?)", (source_id, event_key, instant))
            cursor = _digest(payload)
            db.execute(
                "UPDATE sources SET outage=0, last_error=NULL, last_success=?, cursor=?, updated_at=? WHERE source_id=?",
                (instant, cursor, instant, source_id),
            )
            self.store.ledger(db, "source_observed", f"checkpoints_updated={updated}", source_id=source_id)
        return {"status": "ok", "source_id": source_id, "updated": updated}

    def _ingest_battery(self, source, records, payload, now_dt, instant) -> dict:
        from proactive_daemon.config import load_config as load_alerts
        alerts = load_alerts()
        source_id = source["source_id"]
        created = updated = 0
        with self.store.connect(write=True) as db:
            current = self._source_row(db, source_id)
            if not self._can_run(db):
                return {"status": "paused", "source_id": source_id}
            for record in records:
                percent = record.get("percent")
                status = record.get("status", "Unknown")
                charging = record.get("charging", False)
                if percent is None:
                    continue
                entity_id = f"battery-{percent}-{status}"
                occurrence = f"battery:{_digest([source_id, str(percent), status])[:32]}"
                card_row = db.execute("SELECT * FROM cards WHERE occurrence_key=?", (occurrence,)).fetchone()
                is_low = percent <= alerts.battery_low_threshold and not charging
                is_critical = percent <= alerts.battery_critical_threshold and not charging
                is_full = charging and percent >= 100
                if not (is_low or is_critical or is_full):
                    continue
                if is_critical:
                    title = f"Battery critically low: {percent}%"
                    what = f"Battery at {percent}% and not charging. Connect charger immediately."
                    urgency = "high"
                    alert_kind = "battery_critical"
                elif is_low:
                    title = f"Battery low: {percent}%"
                    what = f"Battery at {percent}% and discharging. Consider connecting charger."
                    urgency = "normal"
                    alert_kind = "battery_low"
                else:  # is_full
                    title = "Battery fully charged"
                    what = "Battery reached 100%. You may unplug the charger."
                    urgency = "low"
                    alert_kind = "battery_full"
                why = "System battery monitor triggered proactive alert."
                citations = json.dumps([{"source_id": source_id, "path": current["path"], "percent": percent, "status": status, "charging": charging}])
                decision = Decision("notify", urgency, "high", "low", why)
                prep = PrepResult("not_applicable")
                if card_row is None:
                    self._insert_card(
                        db, occurrence_key=occurrence, goal_id=None, source_id=source_id,
                        kind=alert_kind, title=title, what_changed=what, why_it_matters=why,
                        prep=prep, due=instant, expires=instant + 3600, decision=decision, instant=instant,
                        entity_id=entity_id,
                    )
                    created += 1
                    self.store.ledger(db, "battery_alert", title, occurrence_key=occurrence, source_id=source_id)
                elif card_row["status"] in ("pending", "ready"):
                    db.execute(
                        "UPDATE cards SET expires_at=?, title=?, what_changed=?, why_it_matters=?, citations=?, updated_at=? WHERE id=?",
                        (instant + 3600, title, what, why, citations, instant, card_row["id"]),
                    )
                    updated += 1
            cursor = _digest(payload)
            db.execute(
                "UPDATE sources SET outage=0, last_error=NULL, last_success=?, cursor=?, updated_at=? WHERE source_id=?",
                (instant, cursor, instant, source_id),
            )
            self.store.ledger(db, "source_observed", f"battery_alerts_created={created} updated={updated}", source_id=source_id)
        return {"status": "ok", "source_id": source_id, "created": created, "updated": updated}

    def _ingest_reminders(self, source, records, payload, now_dt, instant) -> dict:
        source_id = source["source_id"]
        created = updated = 0
        with self.store.connect(write=True) as db:
            current = self._source_row(db, source_id)
            if not self._can_run(db):
                return {"status": "paused", "source_id": source_id}
            for record in records:
                reminder_id = record.get("id")
                title = record.get("title")
                due_at_str = record.get("due_at")
                message = record.get("message", "")
                if not reminder_id or not title or not due_at_str:
                    continue
                try:
                    due_at = parse_instant(due_at_str)
                except (ValueError, TypeError):
                    continue
                occurrence = f"reminder:{_digest([source_id, reminder_id])[:32]}"
                seconds = (due_at - now_dt).total_seconds()
                if seconds < -3600:  # More than 1 hour overdue
                    continue
                card_row = db.execute("SELECT * FROM cards WHERE occurrence_key=?", (occurrence,)).fetchone()
                what = f"Reminder: {title}" + (f" — {message}" if message else "")
                why = f"Scheduled reminder from {record.get('source', 'system')}."
                citations = json.dumps([{"source_id": source_id, "path": current["path"], "reminder_id": reminder_id, "due_at": due_at_str}])
                decision = Decision("notify", "high" if seconds < 300 else "normal", "high", "low", why)
                prep = PrepResult("not_applicable")
                expires = _stamp(due_at) + 3600
                if card_row is None:
                    self._insert_card(
                        db, occurrence_key=occurrence, goal_id=None, source_id=source_id,
                        kind="reminder", title=title, what_changed=what, why_it_matters=why,
                        prep=prep, due=_stamp(due_at), expires=expires, decision=decision, instant=instant,
                        entity_id=reminder_id,
                    )
                    created += 1
                    self.store.ledger(db, "reminder_due", title, occurrence_key=occurrence, source_id=source_id)
                elif card_row["status"] in ("pending", "ready"):
                    db.execute(
                        "UPDATE cards SET expires_at=?, title=?, what_changed=?, why_it_matters=?, citations=?, updated_at=? WHERE id=?",
                        (expires, title, what, why, citations, instant, card_row["id"]),
                    )
                    updated += 1
            cursor = _digest(payload)
            db.execute(
                "UPDATE sources SET outage=0, last_error=NULL, last_success=?, cursor=?, updated_at=? WHERE source_id=?",
                (instant, cursor, instant, source_id),
            )
            self.store.ledger(db, "source_observed", f"reminders_created={created} updated={updated}", source_id=source_id)
        return {"status": "ok", "source_id": source_id, "created": created, "updated": updated}

    def _ingest_schedule(self, source, records, payload, now_dt, instant) -> dict:
        source_id = source["source_id"]
        created = updated = 0
        with self.store.connect(write=True) as db:
            current = self._source_row(db, source_id)
            if not self._can_run(db):
                return {"status": "paused", "source_id": source_id}
            for record in records:
                event_id = record.get("id")
                title = record.get("title")
                start_str = record.get("start")
                end_str = record.get("end")
                event_type = record.get("type", "event")
                if not event_id or not title or not start_str:
                    continue
                try:
                    start = parse_instant(start_str)
                    end = parse_instant(end_str) if end_str else None
                except (ValueError, TypeError):
                    continue
                occurrence = f"schedule:{_digest([source_id, event_id])[:32]}"
                seconds = (start - now_dt).total_seconds()
                if seconds < -3600:  # More than 1 hour past
                    continue
                card_row = db.execute("SELECT * FROM cards WHERE occurrence_key=?", (occurrence,)).fetchone()
                local_start = start.astimezone(now_dt.tzinfo or UTC).strftime("%H:%M")
                what = f"Upcoming {event_type}: {title} at {local_start}."
                if end:
                    local_end = end.astimezone(now_dt.tzinfo or UTC).strftime("%H:%M")
                    what += f" Ends at {local_end}."
                why = f"Scheduled {event_type} from proactive routine."
                citations = json.dumps([{"source_id": source_id, "path": current["path"], "event_id": event_id, "start": utc_iso(start)}])
                decision = Decision("notify", "high" if seconds < 600 else "normal", "high", "low", why)
                prep = PrepResult("not_applicable")
                expires = _stamp(start) + 3600
                if card_row is None:
                    self._insert_card(
                        db, occurrence_key=occurrence, goal_id=None, source_id=source_id,
                        kind="schedule", title=title, what_changed=what, why_it_matters=why,
                        prep=prep, due=_stamp(start), expires=expires, decision=decision, instant=instant,
                        entity_id=event_id,
                    )
                    created += 1
                    self.store.ledger(db, "schedule_event", title, occurrence_key=occurrence, source_id=source_id)
                elif card_row["status"] in ("pending", "ready"):
                    db.execute(
                        "UPDATE cards SET expires_at=?, title=?, what_changed=?, why_it_matters=?, citations=?, updated_at=? WHERE id=?",
                        (expires, title, what, why, citations, instant, card_row["id"]),
                    )
                    updated += 1
            cursor = _digest(payload)
            db.execute(
                "UPDATE sources SET outage=0, last_error=NULL, last_success=?, cursor=?, updated_at=? WHERE source_id=?",
                (instant, cursor, instant, source_id),
            )
            self.store.ledger(db, "source_observed", f"schedule_created={created} updated={updated}", source_id=source_id)
        return {"status": "ok", "source_id": source_id, "created": created, "updated": updated}

    def _ingest_study(self, source, records, payload, now_dt, instant) -> dict:
        source_id = source["source_id"]
        created = updated = 0
        with self.store.connect(write=True) as db:
            current = self._source_row(db, source_id)
            if not self._can_run(db):
                return {"status": "paused", "source_id": source_id}
            for record in records:
                goal_id = record.get("goal_id")
                topic = record.get("topic")
                progress = record.get("progress", "")
                if not goal_id or not topic:
                    continue
                goal_row = db.execute("SELECT * FROM goals WHERE id=? AND status='open'", (goal_id,)).fetchone()
                if not goal_row:
                    continue
                goal = self._goal(goal_row)
                occurrence = f"study:{_digest([source_id, goal_id, topic])[:32]}"
                card_row = db.execute("SELECT * FROM cards WHERE occurrence_key=?", (occurrence,)).fetchone()
                what = f"Study session: {topic} for goal “{goal['title']}”." + (f" Progress: {progress}" if progress else "")
                why = "Track study progress against open goal."
                citations = json.dumps([{"source_id": source_id, "path": current["path"], "goal_id": goal_id, "topic": topic}])
                decision = Decision("notify", "normal", "high", "low", why)
                prep = PrepResult("not_applicable")
                if card_row is None:
                    self._insert_card(
                        db, occurrence_key=occurrence, goal_id=goal_id, source_id=source_id,
                        kind="study_progress", title=f"Study: {topic}", what_changed=what, why_it_matters=why,
                        prep=prep, due=instant, expires=instant + 86400, decision=decision, instant=instant,
                        entity_id=topic,
                    )
                    created += 1
                    self.store.ledger(db, "study_progress", topic, occurrence_key=occurrence, source_id=source_id, goal_id=goal_id)
                elif card_row["status"] in ("pending", "ready"):
                    db.execute(
                        "UPDATE cards SET expires_at=?, title=?, what_changed=?, why_it_matters=?, citations=?, updated_at=? WHERE id=?",
                        (instant + 86400, f"Study: {topic}", what, why, citations, instant, card_row["id"]),
                    )
                    updated += 1
            cursor = _digest(payload)
            db.execute(
                "UPDATE sources SET outage=0, last_error=NULL, last_success=?, cursor=?, updated_at=? WHERE source_id=?",
                (instant, cursor, instant, source_id),
            )
            self.store.ledger(db, "source_observed", f"study_created={created} updated={updated}", source_id=source_id)
        return {"status": "ok", "source_id": source_id, "created": created, "updated": updated}

    def _related_goal(self, db, record):
        goal_id = record.get("goal_id")
        if isinstance(goal_id, str) and goal_id:
            row = db.execute("SELECT * FROM goals WHERE id=? AND status='open'", (goal_id,)).fetchone()
            return self._goal(row) if row is not None else None
        open_goals = [self._goal(row) for row in db.execute("SELECT * FROM goals WHERE status='open' ORDER BY created_at, id")]
        if not open_goals:
            return None
        words = {w for w in re.findall(r"[a-z0-9]{3,}", record.get("summary", "").casefold())}
        for goal in open_goals:
            title_words = {w for w in re.findall(r"[a-z0-9]{3,}", goal["title"].casefold())}
            if words & title_words:
                return goal
        return open_goals[0] if len(open_goals) == 1 else None

    @staticmethod
    def _cancel_entity_cards(db, source_id, entity_id, occurrence_key, status, instant, detail):
        query = "SELECT * FROM cards WHERE source_id=? AND entity_id=? AND status IN ('pending','ready')"
        args = [source_id, entity_id]
        if occurrence_key is not None:
            query += " AND occurrence_key=?"
            args.append(occurrence_key)
        rows = db.execute(query, args).fetchall()
        for row in rows:
            db.execute("UPDATE cards SET status=?, updated_at=? WHERE id=?", (status, instant, row["id"]))
            db.execute(
                "INSERT INTO ledger (at, kind, detail, occurrence_key, source_id, goal_id) VALUES (?, 'card_invalidated', ?, ?, ?, ?)",
                (instant, f"{detail}: {row['title']}"[:1024], row["occurrence_key"], source_id, row["goal_id"]),
            )
        return len(rows)

    # ---- ticking & legacy followups.db bridge -----------------------------
    def sync_legacy_followups(self) -> int:
        """Refresh the projection without advancing the reminder clock."""
        with self.store.connect(write=True) as db:
            return self._sync_followups(db, self.clock(), [])

    def _sync_followups(self, db, instant, ready):
        legacy = self.root / "followups.db"
        if not legacy.is_file() or legacy.is_symlink():
            return 0
        # Only reconcile currently active cards and reminders. History can be large.
        db.execute("ATTACH DATABASE ? AS legacy", (legacy.as_uri() + "?mode=ro",))
        try:
            db.execute("""
                UPDATE cards SET status=(
                    SELECT CASE f.status WHEN 'pending' THEN 'superseded' ELSE f.status END
                    FROM legacy.followup f WHERE f.id=cards.id
                ), updated_at=?
                WHERE kind='legacy_followup' AND status IN ('ready','pending','read')
                  AND EXISTS (SELECT 1 FROM legacy.followup f WHERE f.id=cards.id
                              AND (f.status NOT IN ('ready', 'read')
                                   OR (f.status='read' AND cards.status='ready')))
            """, (instant,))
            imported = 0
            for row in db.execute("SELECT * FROM legacy.followup WHERE status='ready' ORDER BY due_at, id"):
                fid = row["id"]
                goal_id = "legacy-" + fid[:24]
                db.execute(
                    "INSERT INTO goals (id, title, status, generation, checkpoint, checkpoint_at, created_at, updated_at) "
                    "VALUES (?, ?, 'open', ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                    "checkpoint=excluded.checkpoint, checkpoint_at=excluded.checkpoint_at, updated_at=excluded.updated_at "
                    "WHERE goals.checkpoint!=excluded.checkpoint",
                    (goal_id, row["goal"], int(bool(row["checkpoint"])), row["checkpoint"],
                     row["updated_at"] if row["checkpoint"] else None, row["updated_at"], instant))
                changed = db.execute(
                    "INSERT INTO cards (id, occurrence_key, goal_id, kind, status, due_at, expires_at, title, "
                    "what_changed, why_it_matters, prep_status, usefulness, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'legacy_followup', 'ready', ?, ?, ?, ?, 'Scheduled follow-up', "
                    "'not_applicable', 'high', ?, ?) ON CONFLICT(occurrence_key) DO UPDATE SET "
                    "status='ready', due_at=excluded.due_at, expires_at=excluded.expires_at, "
                    "what_changed=excluded.what_changed, updated_at=excluded.updated_at "
                    "WHERE cards.status='superseded' OR (cards.status IN ('ready','read') AND "
                    "cards.due_at!=excluded.due_at)",
                    (fid, 'legacy:' + fid, goal_id, row["due_at"], row["due_at"] + row["grace_seconds"],
                     row["goal"], row["message"] or row["goal"], row["updated_at"], instant))
                if changed.rowcount:
                    imported += 1
                    ready.append(fid)
            return imported
        finally:
            try:
                db.execute("DETACH DATABASE legacy")
            except sqlite3.Error:
                pass

    def tick(self, now=None, quiet: QuietHours | None = None, *, desktop_notify: bool = False) -> list[str]:
        now_dt = self._instant(now)
        instant = _stamp(now_dt)
        ready: list[str] = []
        notify_count = 0
        with self.store.connect(write=True) as db:
            db.execute("UPDATE cards SET status='expired', updated_at=? WHERE status IN ('pending','ready') "
                       "AND kind IN ('daily_briefing','focus_review') AND expires_at<=?", (instant, instant))
            if self._can_run(db) and not (quiet and quiet.contains(now_dt)):
                activity = db.execute("SELECT * FROM routine WHERE id=1").fetchone()
                schedule = Routine.parse(routine_settings(json.loads(activity["settings"])))
                local = now_dt.astimezone(schedule.personal.zone)
                if activity["activity"] not in PROTECTED:
                    personal = schedule.personal.contains(local)
                    self._tick_due(db, instant, ready, quiet, schedule.personal, personal)
                    if not personal:
                        if (self.root / 'followups.db').is_file():
                            from kernel.proactive.followups import Followups
                            from kernel.proactive.followups import (
                                QuietHours as FollowupQuietHours,
                            )
                            if (self.root / 'followups.db').is_symlink():
                                raise PermissionError('Refusing linked follow-up store')
                            followup_quiet = (FollowupQuietHours(quiet.start, quiet.end, quiet.zone)
                                              if quiet is not None else None)
                            Followups(self.root).tick(now_dt, quiet=followup_quiet)
                            self._sync_followups(db, instant, ready)
                        notify_count = len(ready)
                    self._tick_routine(db, schedule, activity, local, personal, ready)
        self.publish()
        if notify_count and desktop_notify and self.control_state()["can_run"]:
            self._pulse(notify_count)
        return ready

    def _tick_routine(self, db, schedule, activity, local, personal, ready):
        phase = schedule.phase(local, activity)
        if phase is None:
            return
        kind, release, expiry = phase
        instant = local.timestamp()
        focus = kind == "focus_review"
        key = f"routine:{kind}:{local.date()}"
        card = db.execute("SELECT * FROM cards WHERE occurrence_key=?", (key,)).fetchone()
        if card and (card["status"] != "pending" or instant < max(release, card["due_at"])):
            return
        work = priority(db, local, focus=focus)
        if not work:
            if card:
                db.execute("UPDATE cards SET status='suppressed', updated_at=? WHERE id=?", (instant, card["id"]))
            return
        due = datetime.fromtimestamp(work["due_at"], local.tzinfo).strftime("%H:%M %Z")
        title = "Work briefing"
        what = f"Priority check-in: {work['title']} at {due}."
        why = "Scheduled follow-up for an open goal."
        summary = f"Last checkpoint: {work['checkpoint'][:240]}" if work["checkpoint"] else None
        if focus:
            title = "Focus reminder"
            what = f"Urgent check-in: {work['title']} at {due}."
            why = "You marked this follow-up urgent."
            summary = None
            if schedule.discipline != "gentle":
                title = "Focus proposal"
                why += " You reported off-task activity."
                summary = f"Return to {work['title']} before the check-in?"
            expiry = min(expiry, work["due_at"])
        citations = [{"goal_id": work["goal_id"], "slot_id": work["id"], "due_at": _iso(work["due_at"]),
                      "urgent": bool(work["urgent"])}]
        if focus:
            citations.append({"source": "owner_activity", "observed_at": _iso(activity["observed_at"])})
        urgency = "high" if work["urgent"] else "normal"
        if card is None:
            card_id = self._insert_card(
                db, occurrence_key=key, goal_id=work["goal_id"], entity_id=work["id"], kind=kind,
                title=title, what_changed=what, why_it_matters=why, prep=PrepResult("prepared", summary, citations),
                due=release, expires=expiry, decision=Decision("notify", urgency, "high", "low", why), instant=instant,
            )
        else:
            # Re-read the pending slot and checkpoint at release; preparation is not a commitment.
            card_id = card["id"]
            db.execute("UPDATE cards SET goal_id=?, entity_id=?, what_changed=?, prepared=?, citations=?, "
                       "urgency=?, expires_at=?, updated_at=? WHERE id=?",
                       (work["goal_id"], work["id"], what, summary, json.dumps(citations),
                        urgency, expiry, instant, card_id))
        if not personal and instant >= release:
            self._ready(db, self._card_row(db, card_id), instant, ready)

    def _tick_due(self, db, instant, ready, quiet, personal_hours, personal) -> None:
        def deferred(slot):
            due = datetime.fromtimestamp(slot["due_at"], UTC)
            return ((quiet is not None and quiet.contains(due))
                    or (instant - slot["due_at"] < 86400 and personal_hours.contains(due)))

        expired = db.execute(
            "SELECT * FROM slots WHERE status='pending' AND due_at + grace_seconds <= ?", (instant,)
        ).fetchall()
        for slot in expired:
            if deferred(slot):
                continue
            db.execute("UPDATE slots SET status='expired', updated_at=? WHERE id=?", (instant, slot["id"]))
        slots = db.execute(
            "SELECT * FROM slots WHERE status='pending' AND due_at <= ? "
            "AND (?=0 OR urgent=1 OR kind='explicit') ORDER BY due_at, id LIMIT 100", (instant, personal)
        ).fetchall()
        for slot in slots:
            released = slot["due_at"] + slot["grace_seconds"] <= instant and deferred(slot)
            self._process_slot(db, slot, instant, released_from_quiet=released)
        db.execute(
            "UPDATE cards SET status='expired', updated_at=? WHERE status='pending' AND expires_at IS NOT NULL AND expires_at <= ?",
            (instant, instant),
        )
        due_cards = db.execute(
            "SELECT * FROM cards WHERE status='pending' AND kind NOT IN ('daily_briefing','focus_review') "
            "AND due_at <= ? AND (expires_at IS NULL OR expires_at > ?) "
            "AND (?=0 OR urgency='high') ORDER BY due_at, id LIMIT 100",
            (instant, instant, personal),
        ).fetchall()
        for card in due_cards:
            if card["source_id"] is not None:
                source = db.execute("SELECT enabled FROM sources WHERE source_id=?", (card["source_id"],)).fetchone()
                if source is None or not source["enabled"]:
                    db.execute("UPDATE cards SET status='suppressed', updated_at=? WHERE id=?", (instant, card["id"]))
                    self.store.ledger(db, "card_suppressed", "source revoked", occurrence_key=card["occurrence_key"], source_id=card["source_id"], goal_id=card["goal_id"])
                    continue
            if card["goal_id"] is not None:
                goal = db.execute("SELECT * FROM goals WHERE id=?", (card["goal_id"],)).fetchone()
                if goal is None or goal["status"] != "open":
                    db.execute("UPDATE cards SET status='suppressed', updated_at=? WHERE id=?", (instant, card["id"]))
                    continue
            self._ready(db, card, instant, ready)

    def _ready(self, db, card, instant, ready):
        db.execute("UPDATE cards SET status='ready', updated_at=? WHERE id=?", (instant, card["id"]))
        self.store.ledger(db, "card_ready", card["title"], occurrence_key=card["occurrence_key"], source_id=card["source_id"], goal_id=card["goal_id"])
        ready.append(card["id"])

    def _process_slot(self, db, slot, instant, *, released_from_quiet=False):
        goal_row = db.execute("SELECT * FROM goals WHERE id=?", (slot["goal_id"],)).fetchone()
        if goal_row is None or goal_row["status"] != "open":
            db.execute("UPDATE slots SET status='suppressed', updated_at=? WHERE id=?", (instant, slot["id"]))
            return
        goal = self._goal(goal_row)
        due = instant if released_from_quiet else slot["due_at"]
        expires = due + slot["grace_seconds"]

        if slot["kind"] == "explicit":
            occurrence = "explicit:" + slot["id"]
            if db.execute("SELECT 1 FROM cards WHERE occurrence_key=?", (occurrence,)).fetchone():
                db.execute("UPDATE slots SET status='done', updated_at=? WHERE id=?", (instant, slot["id"]))
                return
            decision = classify_explicit(goal)
            if decision.action == "silent":
                db.execute("UPDATE slots SET status='suppressed', updated_at=? WHERE id=?", (instant, slot["id"]))
                return
            checkpoint = slot["checkpoint"] or goal["checkpoint"]
            prep = prepare(goal, checkpoint, folder=goal["folder"]) if checkpoint else PrepResult("skipped")
            self._insert_card(
                db, occurrence_key=occurrence, goal_id=goal["id"], kind="explicit_followup",
                title=goal["title"], what_changed=slot["prompt"],
                why_it_matters=f"Explicit scheduled prompt for “{goal['title']}”.",
                prep=prep, due=due, expires=expires, decision=decision, instant=instant,
            )
            db.execute("UPDATE slots SET status='done', updated_at=? WHERE id=?", (instant, slot["id"]))
            return

        checkpoint = slot["checkpoint"] or goal["checkpoint"]
        if not checkpoint:
            question_key = "q:" + _digest([goal["id"], "checkpoint", goal["generation"]])[:40]
            if db.execute("SELECT 1 FROM cards WHERE question_key=?", (question_key,)).fetchone():
                db.execute("UPDATE slots SET status='done', updated_at=? WHERE id=?", (instant, slot["id"]))
                return
            occurrence = "question:" + slot["id"]
            decision = classify_checkpoint(goal, previous="", current="", has_question=False)
            if slot["urgent"]:
                decision = replace(decision, urgency="high")
            self._insert_card(
                db, occurrence_key=occurrence, question_key=question_key,
                goal_id=goal["id"], kind="question",
                title=f"Checkpoint: {goal['title']}"[:160],
                what_changed=f"Scheduled check-in for “{goal['title']}” is due with no fresh checkpoint.",
                why_it_matters="Jarvis needs your latest checkpoint to prepare the next step.",
                prep=PrepResult("not_applicable"), due=due, expires=None,
                decision=decision, instant=instant,
            )
            db.execute("UPDATE slots SET status='done', updated_at=? WHERE id=?", (instant, slot["id"]))
            return

        occurrence = "next:" + _digest([goal["id"], "next_step", goal["generation"], checkpoint])[:40]
        if db.execute("SELECT 1 FROM cards WHERE occurrence_key=?", (occurrence,)).fetchone():
            db.execute("UPDATE slots SET status='done', updated_at=? WHERE id=?", (instant, slot["id"]))
            return
        decision = classify_checkpoint(goal, previous="", current=checkpoint, has_question=False)
        if slot["urgent"]:
            decision = replace(decision, urgency="high")
        if decision.action == "silent":
            db.execute("UPDATE slots SET status='done', updated_at=? WHERE id=?", (instant, slot["id"]))
            return
        prep = prepare(goal, checkpoint, folder=goal["folder"])
        prepared = prep.summary if prep.status == "prepared" else None
        citations = prep.citations if prep.status == "prepared" else []
        card_id = self._insert_card(
            db, occurrence_key=occurrence, goal_id=goal["id"], kind="next_step",
            title=goal["title"], what_changed=f"Fresh checkpoint saved: {checkpoint[:400]}",
            why_it_matters=f"Continue from the latest checkpoint for “{goal['title']}”.",
            prep=PrepResult(prep.status, prepared, citations, prep.error),
            due=due, expires=expires, decision=decision, instant=instant,
        )
        self.store.ledger(db, "next_step_prepared", f"{prep.status} {occurrence}", occurrence_key=occurrence, goal_id=goal["id"])
        db.execute("UPDATE slots SET status='done', updated_at=? WHERE id=?", (instant, slot["id"]))
        return card_id

    def _insert_card(
        self, db, *, occurrence_key, goal_id, kind, title, what_changed, why_it_matters,
        prep: PrepResult, due, expires, decision, instant,
        question_key=None, source_id=None, entity_id=None,
    ) -> str:
        card_id = uuid.uuid4().hex
        prepared = prep.summary if prep.status == "prepared" else None
        citations = prep.citations if prep.status == "prepared" else []
        db.execute(
            "INSERT INTO cards (id, occurrence_key, question_key, goal_id, source_id, kind, "
            "status, due_at, expires_at, title, what_changed, why_it_matters, prepared, "
            "prep_status, citations, urgency, usefulness, uncertainty, entity_id, meta, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?, ?, ?, '{}', ?, ?)",
            (
                card_id, occurrence_key, question_key, goal_id, source_id, kind, due, expires,
                title, what_changed, why_it_matters, prepared, prep.status,
                json.dumps(citations, ensure_ascii=False), decision.urgency, decision.usefulness,
                decision.uncertainty, entity_id, instant, instant,
            ),
        )
        self.store.ledger(db, "card_created", title[:200], occurrence_key=occurrence_key, source_id=source_id, goal_id=goal_id)
        return card_id

    # ---- presentation ------------------------------------------------------
    def snapshot(self) -> dict:
        control = self.control_state()
        state = "stopped" if control["stop_all"] else "paused" if control["paused"] else "active"
        ready = self.inbox()
        return {
            "at": _iso(self.clock()),
            "state": state,
            "voice_required": False,
            "ready": ready,
            "count": len(ready),
        }

    def publish(self) -> dict:
        snapshot = self.snapshot()
        if self.runtime_dir is None:
            return snapshot
        directory = Path(self.runtime_dir)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Proactive runtime directory must be private and owned by this user")
        payload = json.dumps(snapshot, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        fd, tmp = tempfile.mkstemp(prefix=".proactive.", suffix=".tmp", dir=str(directory))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(tmp, directory / "proactive.json")
        finally:
            Path(tmp).unlink(missing_ok=True)
        return snapshot

    def _pulse(self, count: int) -> None:
        executable = shutil.which("notify-send")
        if not executable:
            return
        try:
            subprocess.run(
                [executable, "--app-name=Jarvis", "Jarvis", f"{count} new in your Jarvis inbox."],
                check=False, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
