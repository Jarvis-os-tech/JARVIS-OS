"""Unit tests for Unified Background Task Manager in JARVIS OS."""
import asyncio

import pytest

from kernel.background_tasks import (
    BackgroundTaskManager,
)


@pytest.fixture
def manager():
    return BackgroundTaskManager()


@pytest.mark.asyncio
async def test_submit_successful_task(manager):
    async def sample_work(x, y):
        await asyncio.sleep(0.05)
        return x + y

    task = manager.submit("math_addition", "Adding two numbers", sample_work, 5, 10)
    assert task.status in ("queued", "running")
    assert task.id.startswith("task-")
    assert task.name == "math_addition"
    assert task.description == "Adding two numbers"

    # Wait for completion
    await task._asyncio_task
    assert task.status == "completed"
    assert task.result == 15
    assert task.elapsed_seconds > 0.04

    # Check status and list
    status = manager.status(task.id)
    assert status["status"] == "completed"
    assert status["result"] == 15
    assert "summary" in status

    listed = manager.list_tasks()
    assert len(listed) == 1
    assert listed[0]["id"] == task.id


@pytest.mark.asyncio
async def test_submit_failing_task(manager):
    async def failing_work():
        await asyncio.sleep(0.02)
        raise ValueError("Simulated computation crash")

    task = manager.submit("crash_test", "Testing failure", failing_work)
    await task._asyncio_task

    assert task.status == "failed"
    assert "Simulated computation crash" in task.error

    events = manager.events()
    assert len(events) == 1
    assert events[0]["id"] == f"bg-task:{task.id}"
    assert "failed" in events[0]["text"]

    assert manager.acknowledge_event(events[0]["id"])
    assert len(manager.events()) == 0


@pytest.mark.asyncio
async def test_cancel_task(manager):
    async def infinite_work():
        while True:
            await asyncio.sleep(0.1)

    task = manager.submit("infinite", "Long task", infinite_work)
    await asyncio.sleep(0.02)
    assert task.status == "running"

    assert manager.cancel(task.id)
    assert task.status == "cancelled"

    events = manager.events()
    assert len(events) == 1
    assert "cancelled" in events[0]["text"]
    assert manager.acknowledge_event(events[0]['id'])
    await asyncio.gather(task._asyncio_task, return_exceptions=True)
    assert not manager.events()


@pytest.mark.asyncio
async def test_notices_survive_pruning_restart_and_backpressure(tmp_path, monkeypatch):
    monkeypatch.setattr('kernel.background_tasks.MAX_PENDING_NOTICES', 2)
    path = tmp_path / 'notices.sqlite3'
    manager = BackgroundTaskManager(max_retained=1, notice_path=path)
    first = manager.submit('one', 'private name', asyncio.sleep, 0, result='private result')
    second = manager.submit('two', 'another', asyncio.sleep, 0)
    with pytest.raises(RuntimeError, match='full'):
        manager.submit('three', 'not started', asyncio.sleep, 0)
    await asyncio.gather(first._asyncio_task, second._asyncio_task)
    assert manager.status(first.id) is None
    assert b'private' not in path.read_bytes()
    reopened = BackgroundTaskManager(notice_path=path)
    one, two = reopened.events()
    assert one['task_id'] == first.id and 'completed' in one['text']
    assert not reopened.can_detach()
    assert reopened.acknowledge_event(one['id']) and reopened.can_detach()
    assert not reopened.acknowledge_event(one['id'])
    assert BackgroundTaskManager(notice_path=path).events() == [two]


@pytest.mark.asyncio
async def test_adopt_in_flight_task(manager):
    async def running_tool():
        await asyncio.sleep(0.08)
        return {"ok": True, "output": "Done"}

    raw_task = asyncio.create_task(running_tool())
    task = manager.register_in_flight("test_tool", {"arg1": "val"}, raw_task, "Adopted tool test")
    assert task.detached is True
    assert task.status == "running"

    await raw_task
    # Allow done_callback to fire
    await asyncio.sleep(0.01)

    assert task.status == "completed"
    assert task.result == {"ok": True, "output": "Done"}
    assert len(manager.events()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("adopted", [False, True])
@pytest.mark.parametrize(("receipt", "expected"), [
    ('{"ok":true,"output":"ERROR: Permission denied"}', "failed"),
    ({"ok": True, "job": {"status": "running", "id": "child-job"}}, "pending"),
    ({"status": "dispatched", "verified": False}, "unverified"),
    (None, "unverified"),
])
async def test_tool_receipt_controls_status_and_notice(manager, adopted, receipt, expected):
    async def execute(name, arguments):
        return receipt

    if adopted:
        runner = asyncio.create_task(execute("tool", {}))
        task = manager.register_in_flight("tool", {}, runner)
    else:
        task = manager.submit_tool("tool", {}, execute)
    await task._asyncio_task

    status = manager.status(task.id)
    assert status["status"] == expected
    assert status["completed"] is False
    assert status["result"] == receipt
    notice, = manager.events()
    assert expected in notice["text"]
    assert "completed" not in notice["text"]
    if expected == "failed":
        assert "Permission denied" in notice["text"]
    assert not manager.active_tasks()
    assert not manager.cancel(task.id)


@pytest.mark.asyncio
async def test_active_summary_and_progress(manager):
    async def tracked_work(task_id):
        manager.update_progress(task_id, "Step 1: Downloading", 25.0)
        await asyncio.sleep(0.05)
        manager.update_progress(task_id, "Step 2: Processing", 75.0)
        await asyncio.sleep(0.05)

    # Create task with known id
    task = manager.submit("downloader", "Dataset Download", tracked_work, "temp")
    summary = manager.get_active_summary()
    assert "Dataset Download" in summary

    manager.update_progress(task.id, "Step 1: Downloading", 25.0)
    summary_with_prog = manager.get_active_summary()
    assert "Step 1: Downloading" in summary_with_prog

    await task._asyncio_task
    assert manager.get_active_summary() == ""
