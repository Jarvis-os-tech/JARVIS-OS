"""Persistence, crash recovery, migration, and clock-skew stability tests (S2)."""
from __future__ import annotations

import asyncio
import errno
import fcntl
import json
import os
import sqlite3
import time
from unittest.mock import AsyncMock

import pytest

from contracts import phase1_contracts as contracts
from harness import durable_hermes as dh
from harness.durable_hermes import DurableHermes, GoalWorker
from harness.task_agents import TaskAgents
from kernel.proactive.ledger import (
    CURRENT_SCHEMA_VERSION,
    ActivityLedger,
    ActivityStatus,
)


class _Supervisor:
    def __init__(self, fail: Exception | None = None):
        self.calls: list[str] = []
        self.fail = fail

    def start(self, root, job):
        self.calls.append(job["id"])
        if self.fail is not None:
            raise self.fail


class _Bridge:
    def __init__(self):
        self.sessions = 0
        self.submits: list[tuple[str, str, str]] = []
        self.value: dict = {"status": "started"}
        self.cancelled: list[str] = []
        self.closed = False
        self.admit_error: Exception | None = None
        self.receipt_error: Exception | None = None
        self.cancel_ack = True

    async def create_session(self, **kw):
        self.sessions += 1
        return "native-owned"

    async def admit(self, session_id, prompt, submission_id):
        self.submits.append((session_id, prompt, submission_id))
        if self.admit_error is not None:
            raise self.admit_error
        return {"admission_id": "admission-one", "status": "started"}

    async def receipt(self, *args):
        if self.receipt_error is not None:
            raise self.receipt_error
        return self.value

    async def cancel_admission(self, *args):
        return {"status": "started", "execution_generation": 1}

    async def cancel(self, session, **kwargs):
        self.cancelled.append(session)
        return {"acknowledged": self.cancel_ack}

    async def close(self):
        self.closed = True


# ---------------------------------------------------------------------------
# TaskAgents / DurableHermes durability & fsync
# ---------------------------------------------------------------------------


def test_task_agents_save_fsyncs_parent_dir_after_replace(tmp_path, monkeypatch):
    bridge = _Bridge()
    agents = TaskAgents(tmp_path, bridge=bridge)
    events: list[str] = []
    real_replace = os.replace
    real_fsync = os.fsync
    real_open = os.open

    def spy_replace(src, dst):
        events.append("replace")
        return real_replace(src, dst)

    dir_fds: set[int] = set()

    def spy_open(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if os.fstat(fd).st_ino == tmp_path.stat().st_ino:
            dir_fds.add(fd)
        return fd

    def spy_fsync(fd):
        if fd in dir_fds:
            events.append("dir_fsync")
        else:
            events.append("file_fsync")
        return real_fsync(fd)

    monkeypatch.setattr(os, "replace", spy_replace)
    monkeypatch.setattr(os, "open", spy_open)
    monkeypatch.setattr(os, "fsync", spy_fsync)

    job = {
        "id": "task-111111111111",
        "kind": "task_agent",
        "state": "queued",
        "created_at": time.time(),
    }
    agents._save(job)
    assert events == ["file_fsync", "replace", "dir_fsync"]
    saved = json.loads((tmp_path / "task-111111111111.json").read_text())
    assert saved["id"] == job["id"]


def test_crash_before_and_after_commit_preserves_state_without_replay(tmp_path, monkeypatch):
    bridge = _Bridge()
    supervisor = _Supervisor()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=supervisor)
    job = client.start("Keep state safe", request_key="commit-key")
    # Simulate crash BEFORE commit: partial temp file left next to committed journal.
    (tmp_path / ".task-deadbeef").write_text('{"truncated":')

    # Reopen: committed record intact, partial temp file ignored.
    reopened = DurableHermes(tmp_path, bridge=bridge, supervisor=supervisor)
    assert reopened.status(job["id"])["state"] == "queued"
    assert reopened.warnings == []
    assert reopened.start("Keep state safe", request_key="commit-key")["id"] == job["id"]
    assert len(supervisor.calls) == 1

    # Advance to running (commit admission), then simulate crash AFTER commit.
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)
    assert not asyncio.run(worker.step())
    assert len(bridge.submits) == 1

    reopened2 = DurableHermes(tmp_path, bridge=bridge, supervisor=supervisor)
    worker2 = GoalWorker(tmp_path, job["id"], bridge=bridge)
    assert reopened2.status(job["id"])["admission_id"] == "admission-one"
    assert not asyncio.run(worker2.step())
    # Must NOT replay admission after commit.
    assert len(bridge.submits) == 1


