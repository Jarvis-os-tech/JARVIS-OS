"""Tests for S3 resource isolation, bounded workers, background shutdown, and recovery."""
from __future__ import annotations

import asyncio
import threading
import time

import pytest

from kernel.background_tasks import (
    MAX_PROGRESS_LENGTH,
    BackgroundTaskManager,
)
from kernel.workers import (
    BoundedWorker,
    WorkerBusyError,
    WorkerClosedError,
    WorkerShutdownError,
)
from voice.recovery import ConnectionRecovery


@pytest.mark.asyncio
async def test_worker_busy_error_enforces_capacity():
    worker = BoundedWorker("busy-test", capacity=2)
    started = threading.Event()
    release = threading.Event()

    def block():
        started.set()
        release.wait(timeout=5.0)
        return "done"

    t1 = asyncio.create_task(worker.run(block))
    await asyncio.to_thread(started.wait, 2.0)
    t2 = asyncio.create_task(worker.run(lambda: "queued"))
    await asyncio.sleep(0.01)

    with pytest.raises(WorkerBusyError):
        await worker.run(lambda: "rejected")

    release.set()
    assert await t1 == "done"
    assert await t2 == "queued"
    await worker.close(timeout=2.0)


@pytest.mark.asyncio
async def test_worker_closed_error_after_close():
    worker = BoundedWorker("closed-test", capacity=2)
    ran = []
    await worker.close(finalizer=lambda: ran.append("finalized"), timeout=2.0)
    assert ran == ["finalized"]

    with pytest.raises(WorkerClosedError):
        await worker.run(lambda: "nope")


@pytest.mark.asyncio
async def test_worker_per_job_timeout_and_slot_retention():
    worker = BoundedWorker("timeout-test", capacity=1)
    started = threading.Event()
    release = threading.Event()

    def slow():
        started.set()
        release.wait(timeout=5.0)
        return "late"

    t1 = asyncio.create_task(worker.run(slow, timeout=0.05))
    await asyncio.to_thread(started.wait, 2.0)
    with pytest.raises(TimeoutError, match="timed out"):
        await t1

    # Running callable retains its slot until it actually returns.
    with pytest.raises(WorkerBusyError):
        await worker.run(lambda: "queued-behind-hung", timeout=0.1)

    release.set()
    await worker.close(timeout=2.0)


@pytest.mark.asyncio
async def test_worker_timeout_preserves_job_timeout_error_and_fast_completion():
    worker = BoundedWorker("fast-timeout", capacity=2)

    def raise_own_timeout():
        raise TimeoutError("upstream deadline")

    assert await worker.run(lambda: 42, timeout=1.0) == 42
    with pytest.raises(TimeoutError, match="upstream deadline"):
        await worker.run(raise_own_timeout, timeout=1.0)
    await worker.close(timeout=2.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_timeout", [
    -0.1, -10, 10**400, float("nan"), float("inf"), float("-inf"), True, False, "1", "", [],
])
async def test_worker_rejects_invalid_timeout_in_run_and_close(bad_timeout):
    worker = BoundedWorker("invalid-timeout", capacity=1)
    ran = threading.Event()
    with pytest.raises(ValueError, match="timeout"):
        await worker.run(ran.set, timeout=bad_timeout)
    with pytest.raises(ValueError, match="timeout"):
        await worker.close(finalizer=ran.set, timeout=bad_timeout)
    # Invalid close timeout must not have poisoned/closed the worker.
    assert await worker.run(lambda: "still-open", timeout=1.0) == "still-open"
    await worker.close(timeout=2.0)
    assert not ran.is_set()


@pytest.mark.asyncio
async def test_idle_worker_never_starts_a_zero_budget_action():
    worker = BoundedWorker("expired")
    ran = threading.Event()
    with pytest.raises(TimeoutError):
        await worker.run(ran.set, timeout=0)
    with pytest.raises(ValueError, match="timeout"):
        await worker.close(timeout=None)
    assert await worker.run(lambda: 42, timeout=None) == 42
    await worker.close()
    assert not ran.is_set()


@pytest.mark.asyncio
async def test_worker_timeout_zero_cancels_queued_job():
    worker = BoundedWorker("zero-timeout", capacity=2)
    started = threading.Event()
    release = threading.Event()
    queued_ran = threading.Event()

    def blocker():
        started.set()
        release.wait(timeout=5.0)

    t1 = asyncio.create_task(worker.run(blocker))
    await asyncio.to_thread(started.wait, 2.0)
    with pytest.raises(TimeoutError):
        await worker.run(queued_ran.set, timeout=0)

    release.set()
    await t1
    await worker.close(timeout=2.0)
    assert not queued_ran.is_set()


