"""Persistent 1-32 action DAG engine, SHA-256 plan expiry, and event trigger scheduler.

Ported from OMA-JAR `control_core/native/src/{plan,engine,scheduler,state}.rs`
and `control_core/control.py`:
- 1-32 action DAG with `depends_on`, cycle detection, `when` field conditions,
  per-resource locks, and per-action deadlines including queue and lock waits
- SHA-256 approval digests bound to state directory & stop epoch, with 120s plan expiry
- Persistent SQLite state (`$XDG_STATE_HOME/jarvis/workflows.sqlite`) preventing duplicate dispatch
- Event triggers (`manual`, `after`, `at`, `path`, `window`, `usb`,
  `network`, `battery_below`, `process_exit`, `service_failure`)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import hypr_native
from .outcomes import classify_result

log = logging.getLogger("jarvis.dag")

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_VALID_TRIGGERS = frozenset({
    "manual", "after", "at", "path", "window",
    "usb", "network", "battery_below", "process_exit", "service_failure",
})
DEFAULT_PLAN_TTL_SECONDS = 120
MAX_PLAN_TTL_SECONDS = 300


class WorkflowError(ValueError):
    """Raised on invalid DAG plans, expired digests, or blocked execution."""


def _state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    root = (Path(base) if base and os.path.isabs(base) else Path.home() / ".local/share") / "jarvis"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    return root


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def validate_trigger(name: str, trigger: dict[str, Any]) -> None:
    if not isinstance(name, str) or not _ID_RE.fullmatch(name):
        raise WorkflowError("invalid_workflow_name")
    if not isinstance(trigger, dict):
        raise WorkflowError("invalid_trigger")
    kind = trigger.get("kind")
    if not isinstance(kind, str) or kind not in _VALID_TRIGGERS:
        raise WorkflowError(f"unsupported trigger kind: {kind!r}")
    if kind == "after":
        sec = trigger.get("seconds")
        if type(sec) is not int or not 1 <= sec <= 31_536_000:
            raise WorkflowError("after trigger requires integer seconds (1..31536000)")
    elif kind == "at":
        unix_ts = trigger.get("unix")
        if type(unix_ts) is not int or unix_ts <= int(time.time()):
            raise WorkflowError("at trigger requires future unix timestamp")
    elif kind == "path":
        p = trigger.get("path", "")
        if not isinstance(p, str) or not p.startswith("/") or len(p) >= 4096 or "\x00" in p or "\n" in p:
            raise WorkflowError("path trigger requires an absolute path")
    elif kind == "window":
        cls = trigger.get("class", "")
        if not isinstance(cls, str) or not 1 <= len(cls) <= 128:
            raise WorkflowError("window trigger requires non-empty class")
    elif kind == "battery_below":
        pct = trigger.get("percent")
        if type(pct) is not int or not 1 <= pct <= 100:
            raise WorkflowError("battery_below trigger requires percent 1..100")
    elif kind == "process_exit":
        pid = trigger.get("pid")
        if type(pid) is not int or pid <= 1 or not Path(f"/proc/{pid}").exists():
            raise WorkflowError("process_exit trigger requires active pid > 1")
    elif kind == "service_failure":
        unit = trigger.get("unit", "")
        if not isinstance(unit, str) or not _ID_RE.fullmatch(unit) or not unit.endswith(".service") or unit.startswith("-"):
            raise WorkflowError("service_failure trigger requires a .service unit name")


@dataclass
class DAGAction:
    action_id: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    resource_keys: list[str] = field(default_factory=list)
    timeout_ms: int = 15000
    when: dict[str, Any] | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any], index: int) -> DAGAction:
        if not isinstance(raw, dict):
            raise WorkflowError(f"action[{index}] must be an object")
        aid = str(raw.get("action_id") or raw.get("id") or f"a{index + 1}")
        if not _ID_RE.fullmatch(aid):
            raise WorkflowError(f"invalid action_id: {aid!r}")
        tool = raw.get("tool") or raw.get("capability")
        if not isinstance(tool, str) or not _ID_RE.fullmatch(tool):
            raise WorkflowError(f"invalid tool on action {aid}")
        args = raw.get("args") if "args" in raw else raw.get("parameters", {})
        if not isinstance(args, dict):
            raise WorkflowError(f"args on action {aid} must be an object")
        execution = raw.get("execution")
        exec_cfg: dict[str, Any] = execution if isinstance(execution, dict) else {}
        depends_on = exec_cfg.get("depends_on", raw.get("depends_on", []))
        resource_keys = exec_cfg.get("resource_keys", raw.get("resource_keys", []))
        timeout_ms = exec_cfg.get("timeout_ms", raw.get("timeout_ms", 15000))
        when = exec_cfg.get("when", raw.get("when"))
        if not isinstance(depends_on, list) or len(depends_on) > 32 or not all(isinstance(d, str) and _ID_RE.fullmatch(d) for d in depends_on):
            raise WorkflowError(f"invalid depends_on on action {aid}")
        if not isinstance(resource_keys, list) or len(resource_keys) > 16 or not all(isinstance(k, str) and _ID_RE.fullmatch(k) for k in resource_keys):
            raise WorkflowError(f"invalid resource_keys on action {aid}")
        if type(timeout_ms) is not int or not 1 <= timeout_ms <= 300_000:
            raise WorkflowError(f"timeout_ms out of bounds on action {aid}")
        if when is not None and (
            not isinstance(when, dict)
            or set(when.keys()) != {"action_id", "field", "equals"}
            or when["action_id"] not in depends_on
            or not isinstance(when["field"], str)
            or not _ID_RE.fullmatch(when["field"])
        ):
            raise WorkflowError(f"invalid when condition on action {aid}")
        return cls(
            action_id=aid,
            tool=tool,
            args=args,
            depends_on=depends_on,
            resource_keys=resource_keys,
            timeout_ms=timeout_ms,
            when=when,
        )

    def to_dict(self) -> dict[str, Any]:
        ex: dict[str, Any] = {
            "depends_on": self.depends_on,
            "resource_keys": self.resource_keys,
            "timeout_ms": self.timeout_ms,
        }
        if self.when is not None:
            ex["when"] = self.when
        return {
            "action_id": self.action_id,
            "tool": self.tool,
            "args": self.args,
            "execution": ex,
        }


def validate_dag(actions_raw: list[dict[str, Any]]) -> list[DAGAction]:
    if not isinstance(actions_raw, list) or not 1 <= len(actions_raw) <= 32:
        raise WorkflowError("invalid_workflow_size: DAG requires 1 to 32 actions")
    actions = [DAGAction.from_dict(item, i) for i, item in enumerate(actions_raw)]
    ids = {a.action_id for a in actions}
    if len(ids) != len(actions):
        raise WorkflowError("duplicate_action_id")
    for a in actions:
        for dep in a.depends_on:
            if dep not in ids:
                raise WorkflowError(f"unknown_dependency: {dep} on {a.action_id}")
    ready: set[str] = set()
    while len(ready) < len(actions):
        progressed = False
        for a in actions:
            if a.action_id not in ready and all(d in ready for d in a.depends_on):
                ready.add(a.action_id)
                progressed = True
        if not progressed:
            raise WorkflowError("cyclic_dependency detected in workflow DAG")
    return actions


def create_plan(
    actions: list[dict[str, Any]],
    *,
    task_id: str | None = None,
    request_id: str | None = None,
    ttl_seconds: int = DEFAULT_PLAN_TTL_SECONDS,
) -> dict[str, Any]:
    """Build a bounded, expiring 1-32 action DAG plan envelope."""
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= MAX_PLAN_TTL_SECONDS:
        raise WorkflowError(f"ttl_seconds must be 1..{MAX_PLAN_TTL_SECONDS}")
    parsed = validate_dag(actions)
    tid = task_id or f"wf-{uuid.uuid4().hex[:16]}"
    rid = request_id or f"req-{uuid.uuid4().hex[:16]}"
    if not _ID_RE.fullmatch(tid) or not _ID_RE.fullmatch(rid):
        raise WorkflowError("invalid task_id or request_id")
    return {
        "schema_version": 1,
        "task_id": tid,
        "request_id": rid,
        "idempotency_key": uuid.uuid4().hex,
        "deadline_ms": _now_ms() + int(ttl_seconds) * 1000,
        "actions": [a.to_dict() for a in parsed],
    }


class WorkflowStore:
    """SQLite-backed DAG journal, approval digest authority, and workflow registry."""

    def __init__(self, db_path: Path | None = None):
        self.root = db_path.parent if db_path else _state_dir()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db_path = db_path or (self.root / "workflows.sqlite")
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS policy (
                    id INTEGER PRIMARY KEY,
                    stopped INTEGER NOT NULL DEFAULT 0,
                    epoch INTEGER NOT NULL DEFAULT 0
                );
                INSERT OR IGNORE INTO policy(id, stopped, epoch) VALUES (1, 0, 0);
                CREATE TABLE IF NOT EXISTS action_history (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
                    correlation_id TEXT NOT NULL, source TEXT NOT NULL, operation TEXT NOT NULL,
                    project_scope TEXT NOT NULL, trigger TEXT NOT NULL, deadline REAL, epoch INTEGER,
                    state TEXT NOT NULL, timestamp REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS history_correlation ON action_history(correlation_id, sequence);
                CREATE TABLE IF NOT EXISTS executions (
                    task_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    plan_digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    actions_json TEXT NOT NULL,
                    results_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    name TEXT PRIMARY KEY,
                    plan_json TEXT NOT NULL,
                    plan_digest TEXT NOT NULL,
                    trigger_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_status TEXT,
                    last_run_at INTEGER,
                    created_at INTEGER NOT NULL
                );
                """
            )
        if self.db_path.exists():
            os.chmod(self.db_path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        return conn

    def policy(self) -> tuple[bool, int]:
        with self._connect() as db:
            row = db.execute("SELECT stopped, epoch FROM policy WHERE id=1").fetchone()
            return bool(row["stopped"]), int(row["epoch"])

    def emergency_stop(self, stopped: bool = True) -> tuple[bool, int]:
        with self._connect() as db:
            db.execute("UPDATE policy SET stopped=?, epoch=epoch+1 WHERE id=1", (1 if stopped else 0,))
        return self.policy()

    def digest(self, plan: dict[str, Any]) -> str:
        _, epoch = self.policy()
        payload = [str(self.root.resolve()), epoch, plan]
        return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()

    def review_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(plan, dict) or plan.get("schema_version") != 1:
            raise WorkflowError("invalid_plan")
        for key in ("task_id", "request_id", "idempotency_key"):
            if not isinstance(plan.get(key), str) or not _ID_RE.fullmatch(plan[key]):
                raise WorkflowError(f"invalid_{key}")
        actions = validate_dag(plan.get("actions", []))
        if "workflow_name" in plan:
            name = plan["workflow_name"]
            if not isinstance(name, str) or not _ID_RE.fullmatch(name):
                raise WorkflowError("invalid_workflow_name")
            wf = self.get_workflow(name)
            if (not wf or not wf["enabled"] or wf["digest"] != plan.get("workflow_revision")
                    or wf["trigger"] != plan.get("trigger")
                    or wf["plan"]["actions"] != plan["actions"]):
                raise WorkflowError("workflow_changed_or_disabled")
        deadline = plan.get("deadline_ms")
        if type(deadline) is not int:
            raise WorkflowError("invalid_deadline")
        remaining_ms = deadline - _now_ms()
        if remaining_ms <= 0:
            raise WorkflowError("plan_expired")
        if remaining_ms > MAX_PLAN_TTL_SECONDS * 1000 + 5000:
            raise WorkflowError("invalid_deadline")
        digest = self.digest(plan)
        return {
            "ok": True,
            "digest": digest,
            "task_id": plan["task_id"],
            "action_count": len(actions),
            "expires_in_seconds": round(remaining_ms / 1000, 2),
            "actions": [a.to_dict() for a in actions],
        }

    def review_workflow(self, name: str) -> dict[str, Any]:
        wf = self.get_workflow(name)
        if not wf or not wf["enabled"]:
            raise WorkflowError("unknown_or_disabled_workflow")
        plan = create_plan(wf["plan"]["actions"])
        plan.update(workflow_name=name, workflow_revision=wf["digest"], trigger=wf["trigger"])
        return {"plan": plan, **self.review_plan(plan)}

    def history(self, task_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as db:
            if task_id:
                rows = db.execute(
                    "SELECT * FROM executions WHERE task_id=?", (task_id,)
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM executions ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        out = []
        for r in rows:
            out.append({
                "task_id": r["task_id"],
                "request_id": r["request_id"],
                "idempotency_key": r["idempotency_key"],
                "plan_digest": r["plan_digest"],
                "status": r["status"],
                "actions": json.loads(r["actions_json"]),
                "results": json.loads(r["results_json"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            })
        return out

    def register_workflow(
        self,
        name: str,
        actions: list[dict[str, Any]],
        trigger: dict[str, Any],
    ) -> dict[str, Any]:
        validate_trigger(name, trigger)
        parsed = validate_dag(actions)
        template = {
            "schema_version": 1,
            "actions": [a.to_dict() for a in parsed],
        }
        # Re-registering an identical disabled workflow must not revive old approvals.
        dg = hashlib.sha256(_canonical_json([str(self.root.resolve()), name, template, trigger, uuid.uuid4().hex]).encode()).hexdigest()
        now = _now_ms()
        with self._connect() as db:
            db.execute(
                """
                INSERT OR REPLACE INTO workflows(name, plan_json, plan_digest, trigger_json, enabled, last_status, last_run_at, created_at)
                VALUES (?, ?, ?, ?, 1, NULL, NULL, ?)
                """,
                (name, _canonical_json(template), dg, _canonical_json(trigger), now),
            )
        return {"ok": True, "name": name, "digest": dg, "trigger": trigger, "action_count": len(parsed)}

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM workflows ORDER BY name").fetchall()
        return [
            {
                "name": r["name"],
                "digest": r["plan_digest"],
                "trigger": json.loads(r["trigger_json"]),
                "plan": json.loads(r["plan_json"]),
                "enabled": bool(r["enabled"]),
                "last_status": r["last_status"],
                "last_run_at": r["last_run_at"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def get_workflow(self, name: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM workflows WHERE name=?", (name,)).fetchone()
        if not row:
            return None
        return {
            "name": row["name"],
            "digest": row["plan_digest"],
            "trigger": json.loads(row["trigger_json"]),
            "plan": json.loads(row["plan_json"]),
            "enabled": bool(row["enabled"]),
            "last_status": row["last_status"],
            "last_run_at": row["last_run_at"],
        }

    def unschedule_workflow(self, name: str) -> dict[str, Any]:
        with self._connect() as db:
            cur = db.execute("UPDATE workflows SET enabled=0 WHERE name=?", (name,))
            if cur.rowcount == 0:
                return {"ok": False, "message": f"unknown workflow {name!r}"}
        return {"ok": True, "name": name, "enabled": False}

    def update_workflow_status(self, name: str, status: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE workflows SET last_status=?, last_run_at=? WHERE name=?",
                (status, _now_ms(), name),
            )


class DAGEngine:
    """Executes validated 1-32 action DAG plans with resource locks & pause/cancel/skip."""

    def __init__(self, store: WorkflowStore | None = None):
        self.store = store or WorkflowStore()
        self._lock = threading.Lock()
        self._resource_locks: dict[str, threading.Lock] = {}
        self._active_jobs: dict[str, dict[str, Any]] = {}
        # Keep the worker bound across plans, even if a timed-out handler is still draining.
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="jarvis-dag")

    def _get_resource_lock(self, key: str) -> threading.Lock:
        with self._lock:
            lock = self._resource_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._resource_locks[key] = lock
            return lock

    def control(self, op: str, task_id: str, action_id: str | None = None) -> dict[str, Any]:
        if op == "status":
            rows = self.store.history(task_id=task_id)
            return rows[0] if rows else {"ok": False, "error": f"unknown_task {task_id!r}"}
        with self._lock:
            job = self._active_jobs.get(task_id)
        if not job:
            return {"ok": False, "error": f"task {task_id!r} is not actively running"}
        if op == "cancel":
            job["cancel"].set()
            job["pause"].clear()
            return {"ok": True, "task_id": task_id, "status": "cancelling"}
        if op == "pause":
            job["pause"].set()
            return {"ok": True, "task_id": task_id, "status": "paused"}
        if op == "resume":
            job["pause"].clear()
            return {"ok": True, "task_id": task_id, "status": "running"}
        if op == "skip" and action_id:
            job["skip"].add(action_id)
            return {"ok": True, "task_id": task_id, "skipped": action_id}
        return {"ok": False, "error": f"unknown control op {op!r}"}

    @staticmethod
    def _extract_field(result_payload: dict[str, Any], field_name: str) -> Any:
        if field_name in result_payload:
            return result_payload[field_name]
        output = result_payload.get("output")
        if isinstance(output, str):
            try:
                parsed = json.loads(output)
                if isinstance(parsed, dict) and field_name in parsed:
                    return parsed[field_name]
            except json.JSONDecodeError:
                pass
        return None

    def execute_plan(
        self,
        plan: dict[str, Any],
        executor: Any,
        *,
        approval_digest: str | None = None,
    ) -> dict[str, Any]:
        from .lifecycle import State, TaskEnvelope
        task = TaskEnvelope('workflow', 'execute', trigger='reviewed')
        with task.bind():
            task.record(State.QUEUED, State.PLANNED)
            result = self._execute_reviewed(plan, executor, approval_digest, task)
            task.finish(result)
            return result

    def _execute_reviewed(self, plan, executor, approval_digest, task):
        from contextvars import copy_context

        from .lifecycle import State, workflow_deadline
        stopped, epoch = self.store.policy()
        if stopped:
            raise WorkflowError("emergency_stop")

        reviewed = self.store.review_plan(plan)
        expected_digest = reviewed["digest"]
        if approval_digest != expected_digest:
            raise WorkflowError("approval_required: SHA-256 plan digest mismatch or missing")

        task_id = str(plan["task_id"])
        request_id = str(plan["request_id"])
        idem_key = str(plan["idempotency_key"])
        actions = [DAGAction.from_dict(a, i) for i, a in enumerate(plan["actions"])]

        now = _now_ms()
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if "workflow_name" in plan and not db.execute(
                "SELECT 1 FROM workflows WHERE name=? AND enabled=1 AND plan_digest=?",
                (plan["workflow_name"], plan["workflow_revision"]),
            ).fetchone():
                raise WorkflowError("workflow_changed_or_disabled")
            prev = db.execute(
                "SELECT status FROM executions WHERE idempotency_key=? OR task_id=?",
                (idem_key, task_id),
            ).fetchone()
            if prev:
                raise WorkflowError(f"already_dispatched (previousStatus={prev['status']})")
            db.execute(
                """
                INSERT INTO executions(task_id, request_id, idempotency_key, plan_digest, status, actions_json, results_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'running', ?, '{}', ?, ?)
                """,
                (task_id, request_id, idem_key, expected_digest, _canonical_json(plan["actions"]), now, now),
            )

        task.guardian_epoch = epoch
        task.deadline = plan['deadline_ms'] / 1000
        task.record(State.RUNNING)
        cancel_ev = threading.Event()
        pause_ev = threading.Event()
        skip_set: set[str] = set()
        with self._lock:
            self._active_jobs[task_id] = {"cancel": cancel_ev, "pause": pause_ev, "skip": skip_set}

        results: dict[str, dict[str, Any]] = {}
        pending = {a.action_id: a for a in actions}

        def cancelled() -> bool:
            # A stop followed by a resume must not revive already queued work.
            if not cancel_ev.is_set() and (self.store.policy() != (False, epoch) or _now_ms() >= plan['deadline_ms']):
                cancel_ev.set()
            return cancel_ev.is_set()

        def timed_out(action, started, *, not_started=False):
            return {"action_id": action.action_id, "tool": action.tool, "status": "timed_out",
                    "ok": False, "effect_status": "not_started" if not_started else "unknown",
                    "output": ("Deadline expired before dispatch." if not_started else
                               "Deadline exceeded; effects unknown. Verify before retrying."),
                    "duration_ms": round((time.monotonic() - started) * 1000)}

        def run_one(action, started, deadline):
            # Each worker runs in its own copy_context; never mutate the shared plan envelope.
            workflow_deadline.set(deadline)

            def stopped():
                return cancelled() or time.monotonic() >= deadline

            locks = []
            try:
                for key in sorted(set(action.resource_keys)):
                    lock = self._get_resource_lock(key)
                    if not lock.acquire(timeout=max(0, deadline - time.monotonic())):
                        return timed_out(action, started, not_started=True)
                    locks.append(lock)
                while pause_ev.is_set() and not stopped():
                    cancel_ev.wait(min(0.05, max(0, deadline - time.monotonic())))
                if time.monotonic() >= deadline:
                    return timed_out(action, started, not_started=True)
                if cancelled():
                    return {"action_id": action.action_id, "status": "cancelled", "ok": False, "output": "cancelled"}
                if action.action_id in skip_set:
                    return {"action_id": action.action_id, "status": "skipped", "ok": True, "output": "skipped by operator"}
                res = executor.call_workflow_step(action.tool, action.args, stopped)
                finished = time.monotonic()
                if finished >= deadline:
                    return timed_out(action, started)
                if cancelled():
                    return {
                        "action_id": action.action_id, "tool": action.tool, "status": "cancelled",
                        "ok": False, "effect_status": "unknown",
                        "output": "Stop requested while action was running; verify its effect before retrying.",
                        "duration_ms": round((finished - started) * 1000),
                    }
                elapsed_ms = round((finished - started) * 1000)
                outcome = classify_result(res.as_tool_result())
                return {
                    "action_id": action.action_id,
                    "tool": action.tool,
                    "status": "succeeded" if outcome.completed else outcome.status,
                    "ok": outcome.completed,
                    "output": res.output,
                    "duration_ms": elapsed_ms,
                }
            except Exception as exc:  # noqa: BLE001
                if time.monotonic() >= deadline:
                    return timed_out(action, started)
                return {
                    "action_id": action.action_id,
                    "tool": action.tool,
                    "status": "failed",
                    "ok": False,
                    "output": str(exc),
                    "duration_ms": round((time.monotonic() - started) * 1000),
                }
            finally:
                for lk in reversed(locks):
                    lk.release()

        try:
            running = {}
            plan_deadline = time.monotonic() + (plan["deadline_ms"] - _now_ms()) / 1000
            while pending or running:
                for aid, (future, action, started, deadline) in list(running.items()):
                    if future.done():
                        results[aid] = future.result()
                    elif time.monotonic() >= deadline:
                        # Running threads retain their locks until they exit. Never publish late success.
                        results[aid] = timed_out(action, started, not_started=future.cancel())
                    else:
                        continue
                    del running[aid]

                for aid, action in list(pending.items()):
                    if not all(dep in results for dep in action.depends_on):
                        continue
                    del pending[aid]
                    if cancelled():
                        results[aid] = {"action_id": aid, "status": "cancelled", "ok": False, "output": "cancelled"}
                        continue

                    dep_failed = [d for d in action.depends_on if not results[d].get("ok")]
                    if dep_failed:
                        results[aid] = {
                            "action_id": aid,
                            "status": "skipped_dependency",
                            "ok": False,
                            "output": f"dependency failed: {', '.join(dep_failed)}",
                        }
                        continue

                    if action.when is not None:
                        dep_res = results[action.when["action_id"]]
                        actual = self._extract_field(dep_res, action.when["field"])
                        if actual != action.when["equals"]:
                            results[aid] = {
                                "action_id": aid,
                                "status": "skipped_condition",
                                "ok": True,
                                "output": f"when condition unmet ({action.when['field']}={actual!r})",
                            }
                            continue

                    started = time.monotonic()
                    deadline = min(plan_deadline, started + action.timeout_ms / 1000)
                    future = self._pool.submit(copy_context().run, run_one, action, started, deadline)
                    running[aid] = future, action, started, deadline

                if running:
                    nearest = min(deadline for _, _, _, deadline in running.values())
                    wait([future for future, *_ in running.values()],
                         timeout=max(0, nearest - time.monotonic()), return_when=FIRST_COMPLETED)

            if cancelled():
                overall = "cancelled"
            elif all(r.get("ok") for r in results.values()):
                overall = "succeeded"
            elif any(r.get("ok") for r in results.values()):
                overall = "partial"
            else:
                overall = "failed"
        finally:
            cancel_ev.set()
            with self._lock:
                self._active_jobs.pop(task_id, None)

        ordered = [results[a.action_id] for a in actions if a.action_id in results]
        with self.store._connect() as db:
            db.execute(
                "UPDATE executions SET status=?, results_json=?, updated_at=? WHERE task_id=?",
                (overall, _canonical_json(ordered), _now_ms(), task_id),
            )
        return {
            "ok": overall == "succeeded",
            "status": overall,
            "task_id": task_id,
            "request_id": request_id,
            "correlation_id": task.correlation_id,
            "plan_digest": expected_digest,
            "results": ordered,
        }


class EventScheduler:
    """Monitors one explicitly armed, reviewed workflow in the user session."""

    def __init__(self, store: WorkflowStore, engine: DAGEngine, executor_factory: Callable[[], Any]):
        self.store = store
        self.engine = engine
        self.executor_factory = executor_factory
        self._stop = threading.Event()
        self._threads: dict[str, threading.Thread] = {}
        self._processes: set[subprocess.Popen] = set()
        self._lock = threading.Lock()
        self._fired: set[str] = set()
        self.results: dict[str, dict[str, Any]] = {}

    def fire(self, name: str, approval_digest: str | None = None, *, plan: dict | None = None) -> dict[str, Any]:
        if not isinstance(plan, dict) or plan.get("workflow_name") != name or not approval_digest:
            raise WorkflowError("approval_required: review the named workflow before running it")
        result = self.engine.execute_plan(plan, self.executor_factory(), approval_digest=approval_digest)
        self.store.update_workflow_status(name, result["status"])
        return result

    def arm(self, name: str, plan: dict[str, Any], digest: str) -> threading.Thread:
        wf = self.store.get_workflow(name)
        if not wf or not wf["enabled"]:
            raise WorkflowError("unknown_or_disabled_workflow")
        trigger = wf["trigger"]
        if trigger.get("kind") == "manual":
            raise WorkflowError("manual workflow has no event trigger")
        reviewed = self.store.review_plan(plan)
        if plan.get("workflow_name") != name or plan.get("workflow_revision") != wf["digest"] or reviewed["digest"] != digest:
            raise WorkflowError("approval_required: reviewed plan, name, or workflow revision changed")
        if self.store.policy()[0]:
            raise WorkflowError("emergency_stop")
        validate_trigger(name, trigger)
        self._stop.clear()
        with self._lock:
            current = self._threads.get(name)
            if current and current.is_alive():
                raise WorkflowError("workflow watcher already armed")
            self._fired.discard(name)
            self.results.pop(name, None)
            thread = threading.Thread(target=self._watch_loop, args=(name, trigger, plan, digest),
                                      name=f"wf-trigger-{name[:16]}", daemon=True)
            self._threads[name] = thread
            thread.start()
            return thread

    def watch(self, name: str, plan: dict[str, Any], digest: str) -> dict[str, Any]:
        thread = self.arm(name, plan, digest)
        try:
            thread.join(timeout=max(0, plan["deadline_ms"] / 1000 - time.time()))
            if thread.is_alive():
                raise WorkflowError("review_expired; check workflow history before retrying")
            if name not in self.results:
                raise WorkflowError("event source unavailable or disconnected before trigger")
            return self.results[name]
        finally:
            self.stop_watchers()

    def stop_watchers(self) -> None:
        self._stop.set()
        with self._lock:
            processes = tuple(self._processes)
            threads = tuple(self._threads.values())
        for proc in processes:
            proc.terminate()
        for thread in threads:
            if thread is not threading.current_thread():
                thread.join(timeout=2)

    def _dispatch(self, name: str, plan: dict[str, Any], digest: str) -> None:
        with self._lock:
            if self._stop.is_set() or name in self._fired:
                return
            self._fired.add(name)
        try:
            self.results[name] = self.fire(name, digest, plan=plan)
        except (WorkflowError, PermissionError, OSError, sqlite3.Error) as exc:
            self.results[name] = {"ok": False, "status": "blocked", "error": str(exc)}

    def _watch_loop(self, name: str, trigger: dict[str, Any], plan: dict[str, Any], digest: str) -> None:
        kind = trigger["kind"]
        if kind == "after":
            if not self._stop.wait(trigger["seconds"]):
                self._dispatch(name, plan, digest)
        elif kind == "at":
            if not self._stop.wait(max(0.0, trigger["unix"] - time.time())):
                self._dispatch(name, plan, digest)
        elif kind == "path":
            target = Path(trigger["path"])
            try:
                last = target.stat().st_mtime_ns if target.exists() else None
            except OSError:
                last = None
            while not self._stop.wait(1):
                try:
                    current = target.stat().st_mtime_ns if target.exists() else None
                except OSError:
                    current = None
                if current != last:
                    self._dispatch(name, plan, digest)
                    return
                last = current
        elif kind == "battery_below":
            below = False
            while not self._stop.wait(10):
                pct = self._read_battery_percent()
                if pct is not None and pct <= trigger["percent"] and not below:
                    self._dispatch(name, plan, digest)
                    return
                below = pct is not None and pct <= trigger["percent"]
        elif kind == "process_exit":
            while not self._stop.wait(1):
                if not Path(f"/proc/{trigger['pid']}").exists():
                    self._dispatch(name, plan, digest)
                    return
        elif kind == "window":
            sock_path = hypr_native.hypr_socket_path(".socket2.sock")
            if sock_path is None:
                return
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                    conn.settimeout(1)
                    conn.connect(str(sock_path))
                    buf = b""
                    while not self._stop.is_set():
                        try:
                            chunk = conn.recv(4096)
                        except TimeoutError:
                            continue
                        if not chunk:
                            return
                        buf += chunk
                        while b"\n" in buf:
                            line, buf = buf.split(b"\n", 1)
                            parts = line.decode(errors="replace").split(",")
                            if line.startswith(b"openwindow>>") and len(parts) >= 3 and parts[2] == trigger["class"]:
                                self._dispatch(name, plan, digest)
                                return
            except OSError as exc:
                log.debug("window trigger %s socket ended: %s", name, exc)
        else:
            cmd = {
                "usb": ["udevadm", "monitor", "--udev", "--subsystem-match=usb/usb_device"],
                "network": ["nmcli", "monitor"],
                "service_failure": ["journalctl", "--user", "--follow", "-n0", "-o", "json",
                                    "-u", trigger["unit"]],
            }[kind]
            if not shutil.which(cmd[0]):
                return
            with self._lock:
                if self._stop.is_set():
                    return
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                self._processes.add(proc)
            try:
                assert proc.stdout is not None
                for event_line in proc.stdout:
                    if self._stop.is_set():
                        return
                    if kind == "usb" and " add " not in event_line:
                        continue
                    if kind == "network" and not event_line.strip():
                        continue
                    if kind == "service_failure" and "failed" not in event_line.lower():
                        continue
                    self._dispatch(name, plan, digest)
                    return
            finally:
                with self._lock:
                    self._processes.discard(proc)
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

    @staticmethod
    def _read_battery_percent() -> int | None:
        root = Path("/sys/class/power_supply")
        if not root.is_dir():
            return None
        for entry in sorted(root.iterdir()):
            try:
                if (entry / "type").read_text().strip().lower() == "battery":
                    return int((entry / "capacity").read_text().strip())
            except (OSError, ValueError):
                continue
        return None