def test_start_supervisor_failure_marks_unknown_and_never_relaunches(tmp_path):
    bridge = _Bridge()
    supervisor = _Supervisor(fail=RuntimeError("systemd lost reply"))
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=supervisor)
    job = client.start("Launch once", request_key="launch-once")
    assert job["state"] == "interrupted"
    assert job["execution"] == "unknown"
    assert job["reconciliation_required"] is True
    assert job["launch_error"] == "RuntimeError"
    assert len(supervisor.calls) == 1

    # Retrying with the same request_key must NOT relaunch.
    again = client.start("Launch once", request_key="launch-once")
    assert again["id"] == job["id"]
    assert again["reconciliation_required"] is True
    assert len(supervisor.calls) == 1


@pytest.mark.parametrize("watcher_update", [
    {"state": "completed", "execution": "verified", "verified": True, "output": "real result"},
    {"state": "running", "execution": "native_running", "session_id": "native-owned", "admission_id": "adm-live"},
])
def test_start_supervisor_failure_does_not_clobber_claimed_watcher_state(tmp_path, watcher_update):
    class _LaunchingThenFailingSupervisor:
        def start(self, root, job):
            path = root / f"{job['id']}.json"
            data = json.loads(path.read_text())
            data.update(watcher_update)
            path.write_text(json.dumps(data))
            raise TimeoutError("lost reply after launch")

    client = DurableHermes(tmp_path, bridge=_Bridge(), supervisor=_LaunchingThenFailingSupervisor())
    job = client.start("Run already claimed", request_key="claimed-after-launch")
    assert job["state"] == watcher_update["state"]
    assert job["execution"] == watcher_update["execution"]
    assert job.get("reconciliation_required") is not True
    assert job["launch_error"] == "TimeoutError"
    if "output" in watcher_update:
        assert job["output"] == "real result"
    if "admission_id" in watcher_update:
        assert job["admission_id"] == "adm-live"


def test_start_supervisor_failure_on_continuation_marks_unknown(tmp_path):
    class _SucceedThenFailSupervisor:
        def __init__(self):
            self.calls = 0

        def start(self, root, job):
            self.calls += 1
            if self.calls > 1:
                raise RuntimeError("systemd unavailable for continuation")

    bridge = _Bridge()
    bridge._owned = lambda sid: None
    supervisor = _SucceedThenFailSupervisor()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=supervisor)
    first = client.start("First goal", request_key="cont-first")
    worker = GoalWorker(tmp_path, first["id"], bridge=bridge)
    assert not asyncio.run(worker.step())
    bridge.value = {"status": "terminal", "outcome": "completed", "result": {"final_response": "First done"}}
    assert asyncio.run(worker.step())
    client._recover()

    second = client.followup(first["id"], "Follow-up goal")
    assert second["session_id"] == "native-owned"
    assert second["state"] == "interrupted"
    assert second["execution"] == "unknown"
    assert second["reconciliation_required"] is True
    assert second["launch_error"] == "RuntimeError"


def test_load_receipts_does_not_block_on_fifo(tmp_path):
    fifo_path = tmp_path / "task-cccccccccccc.json"
    os.mkfifo(fifo_path)
    client = DurableHermes(tmp_path, bridge=_Bridge(), supervisor=_Supervisor())
    assert client.jobs == {}
    assert len(client.warnings) == 1