@pytest.mark.asyncio
async def test_worker_cancellation_propagates_to_queued_job():
    worker = BoundedWorker("cancel-test", capacity=2)
    started = threading.Event()
    release = threading.Event()
    queued_ran = threading.Event()

    def blocker():
        started.set()
        release.wait(timeout=5.0)

    t1 = asyncio.create_task(worker.run(blocker))
    await asyncio.to_thread(started.wait, 2.0)

    t2 = asyncio.create_task(worker.run(queued_ran.set))
    await asyncio.sleep(0.02)
    t2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t2

    release.set()
    await t1
    await worker.close(timeout=2.0)
    assert not queued_ran.is_set()


@pytest.mark.asyncio
async def test_hung_worker_close_raises_shutdown_error_and_resumes():
    worker = BoundedWorker("hung-close", capacity=1)
    started = threading.Event()
    release = threading.Event()

    def hung():
        started.set()
        release.wait(timeout=5.0)

    t1 = asyncio.create_task(worker.run(hung))
    await asyncio.to_thread(started.wait, 2.0)

    with pytest.raises(WorkerShutdownError):
        await worker.close(timeout=0.05)

    with pytest.raises(WorkerClosedError):
        await worker.run(lambda: "rejected-while-closing")

    release.set()
    await worker.close(timeout=2.0)
    await asyncio.gather(t1, return_exceptions=True)


def test_worker_close_finish_join_tolerates_closed_loop():
    """finish_join must not crash its daemon thread if the event loop closes first."""
    release = threading.Event()
    started = threading.Event()
    errors: list[BaseException] = []
    orig_excepthook = threading.excepthook

    def capture_hook(args):
        errors.append(args.exc_value)

    threading.excepthook = capture_hook
    try:
        loop = asyncio.new_event_loop()
        worker = BoundedWorker("closed-loop", capacity=1)

        async def scenario():
            def block():
                started.set()
                release.wait(timeout=5.0)

            waiter = asyncio.create_task(worker.run(block))
            await asyncio.to_thread(started.wait, 2.0)
            with pytest.raises(WorkerShutdownError):
                await worker.close(timeout=0.05)
            # Leave the thread running, not an abandoned task on the closed loop.
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter

        loop.run_until_complete(scenario())
        loop.close()
        release.set()
        # Wait briefly for the daemon shutdown thread to hit call_soon_threadsafe.
        time.sleep(0.1)
        assert not errors
    finally:
        release.set()
        threading.excepthook = orig_excepthook


@pytest.mark.asyncio
async def test_background_active_concurrency_cap_separate_from_notices(monkeypatch):
    monkeypatch.setattr("kernel.background_tasks.MAX_PENDING_NOTICES", 10)
    monkeypatch.setattr("kernel.background_tasks.MAX_ACTIVE_TASKS", 2)
    manager = BackgroundTaskManager()
    gate = asyncio.Event()

    async def wait_job():
        await gate.wait()
        return "ok"

    t1 = manager.submit("one", "First", wait_job)
    t2 = manager.submit("two", "Second", wait_job)
    assert not manager.can_detach()
    with pytest.raises(RuntimeError, match="active task limit"):
        manager.submit("three", "Third", wait_job)

    raw = asyncio.create_task(wait_job())
    with pytest.raises(RuntimeError, match="active task limit"):
        manager.register_in_flight("four", {}, raw)
    raw.cancel()
    await asyncio.gather(raw, return_exceptions=True)

    gate.set()
    await asyncio.gather(t1._asyncio_task, t2._asyncio_task)
    assert manager.can_detach()
    await manager.shutdown(timeout=2.0)


@pytest.mark.asyncio
async def test_background_shutdown_cancels_waits_and_persists_notices(tmp_path):
    notice_path = tmp_path / "notices.sqlite3"
    manager = BackgroundTaskManager(notice_path=notice_path)

    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def cancellable():
        started.set()
        try:
            await asyncio.sleep(10.0)
        finally:
            cleaned.set()

    task = manager.submit("cancellable", "Long job", cancellable)
    await asyncio.wait_for(started.wait(), timeout=2.0)

    leftover = await manager.shutdown(timeout=2.0)
    assert leftover == []
    assert cleaned.is_set()
    assert task.status == "cancelled"

    with pytest.raises(RuntimeError, match="closed"):
        manager.submit("after", "Too late", cancellable)

    reopened = BackgroundTaskManager(notice_path=notice_path)
    try:
        events = reopened.events()
        assert len(events) == 1
        assert events[0]["task_id"] == task.id
        assert "cancelled" in events[0]["text"]
    finally:
        reopened.close()


