"""Tests for safe filesystem operations, TaskRunner, and DesktopSkills integration.

Verifies:
1. Filesystem safety and bounds: make_directory, write_text, append_text,
   read_text, replace_text, inspect_path, search_files, search_file_content,
   copy_path, move_path, trash_path, delete_path, and critical path protection.
2. Step-by-step TaskRunner: validation, execution, ground-truth disk checks,
   retention limits, failure halting, and cancellation.
3. DesktopSkills integration: list_files (filesystem.list), read_file (filesystem.read),
   search_files (filesystem.search), search_file_content (filesystem.grep), and
   start_task/task_status.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

import filesystem as fs
import task_runner
from filesystem import (
    FileOperationError,
    append_text,
    copy_path,
    delete_path,
    inspect_path,
    make_directory,
    move_path,
    read_text,
    replace_text,
    search_file_content,
    search_files,
    trash_path,
    write_text,
)
from filesystem.task_runner import TaskPlanError, TaskRunner
from skills.skills import DesktopSkills

# =====================================================================
# 1. Direct Filesystem Tests
# =====================================================================

def test_make_directory(tmp_path: Path):
    target = tmp_path / "sub" / "deep_dir"
    res = make_directory(str(target))
    assert res["status"] == "created"
    assert res["verified"] is True
    assert target.is_dir()

    # Idempotent
    res2 = make_directory(str(target))
    assert res2["status"] == "created"
    assert res2["verified"] is True


def test_write_and_read_text(tmp_path: Path):
    file_path = tmp_path / "test.txt"
    content = "Hello, JARVIS OS!\nSecond Line."

    # Write
    res_w = write_text(str(file_path), content)
    assert res_w["status"] == "written"
    assert res_w["verified"] is True
    assert res_w["bytes"] == len(content.encode("utf-8"))
    assert "sha256" in res_w["evidence"]

    # Overwrite protection
    with pytest.raises(FileOperationError, match="file exists"):
        write_text(str(file_path), "New content", overwrite=False)

    # Overwrite allowed
    res_w2 = write_text(str(file_path), "Replaced content", overwrite=True)
    assert res_w2["status"] == "written"
    assert res_w2["verified"] is True

    # Read
    res_r = read_text(str(file_path))
    assert res_r["content"] == "Replaced content"
    assert res_r["offset"] == 0
    assert res_r["chars_read"] == len("Replaced content")
    assert res_r["truncated"] is False


def test_read_text_offset_and_truncation(tmp_path: Path):
    file_path = tmp_path / "numbers.txt"
    long_content = "".join(f"line_{i:04d}\n" for i in range(100))
    write_text(str(file_path), long_content)

    # Read with max_chars
    res = read_text(str(file_path), offset=0, max_chars=30)
    assert res["chars_read"] == 30
    assert res["truncated"] is True
    assert res["has_more"] is True
    assert res["content"] == long_content[:30]

    # Read with offset
    res_offset = read_text(str(file_path), offset=30, max_chars=30)
    assert res_offset["chars_read"] == 30
    assert res_offset["content"] == long_content[30:60]

    # Bounds validation
    with pytest.raises(FileOperationError, match="offset must be nonnegative"):
        read_text(str(file_path), offset=-1)
    with pytest.raises(FileOperationError, match="max_chars must be from 1 to 100000"):
        read_text(str(file_path), max_chars=0)
    with pytest.raises(FileOperationError, match="max_chars must be from 1 to 100000"):
        read_text(str(file_path), max_chars=200000)


def test_append_text(tmp_path: Path):
    file_path = tmp_path / "append_test.txt"
    write_text(str(file_path), "Line 1\n")

    res_app = append_text(str(file_path), "Line 2\n")
    assert res_app["status"] == "appended"
    assert res_app["verified"] is True
    assert res_app["bytes_appended"] == len(b"Line 2\n")

    readback = read_text(str(file_path))["content"]
    assert readback == "Line 1\nLine 2\n"


def test_create_text_loses_race_without_overwriting_the_winner(tmp_path, monkeypatch):
    target = tmp_path / 'document'
    link = os.link

    def concurrent_create(source, destination, *args, **kwargs):
        target.write_text('other writer', encoding='utf-8')
        return link(source, destination, *args, **kwargs)
    monkeypatch.setattr(os, 'link', concurrent_create)
    with pytest.raises(FileOperationError, match='file exists'):
        write_text(str(target), 'requested text')
    assert target.read_text() == 'other writer'
    assert list(tmp_path.iterdir()) == [target]


def test_replace_text_rejects_a_changed_original(tmp_path, monkeypatch):
    target = tmp_path / 'document'
    target.write_text('original', encoding='utf-8')
    original_rename = os.rename

    def concurrent_edit(source, destination, *args, **kwargs):
        original_rename(source, destination, *args, **kwargs)
        if source == target.name and str(destination).endswith('.bak'):
            fd = os.open(destination, os.O_WRONLY | os.O_TRUNC, dir_fd=kwargs['dst_dir_fd'])
            with os.fdopen(fd, 'w') as stream:
                stream.write('edited elsewhere')

    monkeypatch.setattr(os, 'rename', concurrent_edit)
    with pytest.raises(FileOperationError, match='changed since it was read'):
        replace_text(str(target), 'original', 'replacement')
    assert target.read_text() == 'edited elsewhere'


def test_replace_text(tmp_path: Path):
    file_path = tmp_path / "edit_test.txt"
    write_text(str(file_path), "The quick brown fox jumps over the lazy dog.")

    # Single match edit
    res = replace_text(str(file_path), old="quick brown fox", new="swift orange cat")
    assert res["status"] == "edited"
    assert res["verified"] is True

    readback = read_text(str(file_path))["content"]
    assert readback == "The swift orange cat jumps over the lazy dog."

    # Zero matches
    with pytest.raises(FileOperationError, match="expected exactly one matching passage; found 0"):
        replace_text(str(file_path), old="nonexistent", new="anything")

    # Ambiguous matches (>1)
    write_text(str(file_path), "apple banana apple", overwrite=True)
    with pytest.raises(FileOperationError, match="expected exactly one matching passage; found 2"):
        replace_text(str(file_path), old="apple", new="orange")


def test_inspect_path(tmp_path: Path):
    file_path = tmp_path / "inspect.txt"
    write_text(str(file_path), "Line 1\nLine 2\nLine 3\n")

    info = inspect_path(str(file_path))
    assert info["exists"] is True
    assert info["type"] == "file"
    assert info["size"] > 0
    assert info["line_count"] == 3
    assert info["is_readable"] is True
    assert info["is_writable"] is True

    # Nonexistent
    missing = inspect_path(str(tmp_path / "does_not_exist"))
    assert missing["exists"] is False


def test_search_files(tmp_path: Path):
    (tmp_path / "src" / "modules").mkdir(parents=True)
    (tmp_path / "src" / "main.py").write_text("print('main')", encoding="utf-8")
    (tmp_path / "src" / "modules" / "helper.py").write_text("def h(): pass", encoding="utf-8")
    (tmp_path / "src" / "notes.txt").write_text("notes", encoding="utf-8")
    (tmp_path / "src" / ".secret").write_text("hidden", encoding="utf-8")

    # Match .py files
    res = search_files(str(tmp_path), query=".py")
    assert len(res["matches"]) == 2
    match_basenames = {Path(p).name for p in res["matches"]}
    assert match_basenames == {"main.py", "helper.py"}

    # Hidden files excluded by default
    res_hidden = search_files(str(tmp_path), query="secret", include_hidden=False)
    assert len(res_hidden["matches"]) == 0

    # Hidden files included
    res_hidden_incl = search_files(str(tmp_path), query="secret", include_hidden=True)
    assert len(res_hidden_incl["matches"]) == 1


def test_search_file_content_grep(tmp_path: Path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "intro.md").write_text("# Welcome\nJARVIS OS brings desktop autonomy.\nEnjoy!", encoding="utf-8")
    (docs / "specs.md").write_text("# Specs\nMemory limit: 8MiB\nJARVIS OS handles voice.", encoding="utf-8")
    (docs / "other.txt").write_text("irrelevant data", encoding="utf-8")

    # Grep across directory
    res = search_file_content(str(docs), query="JARVIS OS")
    assert res["query"] == "JARVIS OS"
    assert len(res["matches"]) == 2
    assert all("JARVIS OS" in m["line"] for m in res["matches"])

    # Grep within single file
    res_single = search_file_content(str(docs / "intro.md"), query="Welcome")
    assert len(res_single["matches"]) == 1
    assert res_single["matches"][0]["line_number"] == 1


def test_copy_and_move_path(tmp_path: Path):
    src = tmp_path / "original.txt"
    write_text(str(src), "Data to copy/move")

    # Copy
    dst_copy = tmp_path / "backup.txt"
    res_c = copy_path(str(src), str(dst_copy))
    assert res_c["status"] == "copied"
    assert res_c["verified"] is True
    assert dst_copy.exists()
    assert src.exists()

    # Move
    dst_move = tmp_path / "moved.txt"
    res_m = move_path(str(src), str(dst_move))
    assert res_m["status"] == "moved"
    assert res_m["verified"] is True
    assert dst_move.exists()
    assert not src.exists()


def test_trash_metadata_failure_leaves_original_in_place(tmp_path, monkeypatch):
    target = tmp_path / 'document'
    target.write_text('keep this', encoding='utf-8')
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / 'data'))
    original_open = os.open

    def reject_trash_metadata(path, *args, **kwargs):
        if str(path).endswith('.trashinfo'):
            raise PermissionError(13, 'fixture blocked')
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(os, 'open', reject_trash_metadata)
    with pytest.raises(FileOperationError, match='cannot move path to Trash'):
        trash_path(str(target))
    assert target.read_text() == 'keep this'
    assert not list((tmp_path / 'data/Trash/files').iterdir())


def test_trash_and_delete_path(tmp_path: Path, monkeypatch):
    # Route Trash to isolated tmp dir
    fake_trash = tmp_path / "fake_local_share"
    monkeypatch.setenv("XDG_DATA_HOME", str(fake_trash))

    item_trash = tmp_path / "trash_me.txt"
    write_text(str(item_trash), "To be trashed")
    res_t = trash_path(str(item_trash))
    assert res_t["status"] == "trashed"
    assert not item_trash.exists()
    assert Path(res_t["trash_path"]).exists()

    # Permanent delete
    item_del = tmp_path / "delete_me.txt"
    write_text(str(item_del), "To be deleted")
    res_d = delete_path(str(item_del))
    assert res_d["status"] == "deleted"
    assert not item_del.exists()

    # Delete non-empty dir without recursive=True fails
    non_empty = tmp_path / "non_empty"
    non_empty.mkdir()
    (non_empty / "child.txt").write_text("child")
    with pytest.raises(FileOperationError, match="directory is not empty"):
        delete_path(str(non_empty), recursive=False)

    # Delete non-empty dir with recursive=True succeeds
    res_dr = delete_path(str(non_empty), recursive=True)
    assert res_dr["status"] == "deleted"
    assert not non_empty.exists()


def test_critical_paths_protection():
    # Attempting to delete or trash critical paths must raise FileOperationError
    for crit in ("/", "/bin", "/etc", "/usr", str(Path.home())):
        with pytest.raises(FileOperationError, match="cannot delete system root or home"):
            delete_path(crit, recursive=True)
        with pytest.raises(FileOperationError, match="cannot trash this path"):
            trash_path(crit)


# =====================================================================
# 2. TaskRunner Tests
# =====================================================================

def test_task_runner_module_alias():
    """Verify task_runner.py in repo root redirects to filesystem.task_runner."""
    assert task_runner.TaskRunner is TaskRunner
    assert task_runner.TaskPlanError is TaskPlanError


@pytest.mark.asyncio
async def test_task_runner_plan_validation():
    runner = TaskRunner(execute=lambda t, a: None, validate=lambda t, a: True)

    # Empty / too long description
    with pytest.raises(TaskPlanError, match="description must be 1 to 200 characters"):
        runner.start("", "[]")

    # Malformed JSON
    with pytest.raises(TaskPlanError, match="must be a JSON array"):
        runner.start("test", "not json")

    # Empty steps array
    with pytest.raises(TaskPlanError, match="must have 1 to 30 steps"):
        runner.start("test", "[]")

    # Step missing args
    with pytest.raises(TaskPlanError, match="must contain tool and args"):
        runner.start("test", json.dumps([{"tool": "write_file"}]))

    # Tools unavailable in the live registry are rejected by its validator.
    unavailable_runner = TaskRunner(execute=lambda t, a: None,
                                    validate=lambda tool, args: tool != 'unsupported_shell')
    with pytest.raises(TaskPlanError, match="unavailable tool or invalid arguments"):
        unavailable_runner.start("test", json.dumps([{"tool": "unsupported_shell", "args": {}}]))

    # Any enabled tool can participate, while recursion and confirmation-gated actions cannot.
    accepted = runner.start("test", json.dumps([{"tool": "memory_status", "args": {}}]))
    assert accepted['total_steps'] == 1
    with pytest.raises(TaskPlanError, match="unavailable tool or invalid arguments"):
        runner.start("test", json.dumps([{"tool": "start_task", "args": {}}]))
    with pytest.raises(TaskPlanError, match="unavailable tool or invalid arguments"):
        runner.start("test", json.dumps([{"tool": "shutdown_system", "args": {"confirm": True}}]))

    # Validator rejection
    strict_runner = TaskRunner(execute=lambda t, a: None, validate=lambda t, a: False)
    with pytest.raises(TaskPlanError, match="unavailable tool or invalid arguments"):
        strict_runner.start("test", json.dumps([{"tool": "write_file", "args": {"path": "a"}}]))
    for tool, args in (
        ('write_file', {'path': ''}),
        ('copy_path', {'source': 'a', 'destination': '  '}),
    ):
        with pytest.raises(TaskPlanError, match="unavailable tool or invalid arguments"):
            runner.start("test", json.dumps([{"tool": tool, "args": args}]))

    await runner.close()
    await unavailable_runner.close()
    await strict_runner.close()

@pytest.mark.asyncio
async def test_task_runner_copies_args_before_scheduling():
    received = []

    async def execute(tool, args):
        received.append(args)
        return {'status': 'success'}

    runner = TaskRunner(execute, lambda tool, args: True)
    args = {'nested': {'value': 'original'}}
    info = runner.start('copy arguments', json.dumps([{'tool': 'memory_status', 'args': args}]))
    worker = runner._workers[info['id']]
    args['nested']['value'] = 'changed'
    await worker
    assert received[0]['nested']['value'] == 'original'
    assert 'result' not in runner.status(info['id'])['steps'][0]
    await runner.close()

@pytest.mark.asyncio
async def test_task_runner_rechecks_policy_before_execution():
    validations = 0
    executions = []

    def validate(tool, args):
        nonlocal validations
        validations += 1
        return validations == 1

    async def execute(tool, args):
        executions.append(tool)
        return {'status': 'success'}

    runner = TaskRunner(execute, validate)
    info = runner.start('policy changed', json.dumps([{'tool': 'memory_status', 'args': {}}]))
    await runner._workers[info['id']]
    assert runner.status(info['id'])['status'] == 'failed'
    assert executions == []
    await runner.close()

@pytest.mark.asyncio
async def test_task_runner_verifies_mutation_before_honoring_cancel(tmp_path):
    started = asyncio.Event()
    finish = asyncio.Event()

    async def execute(tool, args):
        started.set()
        await finish.wait()
        return {'status': 'success'}

    runner = TaskRunner(execute, lambda tool, args: True)
    info = runner.start('verify before cancel', json.dumps([{
        'tool': 'write_file', 'args': {'path': str(tmp_path / 'missing.txt'), 'content': 'x'}
    }]))
    worker = runner._workers[info['id']]
    await started.wait()
    runner.cancel(info['id'])
    finish.set()
    await worker
    assert runner.status(info['id'])['status'] == 'failed'
    await runner.close()


@pytest.fixture
def timed_contract(monkeypatch):
    clock = Mock()
    clock.time.return_value = 100
    clock.monotonic.return_value = 10
    monkeypatch.setattr('contracts.phase1_contracts.time', clock)
    monkeypatch.setattr('filesystem.task_runner.time', clock)
    return clock, {
        'task': {'id': 't', 'user_goal': 'Check metadata', 'approved_scope': 'user',
                 'dependencies': [], 'deadline': 160, 'required_evidence': ['c'],
                 'budgets': {'retrieval_calls': 2, 'time_seconds': 30, 'model_calls': 0},
                 'acceptance_predicates': ['Report metadata']},
        'steps': [{'tool': 'memory_status', 'args': {}}],
        'observations': [{'id': 'o', 'source': 'memory', 'schema_version': 1, 'scope': 'user',
                          'observed_at': 99, 'availability': 'available', 'sensitivity': 'internal',
                          'expiry': None}],
        'claims': [{'id': 'c', 'claim_type': 'observation', 'scope': 'user', 'source': 'memory',
                    'evidence_refs': ['o'], 'observed_at': 99, 'epistemic_status': 'supported',
                    'sensitivity': 'internal', 'revision': 1, 'text': 'Memory sampled'}],
        'intents': [{'id': 'i', 'task_id': 't', 'operation': 'memory_status',
                     'normalized_arguments': {}, 'target': 'memory', 'preconditions': ['c'],
                     'expected_postconditions': ['Read metadata'], 'recovery_limitations': 'Read-only',
                     'expires_at': None}],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize('section,field', [
    ('observations', 'expiry'), ('claims', 'expiry'), ('intents', 'expires_at'),
])
async def test_queued_contract_rejects_expired_records(timed_contract, section, field):
    clock, contract = timed_contract
    contract[section][0][field] = 105
    execute = AsyncMock(return_value={'status': 'done'})
    runner = TaskRunner(execute, lambda *_: True)
    job = runner.start('Read metadata', json.dumps(contract))
    clock.time.return_value = 105
    await runner._workers[job['id']]
    assert runner.status(job['id'])['status'] == 'failed'
    execute.assert_not_called()


@pytest.mark.asyncio
async def test_contract_expires_during_second_step_validation(timed_contract):
    clock, contract = timed_contract
    contract['intents'][0]['expires_at'] = 105
    contract['steps'].append({'tool': 'list_windows', 'args': {}})
    execute = AsyncMock(return_value={'status': 'done'})

    def validate(tool, args):
        if tool == 'list_windows' and execute.await_count:
            clock.time.return_value = 105
        return True

    runner = TaskRunner(execute, validate)
    job = runner.start('Read metadata', json.dumps(contract))
    await runner._workers[job['id']]
    event = runner.events.get_nowait()
    assert (event['status'], event['completed_steps']) == ('failed', 1)
    execute.assert_awaited_once_with('memory_status', {})


@pytest.mark.asyncio
@pytest.mark.parametrize('limit', ['deadline', 'budget', 'evidence'])
async def test_contract_discards_late_read(timed_contract, limit):
    clock, contract = timed_contract
    if limit == 'evidence':
        contract['claims'][0]['expiry'] = 105

    async def execute(tool, args):
        if limit == 'budget':
            clock.monotonic.return_value = 40
        else:
            clock.time.return_value = 105 if limit == 'evidence' else 160
        return {'status': 'done'}

    runner = TaskRunner(execute, lambda *_: True)
    job = runner.start('Read metadata', json.dumps(contract))
    await runner._workers[job['id']]
    status = runner.status(job['id'])
    assert (status['status'], status['completed_steps']) == ('failed', 0)
    assert 'result' not in status['steps'][0]


@pytest.mark.asyncio
async def test_contract_discards_read_suppressing_intent_timeout(timed_contract):
    _, contract = timed_contract
    contract['intents'][0]['expires_at'] = 100.01
    cancelled = asyncio.Event()

    async def execute(tool, args):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            return {'status': 'done'}

    runner = TaskRunner(execute, lambda *_: True)
    try:
        job = runner.start('Read metadata', json.dumps(contract))
        event = await asyncio.wait_for(runner.events.get(), timeout=1)
        assert cancelled.is_set()
        assert (event['status'], event['completed_steps']) == ('failed', 0)
        assert 'result' not in runner.status(job['id'])['steps'][0]
    finally:
        await runner.close()


@pytest.mark.asyncio
async def test_task_runner_execution_and_ground_truth(tmp_path: Path):
    async def mock_execute(tool: str, args: dict):
        if tool == "make_directory":
            return make_directory(args["path"])
        elif tool == "write_file":
            return write_text(args["path"], args["content"], overwrite=args.get("overwrite", False))
        elif tool == "append_file":
            return append_text(args["path"], args["content"])
        raise ValueError(f"Unknown tool {tool}")

    def mock_validate(tool: str, args: dict):
        return True

    runner = TaskRunner(mock_execute, mock_validate)

    dir_path = tmp_path / "task_out"
    file_path = dir_path / "result.txt"

    plan = [
        {"tool": "make_directory", "args": {"path": str(dir_path)}},
        {"tool": "write_file", "args": {"path": str(file_path), "content": "Alpha\n"}},
        {"tool": "append_file", "args": {"path": str(file_path), "content": "Beta\n"}},
    ]

    job_info = runner.start("Create and populate test file", json.dumps(plan))
    task_id = job_info["id"]

    # Wait for completion
    for _ in range(50):
        status = runner.status(task_id)
        if status["status"] in ("completed", "failed", "cancelled"):
            break
        await asyncio.sleep(0.05)

    assert status["status"] == "completed"
    assert status["completed_steps"] == 3
    assert status["total_steps"] == 3
    assert file_path.read_text(encoding="utf-8") == "Alpha\nBeta\n"

    # Verify event queue received the task event
    event = await asyncio.wait_for(runner.events.get(), timeout=2.0)
    assert event["kind"] == "task"
    assert event["id"] == task_id
    assert event["status"] == "completed"

    await runner.close()


@pytest.mark.asyncio
async def test_task_runner_trashes_symlink_without_treating_target_as_remaining(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / 'data'))
    target = tmp_path / 'target'
    target.write_text('keep', encoding='utf-8')
    link = tmp_path / 'link'
    link.symlink_to(target)

    async def execute(tool, args):
        return trash_path(args['path'])

    runner = TaskRunner(execute, lambda *_: True)
    job = runner.start('Trash shortcut', json.dumps([
        {'tool': 'trash_path', 'args': {'path': str(link)}}
    ]))
    for _ in range(50):
        status = runner.status(job['id'])
        if status['status'] in ('completed', 'failed', 'cancelled'):
            break
        await asyncio.sleep(.01)

    assert status['status'] == 'completed'
    assert not link.is_symlink()
    assert target.read_text(encoding='utf-8') == 'keep'
    await runner.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('tool', ['copy_path', 'move_path'])
async def test_task_runner_verifies_dangling_symlink_destinations(tmp_path, tool):
    source = tmp_path / 'missing-link'
    source.symlink_to(tmp_path / 'absent-target')
    destination = tmp_path / 'destination'

    async def execute(name, args):
        os.symlink(os.readlink(args['source']), args['destination'])
        if name == 'move_path':
            os.unlink(args['source'])
        return {'status': 'copied' if name == 'copy_path' else 'moved', 'verified': True}

    runner = TaskRunner(execute, lambda *_: True)
    job = runner.start('Copy dangling link', json.dumps([
        {'tool': tool, 'args': {'source': str(source), 'destination': str(destination)}}
    ]))
    for _ in range(50):
        status = runner.status(job['id'])
        if status['status'] in ('completed', 'failed', 'cancelled'):
            break
        await asyncio.sleep(.01)

    assert status['status'] == 'completed'
    assert destination.is_symlink()
    assert os.readlink(destination) == str(tmp_path / 'absent-target')
    assert source.is_symlink() is (tool == 'copy_path')
    await runner.close()


@pytest.mark.asyncio
async def test_task_runner_failure_halts_remaining_steps(tmp_path: Path):
    async def failing_execute(tool: str, args: dict):
        if tool == "write_file":
            raise RuntimeError("Disk write I/O error")
        return {"status": "created", "verified": True}

    runner = TaskRunner(failing_execute, lambda t, a: True)
    plan = [
        {"tool": "write_file", "args": {"path": str(tmp_path / "fail.txt"), "content": "..."}},
        {"tool": "write_file", "args": {"path": str(tmp_path / "never.txt"), "content": "..."}},
    ]

    info = runner.start("Failure test", json.dumps(plan))
    task_id = info["id"]

    for _ in range(50):
        status = runner.status(task_id)
        if status["status"] in ("completed", "failed", "cancelled"):
            break
        await asyncio.sleep(0.05)

    assert status["status"] == "failed"
    assert status["completed_steps"] == 0
    assert status["steps"][0]["status"] == "failed"
    assert "Disk write I/O error" in status["steps"][0]["error"]
    assert status["steps"][1]["status"] == "pending"

    await runner.close()


@pytest.mark.asyncio
async def test_task_runner_cancellation(tmp_path: Path):
    step_started = asyncio.Event()

    async def slow_execute(tool: str, args: dict):
        step_started.set()
        await asyncio.sleep(0.5)
        return write_text(args["path"], args["content"])

    runner = TaskRunner(slow_execute, lambda t, a: True)
    plan = [
        {"tool": "write_file", "args": {"path": str(tmp_path / "f1.txt"), "content": "1"}},
        {"tool": "write_file", "args": {"path": str(tmp_path / "f2.txt"), "content": "2"}},
    ]

    info = runner.start("Slow task", json.dumps(plan))
    task_id = info["id"]

    await step_started.wait()
    runner.cancel(task_id)

    for _ in range(50):
        status = runner.status(task_id)
        if status["status"] in ("completed", "failed", "cancelled"):
            break
        await asyncio.sleep(0.05)

    assert status["status"] == "cancelled"
    await runner.close()


# =====================================================================
# 3. DesktopSkills Integration Tests
# =====================================================================

@pytest.mark.asyncio
async def test_desktop_skills_filesystem_operations(tmp_path: Path):
    skills = DesktopSkills()

    # 1. make_directory
    test_dir = tmp_path / "skills_test_dir"
    res_mkdir = await skills.execute("make_directory", {"path": str(test_dir)})
    assert res_mkdir["status"] == "created"
    assert res_mkdir["verified"] is True
    assert test_dir.is_dir()

    # 2. write_file
    test_file = test_dir / "sample.txt"
    res_w = await skills.execute("write_file", {
        "path": str(test_file),
        "content": "First line of JARVIS OS data\nSecond line: autonomy in action\nThird line."
    })
    assert res_w["status"] == "written"
    assert res_w["verified"] is True

    # 3. list_files (filesystem.list)
    res_list = await skills.execute("list_files", {"path": str(test_dir), "limit": 10})
    assert res_list["count"] == 1
    assert res_list["entries"][0]["name"] == "sample.txt"

    # 4. read_file (filesystem.read)
    res_r = await skills.execute("read_file", {"path": str(test_file), "offset": 0, "max_chars": 50})
    assert "First line" in res_r["content"]
    assert res_r["chars_read"] <= 50

    # 5. search_files (filesystem.search)
    res_s = await skills.execute("search_files", {"path": str(test_dir), "query": "sample"})
    assert len(res_s["matches"]) == 1
    assert res_s["matches"][0] == str(test_file)

    # 6. search_file_content (filesystem.grep)
    res_g = await skills.execute("search_file_content", {"path": str(test_dir), "query": "autonomy"})
    assert len(res_g["matches"]) == 1
    assert res_g["matches"][0]["path"] == str(test_file)
    assert res_g["matches"][0]["line_number"] == 2

    # 7. append_file
    res_app = await skills.execute("append_file", {"path": str(test_file), "content": "\nFourth line appended."})
    assert res_app["status"] == "appended"
    assert res_app["verified"] is True

    # 8. inspect_file
    res_info = await skills.execute("inspect_file", {"path": str(test_file)})
    assert res_info["exists"] is True
    assert res_info["type"] == "file"
    assert res_info["line_count"] == 4

    # 9. edit_file
    res_edit = await skills.execute("edit_file", {
        "path": str(test_file),
        "old": "autonomy in action",
        "new": "desktop excellence"
    })
    assert res_edit["status"] == "edited"
    assert res_edit["verified"] is True

    # 10. delete_path
    res_del = await skills.execute("delete_path", {"path": str(test_dir), "recursive": True})
    assert res_del["status"] == "deleted"
    assert not test_dir.exists()


@pytest.mark.asyncio
async def test_desktop_skills_task_runner_flow(tmp_path: Path):
    skills = DesktopSkills()

    work_dir = tmp_path / "task_workflow"
    out_file = work_dir / "report.md"

    plan = [
        {"tool": "make_directory", "args": {"path": str(work_dir)}},
        {"tool": "write_file", "args": {"path": str(out_file), "content": "# System Report\n"}},
        {"tool": "append_file", "args": {"path": str(out_file), "content": "- Checkpoint 1: Verified\n"}},
    ]

    # start_task
    start_res = await skills.execute("start_task", {
        "description": "Multi-step build workflow",
        "plan_json": json.dumps(plan),
    })
    task_id = start_res["id"]
    assert start_res["status"] in ("queued", "running", "completed")

    # Poll task_status
    for _ in range(50):
        status = await skills.execute("task_status", {"task_id": task_id})
        if status["status"] in ("completed", "failed", "cancelled"):
            break
        await asyncio.sleep(0.05)

    assert status["status"] == "completed"
    assert status["completed_steps"] == 3
    assert out_file.is_file()
    assert "# System Report" in out_file.read_text(encoding="utf-8")

    # list_tasks
    task_list = await skills.execute("list_tasks", {})
    assert any(t["id"] == task_id for t in task_list["tasks"])


@pytest.mark.asyncio
async def test_recent_files_downloads_alias_extension_and_sorting(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_DOWNLOAD_DIR", raising=False)
    downloads = tmp_path / "Downloads"
    sub = downloads / "nested"
    sub.mkdir(parents=True)

    old_pdf = downloads / "old_report.pdf"
    new_pdf = sub / "latest_invoice.pdf"
    newer_txt = downloads / "notes.txt"

    old_pdf.write_text("old", encoding="utf-8")
    new_pdf.write_text("new", encoding="utf-8")
    newer_txt.write_text("txt", encoding="utf-8")

    os.utime(old_pdf, (1_700_000_000, 1_700_000_000))
    os.utime(new_pdf, (1_700_000_100, 1_700_000_100))
    os.utime(newer_txt, (1_700_000_200, 1_700_000_200))

    res = fs.recent_files("Downloads", extension="pdf", limit=5)
    assert res["status"] == "ok"
    assert res["latest"]["path"] == str(new_pdf)
    assert [item["name"] for item in res["files"]] == ["latest_invoice.pdf", "old_report.pdf"]

    res_query = fs.recent_files("downloads", extension=".pdf", query="invoice", limit=5)
    assert res_query["count"] == 1
    assert res_query["files"][0]["path"] == str(new_pdf)

    skills = DesktopSkills()
    try:
        skill_res = await skills.execute("recent_files", {"directory": "Downloads", "extension": "pdf", "limit": 1})
        assert skill_res["count"] == 1
        assert skill_res["latest"]["name"] == "latest_invoice.pdf"
    finally:
        await skills.close_agent_jobs()

    from control.config import Config
    from control.tools import Executor
    exec_res = Executor(Config()).call("file_operation", {
        "action": "recent",
        "path": str(downloads),
        "extension": "pdf",
        "limit": 2,
    })
    assert exec_res.ok
    payload = json.loads(exec_res.output)
    assert payload["latest"]["name"] == "latest_invoice.pdf"