def test_restart_with_creating_session_marks_unknown_no_replay(tmp_path):
    bridge = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    job = client.start("Create session once", request_key="creating-key")
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)
    worker.update(execution="creating_session", session_id=None)

    restarted = GoalWorker(tmp_path, job["id"], bridge=bridge)
    assert asyncio.run(restarted.step())
    state = restarted.load()
    assert state["state"] == "interrupted"
    assert state["execution"] == "unknown"
    assert state["reconciliation_required"] is True
    assert bridge.sessions == 0
    assert bridge.submits == []


def test_restart_with_submission_inflight_preserves_idempotency_key(tmp_path):
    bridge = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    job = client.start("Admit safely", request_key="inflight-key")
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)
    worker.update(
        workspace=str(tmp_path),
        baseline={"status": "passed"},
        session_id="native-owned",
        admission_id=None,
        submission_inflight=True,
        pending_prompt="Exact saved prompt",
    )

    restarted = GoalWorker(tmp_path, job["id"], bridge=bridge)
    assert not asyncio.run(restarted.step())
    assert len(bridge.submits) == 1
    assert bridge.submits[0][1] == "Exact saved prompt"
    assert bridge.submits[0][2] == job["submission_id"]
    assert restarted.load()["submission_inflight"] is False
    assert restarted.load()["admission_id"] == "admission-one"


@pytest.mark.asyncio
async def test_stuck_handoff_pending_blocks_submit_and_clears_on_safe_abort(tmp_path, monkeypatch):
    bridge = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    job = client.start("Handoff safety", request_key="handoff-key")
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)
    worker.update(
        workspace=str(tmp_path),
        baseline={"status": "passed"},
        session_id="native-owned",
        admission_id=None,
        handoff_pending=True,
    )

    # While handoff_pending is stuck, step() must NOT submit a new admission.
    assert not await worker.step()
    assert bridge.submits == []

    # Unsafe abort (native cancel unconfirmed, no admission_id) keeps handoff_pending=True.
    bridge.cancel_ack = False
    with pytest.raises(ValueError, match="unconfirmed"):
        await client.handoff(job["id"], "jarvis", 1)
    assert client.status(job["id"])["handoff_pending"] is True

    # Safe abort (admission_id already exists, child cancel fails) clears handoff_pending=False.
    worker.update(admission_id="admission-one", state="running", execution="native_running")
    bridge.cancel_ack = True
    monkeypatch.setattr(GoalWorker, "cancel_children", AsyncMock(return_value=False))
    with pytest.raises(ValueError, match="Owned worker stop"):
        await client.handoff(job["id"], "jarvis", 1)
    assert client.status(job["id"])["handoff_pending"] is False
    assert client.status(job["id"])["owner_generation"] == 1


@pytest.mark.asyncio
async def test_goal_worker_bounded_retry_backoff_and_exhaustion(tmp_path, monkeypatch):
    bridge = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    job = client.start("Transient failures", request_key="retry-key")
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)
    worker.MAX_TRANSIENT_RETRIES = 3

    sleeps: list[float] = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    calls = 0

    async def flaky_step():
        nonlocal calls
        calls += 1
        # ConnectionResetError is an OSError subclass, NOT a persistence error.
        raise ConnectionResetError(errno.ECONNRESET, "peer reset")

    monkeypatch.setattr(worker, "step", flaky_step)
    monkeypatch.setattr(dh.asyncio, "sleep", fake_sleep)

    await worker.run()
    assert calls == 3
    assert sleeps == [2.0, 4.0]
    state = worker.load()
    assert state["state"] == "interrupted"
    assert state["execution"] == "unknown"
    assert state["reconciliation_required"] is True
    assert state["retry_count"] == 3
    assert state["last_error"] == "ConnectionResetError"
    assert bridge.closed is True