@pytest.mark.asyncio
async def test_background_shutdown_deadline_and_closed_notice_guard():
    manager = BackgroundTaskManager()
    started = asyncio.Event()
    release = asyncio.Event()

    async def stubborn():
        started.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            await release.wait()
            raise

    task = manager.submit("stubborn", "Ignores cancel", stubborn)
    await asyncio.wait_for(started.wait(), timeout=2.0)

    t0 = time.monotonic()
    leftover = await manager.shutdown(timeout=0.05)
    elapsed = time.monotonic() - t0
    assert task.id in leftover
    assert elapsed < 1.0

    # Allowing the stubborn task to exit after _notices closed must not raise ProgrammingError.
    release.set()
    await asyncio.gather(task._asyncio_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_background_shutdown_flushes_already_done_adopted_task_notice(tmp_path):
    notice_path = tmp_path / "notices.sqlite3"
    manager = BackgroundTaskManager(notice_path=notice_path)

    async def quick_done():
        return {"ok": True, "output": "done"}

    raw = asyncio.create_task(quick_done())
    await raw
    task = manager.register_in_flight("adopted", {}, raw)

    # Shut down immediately without yielding first; done_callback must flush before _notices closes.
    leftover = await manager.shutdown(timeout=1.0)
    assert leftover == []
    assert task.status == "completed"

    reopened = BackgroundTaskManager(notice_path=notice_path)
    try:
        events = reopened.events()
        assert len(events) == 1
        assert events[0]["task_id"] == task.id
        assert "completed" in events[0]["text"]
    finally:
        reopened.close()


@pytest.mark.asyncio
async def test_background_per_task_timeout_and_invalid_timeout():
    manager = BackgroundTaskManager()

    with pytest.raises(ValueError, match="timeout"):
        manager.submit("bad", "Bad timeout", asyncio.sleep, 0, timeout=-1.0)
    with pytest.raises(ValueError, match="timeout"):
        manager.submit("huge", "Overflow timeout", asyncio.sleep, 0, timeout=10**400)
    with pytest.raises(ValueError, match="timeout"):
        await manager.shutdown(timeout=float("nan"))

    task = manager.submit("slow", "Too slow", asyncio.sleep, 5.0, timeout=0.05)
    await task._asyncio_task
    assert task.status == "failed"
    assert "Timed out" in (task.error or "")
    await manager.shutdown(timeout=2.0)


@pytest.mark.asyncio
async def test_background_elapsed_seconds_uses_monotonic_under_clock_jump(monkeypatch):
    mono_now = {"val": 100.0}
    wall_now = {"val": 2_000_000_000.0}

    monkeypatch.setattr("kernel.background_tasks.time.monotonic", lambda: mono_now["val"])
    monkeypatch.setattr("kernel.background_tasks.time.time", lambda: wall_now["val"])

    manager = BackgroundTaskManager()
    gate = asyncio.Event()
    started = asyncio.Event()

    async def gated():
        started.set()
        await gate.wait()
        return "ok"

    task = manager.submit("clock-jump", "Clock skew test", gated)
    await asyncio.wait_for(started.wait(), timeout=2.0)

    # Jump wall clock backwards by 500M seconds while monotonic advances by 2.5s.
    wall_now["val"] = 1_500_000_000.0
    mono_now["val"] = 102.5
    assert task.elapsed_seconds == pytest.approx(2.5)

    # Advance monotonic to +5.0s on completion while wall clock stays jumped back.
    mono_now["val"] = 105.0
    gate.set()
    await task._asyncio_task

    assert task.elapsed_seconds == pytest.approx(5.0)
    # Persisted timestamps still reflect UTC wall-clock values.
    assert task.started_at == pytest.approx(2_000_000_000.0)
    assert task.completed_at == pytest.approx(1_500_000_000.0)
    await manager.shutdown(timeout=2.0)


@pytest.mark.asyncio
async def test_background_progress_truncated_to_500_chars():
    manager = BackgroundTaskManager()
    gate = asyncio.Event()

    async def wait_job():
        await gate.wait()

    task = manager.submit("progress", "Long progress", wait_job)
    assert manager.update_progress(task.id, "x" * 1200)
    assert len(task.progress) == MAX_PROGRESS_LENGTH == 500
    gate.set()
    await task._asyncio_task
    await manager.shutdown(timeout=2.0)


def test_bounded_provider_outage_recovery_transitions_to_offline_probing():
    recovery = ConnectionRecovery(retry_budget=3)
    decisions = [recovery.decide(ConnectionError("network down")) for _ in range(8)]
    assert [d.delay for d in decisions[:3]] == [1.0, 2.0, 4.0]
    assert all(not d.degraded and not d.fatal for d in decisions[:3])
    assert all(d.degraded and not d.fatal and d.delay == recovery.offline_probe_delay for d in decisions[3:])
    assert recovery.degraded is True