@pytest.mark.asyncio
async def test_goal_worker_enospc_and_eacces_never_crash_unhandled(tmp_path, monkeypatch):
    bridge = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    job = client.start("Storage full", request_key="enospc-key")
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)

    async def enospc_step():
        raise OSError(errno.ENOSPC, "No space left on device")

    def eacces_update(**_):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(worker, "step", enospc_step)
    monkeypatch.setattr(worker, "update", eacces_update)

    # Must return cleanly without raising ENOSPC or EACCES.
    await worker.run()
    assert bridge.closed is True

    # Also test lock file open failure (unwritable root).
    bridge2 = _Bridge()
    worker2 = GoalWorker(tmp_path, job["id"], bridge=bridge2)

    def fail_open(*args, **kwargs):
        raise PermissionError(errno.EACCES, "read-only root")

    monkeypatch.setattr(os, "open", fail_open)
    await worker2.run()
    assert bridge2.closed is True


@pytest.mark.asyncio
async def test_duplicate_worker_exits_cleanly_on_nonblocking_flock(tmp_path, monkeypatch):
    bridge1 = _Bridge()
    bridge2 = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge1, supervisor=_Supervisor())
    job = client.start("Single worker", request_key="single-worker")
    lock_path = tmp_path / (job["id"] + ".worker.lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        worker2 = GoalWorker(tmp_path, job["id"], bridge=bridge2)
        step_mock = AsyncMock(return_value=True)
        monkeypatch.setattr(worker2, "step", step_mock)
        # Must exit immediately without blocking.
        await asyncio.wait_for(worker2.run(), timeout=1.0)
        step_mock.assert_not_awaited()
        assert bridge2.closed is True
    finally:
        os.close(fd)


def test_load_receipts_rejects_symlinks_and_dedupes_warnings(tmp_path):
    bridge = _Bridge()
    target = tmp_path / "outside.json"
    target.write_text('{"id":"task-aaaaaaaaaaaa","kind":"task_agent","state":"queued"}')
    link = tmp_path / "task-aaaaaaaaaaaa.json"
    link.symlink_to(target)
    bad = tmp_path / "task-bbbbbbbbbbbb.json"
    bad.write_text("{not valid json")

    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    assert client.jobs == {}
    assert len(client.warnings) == 1
    client._recover()
    client._recover()
    assert len(client.warnings) == 1

    # Remove bad receipts and verify warnings clear cleanly.
    link.unlink()
    bad.unlink()
    client._recover()
    assert client.warnings == []


@pytest.mark.asyncio
async def test_corrupt_delegations_db_fails_closed(tmp_path, monkeypatch):
    workers_root = tmp_path / "workers"
    workers_root.mkdir()
    (workers_root / "delegations.sqlite3").write_bytes(b"not a sqlite database")
    monkeypatch.setattr(dh, "locations", lambda: {"workers_root": workers_root, "project_root": tmp_path})

    bridge = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    job = client.start("Check children", request_key="children-fail-closed")
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)
    await worker.step()

    children = worker.children(worker.load())
    assert len(children) == 1
    assert children[0]["execution"] == "unknown"
    assert children[0]["registry_unavailable"] is True
    assert await worker.cancel_children(worker.load()) is False

    bridge.value = {"status": "terminal", "outcome": "completed", "result": {"final_response": "All done"}}
    assert await worker.step()
    result = worker.load()
    assert result["state"] == "interrupted"
    assert result["execution"] == "unknown"
    assert result["reconciliation_required"] is True
    # Must NOT have submitted a bogus review continuation prompt.
    assert len(bridge.submits) == 1


@pytest.mark.asyncio
async def test_clock_skew_monotonic_deadline_resilience(tmp_path, monkeypatch):
    base_wall = 1_700_000_000.0
    base_mono = 100.0
    clock = {"wall": base_wall, "mono": base_mono}
    monkeypatch.setattr(dh.time, "time", lambda: clock["wall"])
    monkeypatch.setattr(dh.time, "monotonic", lambda: clock["mono"])

    bridge = _Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=_Supervisor())
    job = client.start("Clock resilient", timeout_seconds=60, request_key="clock-skew")
    worker = GoalWorker(tmp_path, job["id"], bridge=bridge)

    # Forward wall-clock jump (+10,000s) must NOT expire active goal.
    clock["wall"] = base_wall + 10_000.0
    clock["mono"] = base_mono + 5.0
    assert worker._deadline_expired(worker.load()) is False
    assert not await worker.step()
    assert worker.load()["state"] == "running"

    # Backward wall-clock jump (-10,000s) must NOT stretch monotonic deadline.
    clock["wall"] = base_wall - 10_000.0
    clock["mono"] = base_mono + 61.0
    assert worker._deadline_expired(worker.load()) is True
    assert await worker.step()
    assert worker.load()["state"] == "cancelled"

    # Restart after backward wall-clock jump clamps remaining time to timeout_seconds.
    clock["wall"] = base_wall
    clock["mono"] = base_mono
    job2 = client.start("Restart clamp", timeout_seconds=30, request_key="clock-clamp")
    clock["wall"] = base_wall - 5_000.0
    restarted = GoalWorker(tmp_path, job2["id"], bridge=bridge)
    assert restarted._remaining_deadline(restarted.load()) == pytest.approx(30.0)


# ---------------------------------------------------------------------------
# ActivityLedger migrations, pragmas, FK, optimistic concurrency, pagination
# ---------------------------------------------------------------------------


def test_ledger_pragmas_fk_and_wal_permissions(tmp_path):
    db_path = tmp_path / "ledger.db"
    ledger = ActivityLedger(db_path)
    act = ledger.append("task", "Check pragmas", status=ActivityStatus.PLANNED)
    ledger.save_execution(act.id, {"ok": True})

    with ledger._session() as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        # SQLite synchronous FULL == 2
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION

    # Sidecar files (-wal / -shm) must be secured AFTER WAL mode creation.
    for suffix in ("", "-wal", "-shm"):
        p = tmp_path / f"ledger.db{suffix}"
        if p.exists():
            assert p.stat().st_mode & 0o777 == 0o600

    # FK constraint must reject unknown activity_id.
    with pytest.raises(sqlite3.IntegrityError):
        ledger.save_execution("does-not-exist", {"bad": True})


def test_ledger_versioned_migration_and_rollback_guard(tmp_path):
    # 1. Legacy v0 DB (no 'unverified' CHECK, no FK on proactive_execution) migrates cleanly.
    legacy = tmp_path / "legacy.db"
    with sqlite3.connect(legacy) as conn:
        conn.execute("""CREATE TABLE proactive_activity (
            id TEXT PRIMARY KEY,
            event_id TEXT,
            kind TEXT NOT NULL,
            summary TEXT NOT NULL,
            details TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('observed','planned','running','interrupted','succeeded','failed','cancelled')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        conn.execute("""CREATE TABLE proactive_execution (
            activity_id TEXT PRIMARY KEY,
            record TEXT NOT NULL
        )""")
        conn.execute(
            "INSERT INTO proactive_activity VALUES (?,?,?,?,?,?,?,?)",
            ("a1", None, "plan", "Legacy item", "{}", "running", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
        )
        conn.execute("INSERT INTO proactive_execution VALUES (?, ?)", ("a1", '{"step":1}'))
        conn.commit()

    ledger = ActivityLedger(legacy)
    assert ledger.get("a1").status == ActivityStatus.RUNNING
    assert ledger.execution("a1") == {"step": 1}
    assert ledger.transition("a1", ActivityStatus.UNVERIFIED).status == ActivityStatus.UNVERIFIED
    with sqlite3.connect(legacy) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        exec_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='proactive_execution'").fetchone()[0]
        assert "FOREIGN KEY" in exec_sql.upper()

    # 2. Legacy v0 DB with orphaned execution row fails closed and rolls back.
    orphan_db = tmp_path / "orphan.db"
    with sqlite3.connect(orphan_db) as conn:
        conn.execute("""CREATE TABLE proactive_activity (
            id TEXT PRIMARY KEY, event_id TEXT, kind TEXT NOT NULL, summary TEXT NOT NULL,
            details TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        conn.execute("CREATE TABLE proactive_execution (activity_id TEXT PRIMARY KEY, record TEXT NOT NULL)")
        conn.execute("INSERT INTO proactive_execution VALUES ('ghost', '{}')")
        conn.commit()

    with pytest.raises(RuntimeError, match="orphaned"):
        ActivityLedger(orphan_db)
    with sqlite3.connect(orphan_db) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("SELECT activity_id FROM proactive_execution").fetchone()[0] == "ghost"

    # 3. Newer schema version (user_version > CURRENT_SCHEMA_VERSION) is rejected fail-closed.
    future = tmp_path / "future.db"
    with sqlite3.connect(future) as conn:
        conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION + 1}")
        conn.commit()
    with pytest.raises(RuntimeError, match="unsupported activity ledger schema version"):
        ActivityLedger(future)


def test_ledger_optimistic_transition_and_failed_retry_guard(tmp_path):
    ledger = ActivityLedger(tmp_path / "opt.db")
    act = ledger.append("plan", "Optimistic check", status=ActivityStatus.PLANNED)

    with pytest.raises(ValueError, match="conflict"):
        ledger.transition(act.id, ActivityStatus.SUCCEEDED, expected_status=ActivityStatus.RUNNING)
    assert ledger.get(act.id).status == ActivityStatus.PLANNED

    running = ledger.transition(act.id, ActivityStatus.RUNNING, expected_status=ActivityStatus.PLANNED)
    assert running.status == ActivityStatus.RUNNING
    failed = ledger.transition(act.id, ActivityStatus.FAILED, expected_status=ActivityStatus.RUNNING)
    assert failed.status == ActivityStatus.FAILED

    # FAILED -> PLANNED must be rejected unless explicitly marked safe (allow_retry=True).
    with pytest.raises(ValueError, match="allow_retry"):
        ledger.transition(act.id, ActivityStatus.PLANNED)
    assert ledger.get(act.id).status == ActivityStatus.FAILED

    retried = ledger.transition(
        act.id,
        ActivityStatus.PLANNED,
        expected_status=ActivityStatus.FAILED,
        allow_retry=True,
    )
    assert retried.status == ActivityStatus.PLANNED


def test_ledger_list_pagination_tie_breaker(tmp_path):
    ledger = ActivityLedger(tmp_path / "page.db")
    same_ts = "2026-06-01T12:00:00.000000+00:00"
    with ledger._session() as conn:
        for aid in ("id-a", "id-b", "id-c", "id-d"):
            conn.execute(
                "INSERT INTO proactive_activity VALUES (?,?,?,?,?,?,?,?)",
                (aid, None, "note", aid, "{}", "observed", same_ts, same_ts),
            )

    page1 = ledger.list(limit=2)
    assert [row.id for row in page1] == ["id-d", "id-c"]

    last = page1[-1]
    page2 = ledger.list(limit=2, before=last.created_at, before_id=last.id)
    assert [row.id for row in page2] == ["id-b", "id-a"]

    with pytest.raises(ValueError, match="before_id requires before"):
        ledger.list(before_id="id-c")


# ---------------------------------------------------------------------------
# Contracts backward compatibility
# ---------------------------------------------------------------------------


def test_execution_outcome_optional_stability_fields_backward_compatible():
    base = {
        "intent_id": "i1",
        "approval_ref": None,
        "receipt": {"id": "r1"},
        "execution_state": "unknown",
        "verification_evidence": [],
        "unresolved_uncertainties": ["Effect unconfirmed"],
    }
    record = contracts.ExecutionOutcome(**base)
    assert set(record.to_dict()) == set(base)

    extended = {
        **base,
        "reconciliation_required": True,
        "retry_count": 3,
        "recorded_at": time.time(),
        "reason": "Transient gateway timeout exhausted retries",
        "correlation_id": "corr-123",
    }
    ext_record = contracts.ExecutionOutcome(**extended)
    assert ext_record.to_dict()["reconciliation_required"] is True
    assert ext_record.to_dict()["retry_count"] == 3
    contracts.validate_record("ExecutionOutcome", ext_record.to_dict())

    with pytest.raises(ValueError):
        contracts.ExecutionOutcome(**{**base, "retry_count": -1})
    with pytest.raises(ValueError):
        contracts.ExecutionOutcome(**{**base, "reconciliation_required": "yes"})
