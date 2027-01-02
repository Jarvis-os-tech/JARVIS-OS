"""Tests for ControlSkills and UnifiedSkills integration."""
import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from control.config import Config
from control.skills import ControlSkills, UnifiedSkills
from control.tools import Result
from skills.errors import SkillError


@pytest.mark.asyncio
async def test_control_skills_system_query():
    skills = ControlSkills(Config())
    result = await skills.execute("system_query", {"topic": "os"})
    assert "Linux" in result or "Omarchy" in result


@pytest.mark.asyncio
async def test_control_skills_confirmation_flow():
    skills = ControlSkills(Config())
    # Action requiring confirmation
    res, approval_id = await skills.execute_with_approval("omarchy_cli", {"command": "reboot"})
    assert "needs spoken confirmation" in res

    # Rejection of invalid confirmation word
    reject_res = await skills.confirm("banana", approval_id)
    assert "ERROR:" in reject_res
    assert "banana" in reject_res

    # Cancellation
    cancel_res = await skills.execute("cancel_last", {})
    assert "Cancelled:" in cancel_res


@pytest.mark.asyncio
async def test_unified_skills_delegation():
    class FakeMemory:
        def __init__(self):
            self.declarations = [{"name": "fake_recall", "description": "recall memory"}]
            self._closed = False

        async def execute(self, name, args):
            return f"memory_result_{name}"

        async def close_agent_jobs(self):
            self._closed = True

    fake_mem = FakeMemory()
    ctrl = ControlSkills(Config())
    unified = UnifiedSkills(memory_skills=fake_mem, control_skills=ctrl)

    # Declarations combine
    tool_names = {t["name"] for t in unified.declarations}
    assert "fake_recall" in tool_names
    assert "system_query" in tool_names
    assert "hypr_query" in tool_names

    # Memory dispatch
    mem_out = await unified.execute("fake_recall", {"q": "test"})
    assert mem_out == "memory_result_fake_recall"

    # Control dispatch
    ctrl_out = await unified.execute("system_query", {"topic": "os"})
    assert "Linux" in ctrl_out or "Omarchy" in ctrl_out

    # Close agent jobs
    await unified.close_agent_jobs()
    assert unified._closed is True


@pytest.mark.asyncio
async def test_control_adapter_accepts_voice_config_with_policy_defaults():
    from voice.config import Config as VoiceConfig
    voice_config = VoiceConfig(allow_shell=False, dry_run=False, tasks_enabled=False, vision_enabled=False)
    skills = ControlSkills(voice_config)
    assert skills.config.deny_patterns
    assert skills.config.confirm_patterns
    assert not skills.config.tasks_enabled
    result = await skills.execute('system_query', {'topic': 'time'})
    assert not result.startswith('ERROR:')
    held = await skills.execute('omarchy_cli', {'command': 'reboot'})
    assert 'needs spoken confirmation' in held
    assert 'Cancelled:' in skills.cancel()


@pytest.mark.asyncio
async def test_disabled_tools_cannot_be_called_and_camera_is_cleaned_up(monkeypatch):
    from unittest.mock import Mock
    skills = ControlSkills(Config(tasks_enabled=False, vision_enabled=False, allow_shell=False))
    camera_stop = Mock()
    monkeypatch.setattr(skills.executor.vision, 'stop_owned', camera_stop)
    for name in ('task_submit', 'camera_view', 'shell'):
        assert 'not enabled' in await skills.execute(name, {})
    await skills.close()
    await skills.close()
    camera_stop.assert_called_once()


@pytest.mark.asyncio
async def test_unified_skills_with_desktop_skills():
    import json

    from skills.skills import DesktopSkills

    ctrl = ControlSkills(Config())
    desktop = DesktopSkills()
    unified = UnifiedSkills(control_skills=ctrl, desktop_skills=desktop)

    # Declarations combine across control and desktop
    tool_names = {t["name"] for t in unified.declarations}
    assert "system_query" in tool_names
    assert "hypr_query" in tool_names
    assert "github_connection_status" in tool_names
    assert "google_connection_status" in tool_names
    assert "phone_status" in tool_names
    assert len(unified.declarations) > 200

    # Dispatch to control tool
    ctrl_out = await unified.execute("system_query", {"topic": "os"})
    assert "Linux" in ctrl_out or "Omarchy" in ctrl_out

    # Dispatch to desktop tool (GitHub status)
    gh_out = await unified.execute("github_connection_status", {})
    gh_data = json.loads(gh_out)
    assert gh_data.get("success") is True or "setup_required" in gh_data

    # Dispatch to desktop tool (Google status)
    google_out = await unified.execute("google_connection_status", {})
    google_data = json.loads(google_out)
    assert google_data.get("success") is True or "setup_required" in google_data

    # Dispatch to phone status (gracefully handle headless test environments lacking D-Bus telephony)
    try:
        phone_out = await unified.execute("phone_status", {})
        phone_data = json.loads(phone_out)
        assert "connected" in phone_data
    except SkillError as err:
        assert "Phone" in str(err) or "Telephony" in str(err)

    # Close agent jobs
    await unified.close_agent_jobs()
    assert unified._closed is True


@pytest.mark.asyncio
async def test_unified_skills_enter_standby():
    import json

    from skills.skills import DesktopSkills
    ctrl = ControlSkills(Config())
    desktop = DesktopSkills()
    unified = UnifiedSkills(control_skills=ctrl, desktop_skills=desktop)

    # Standby declaration is registered
    tool_names = {t["name"] for t in unified.declarations}
    assert "enter_standby" in tool_names

    # Calling without standby callback
    res = await unified.execute("enter_standby", {})
    data = json.loads(res)
    assert "error" in data or data.get("status") == "error"

    # Wire callback
    called = []
    def _cb():
        called.append(True)
    unified.on_standby_request = _cb
    desktop.on_standby_request = _cb

    # Calling on unified triggers callback
    res2 = await unified.execute("enter_standby", {})
    data2 = json.loads(res2)
    assert data2.get("status") == "standby_requested"
    assert data2.get("wake_phrase") == "Hey Jarvis"
    assert len(called) == 1

    # Calling desktop skill directly also triggers callback
    desktop_res = await desktop.execute("enter_standby", {})
    assert desktop_res.get("status") == "standby_requested"
    assert len(called) == 2


def test_direct_task_worker_imports_without_compatibility_shim(tmp_path):
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    src_control = (root / 'control') if (root / 'control').exists() else (root / 'jarvis_control')
    shutil.copytree(src_control, tmp_path / 'control',
                    ignore=shutil.ignore_patterns('__pycache__'))
    # groundin.py imports from connectors; copy it for direct-launch isolation
    if (root / 'connectors').exists():
        shutil.copytree(root / 'connectors', tmp_path / 'connectors',
                        ignore=shutil.ignore_patterns('__pycache__'))
    if (root / 'kernel').exists():
        shutil.copytree(root / 'kernel', tmp_path / 'kernel',
                        ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(root / 'foundation', tmp_path / 'foundation', ignore=shutil.ignore_patterns('__pycache__'))
    # Match systemd's direct-file launch; run_name avoids starting a real task.
    code = "import runpy; runpy.run_path('control/task_worker.py', run_name='worker_import_check')"
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    result = subprocess.run([sys.executable, '-c', code], check=False, cwd=tmp_path, env=env,
                            text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_control_skills_read_url(monkeypatch):
    skills = ControlSkills(Config())
    tool_names = {t["name"] for t in skills.declarations}
    assert "read_url" in tool_names

    monkeypatch.setattr(
        'control.web_text.bounded_page_text',
        lambda url, timeout=12: "Extracted article text for testing",
    )

    result = await skills.execute("read_url", {"url": "https://example.com/test"})
    assert "Extracted article text for testing" in result

    # Invalid URL scheme rejected safely
    invalid_result = await skills.execute("read_url", {"url": "ftp://example.com"})
    assert "http or https address" in invalid_result


@pytest.mark.asyncio
async def test_control_skills_natural_assent_and_decline():
    skills = ControlSkills(Config(dry_run=True))

    # 1. Natural assent: "sounds good"
    res1, approval_id = await skills.execute_with_approval("omarchy_cli", {"command": "reboot"})
    assert "needs spoken confirmation" in res1
    confirm_res1 = await skills.confirm("sounds good", approval_id)
    assert "reboot" in confirm_res1 or "would run" in confirm_res1

    # 2. Multilingual assent: "haan kar do"
    res2, approval_id = await skills.execute_with_approval("omarchy_cli", {"command": "reboot"})
    assert "needs spoken confirmation" in res2
    confirm_res2 = await skills.confirm("haan kar do", approval_id)
    assert "reboot" in confirm_res2 or "would run" in confirm_res2

    # 3. Active decline: "don't do that"
    res3, approval_id = await skills.execute_with_approval("omarchy_cli", {"command": "reboot"})
    assert "needs spoken confirmation" in res3
    decline_res = await skills.confirm("don't do that", approval_id)
    assert "Cancelled:" in decline_res
    assert skills.executor.pending is None

    # 4. Multilingual decline: "mat karo"
    res4, approval_id = await skills.execute_with_approval("omarchy_cli", {"command": "reboot"})
    assert "needs spoken confirmation" in res4
    decline_res2 = await skills.confirm("mat karo", approval_id)
    assert "Cancelled:" in decline_res2
    assert skills.executor.pending is None



@pytest.mark.asyncio
async def test_unified_legacy_confirmation_cannot_approve_replaced_request(monkeypatch):
    control = ControlSkills(Config(dry_run=False))
    unified = UnifiedSkills(control_skills=control)
    calls = []

    def handler(command):
        calls.append(command)
        return Result(True, f"executed {command}")

    monkeypatch.setattr(control.executor, "_tool_omarchy_cli", handler)
    try:
        _, original_id = control.executor.hold_for_confirmation_with_id("omarchy_cli", {"command": "reboot"})
        control.executor.pending = ("omarchy_cli", {"command": "update"})
        replacement = control.executor.pending_approval()

        for name in ("confirm_system_action", "confirm_last"):
            result = await unified.execute(name, {"heard_phrase": "yes"})
            assert "original approval receipt" in result
        assert "no longer pending" in await unified.confirm_approval("yes", original_id)
        assert control.executor.pending_approval() == replacement
        assert calls == []

        confirmed = await unified.confirm_approval("yes", replacement["id"])
        assert "update" in confirmed
        assert calls == ["update"]
    finally:
        await unified.close_agent_jobs()

@pytest.mark.asyncio
async def test_control_skills_pending_ttl_expiration(monkeypatch):
    import time
    skills = ControlSkills(Config(dry_run=True))
    res, approval_id = await skills.execute_with_approval("omarchy_cli", {"command": "reboot"})
    assert "needs spoken confirmation" in res
    assert skills.executor.pending is not None

    # Simulate 61 seconds passing
    original_time = skills.executor._pending_time
    monkeypatch.setattr(time, "monotonic", lambda: original_time + 65.0)

    # pending property expires automatically
    assert skills.executor.pending is None
    confirm_res = await skills.confirm("yes", approval_id)
    assert "no longer pending" in confirm_res


@pytest.mark.asyncio
async def test_control_worker_does_not_retry_an_admitted_action_failure():
    skills = ControlSkills(Config())
    attempts = []

    def action():
        attempts.append("started")
        raise RuntimeError("backend shutdown after applying the change")

    try:
        with pytest.raises(RuntimeError, match="backend shutdown"):
            await skills._run(action, timeout=1)
        assert attempts == ["started"]
    finally:
        await skills.close()


@pytest.mark.asyncio
async def test_control_shutdown_waits_before_stopping_owned_camera(monkeypatch):
    skills = ControlSkills(Config())
    started = threading.Event()
    release = threading.Event()
    order = []

    def action():
        started.set()
        assert release.wait(2)
        order.append("action")

    monkeypatch.setattr(skills.executor.vision, "stop_owned", lambda: order.append("camera"))
    operation = asyncio.create_task(skills._run(action, timeout=3))
    try:
        async with asyncio.timeout(1):
            while not started.is_set():
                await asyncio.sleep(.01)
        closing = asyncio.create_task(skills.close())
        await asyncio.sleep(.05)
        assert order == []
    finally:
        release.set()
    await asyncio.gather(operation, closing)
    assert order == ["action", "camera"]


@pytest.mark.asyncio
async def test_unified_skills_website_and_application_verification():
    class FakeDesktop:
        def __init__(self):
            self.declarations = [
                {"name": "open_website", "description": "open website"},
                {"name": "open_application", "description": "open app"}
            ]

        def execute(self, name, args):
            if name == "open_website":
                return {
                    "status": "dispatched_unverified",
                    "verified": False,
                    "url": args.get("url"),
                    "reason": "Launcher accepted the URL"
                }
            if name == "open_application":
                return {
                    "status": "unverified",
                    "verified": False,
                    "application": args.get("name"),
                    "launch_error": None
                }
            return {"status": "ok"}

    ctrl = ControlSkills(Config())
    desktop = FakeDesktop()
    unified = UnifiedSkills(control_skills=ctrl, desktop_skills=desktop)

    # URL normalization is not evidence that the page opened.
    res_web = await unified.execute("open_website", {"url": "github"})
    data_web = json.loads(res_web)
    assert data_web["status"] == "dispatched_unverified"
    assert data_web["verified"] is False
    assert data_web["url"] == "https://github.com"

    # Absence of a launcher error is not verification.
    res_app = await unified.execute("open_application", {"name": "code"})
    data_app = json.loads(res_app)
    assert data_app["status"] == "unverified"
    assert data_app["verified"] is False



@pytest.mark.asyncio
async def test_worker_discovery_matches_execution_domain():
    control = SimpleNamespace(declarations=[{'name': 'task_read', 'description': 'Read a worker artifact'}],
                              execute_with_approval=AsyncMock(return_value=('artifact', None)))
    desktop = SimpleNamespace(declarations=[{'name': 'discover_domain_tools'}, {'name': 'execute_domain_tool'}],
                              execute=AsyncMock(return_value={'status': 'success', 'tools': []}))
    skills = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    found = json.loads(await skills.execute('discover_domain_tools', {'domain': 'orchestration', 'query': 'artifact'}))
    assert [tool['name'] for tool in found['tools']] == ['task_read']
    args = {'task_id': 'a' * 32, 'path': 'report.txt'}
    result = await skills.execute('execute_domain_tool', {
        'domain': 'orchestration', 'tool_name': 'task_read', 'arguments_json': json.dumps(args)})
    assert result == 'artifact'
    control.execute_with_approval.assert_awaited_once_with('task_read', args)


@pytest.mark.asyncio
async def test_unified_task_registries():
    native_id = 'a' * 32
    native = {'id': native_id, 'status': 'queued'}
    file_task = {'id': 'b' * 12, 'status': 'running'}
    background = {'id': 'task-12345678', 'status': 'completed'}
    control = SimpleNamespace(declarations=[{'name': 'task_status'}, {'name': 'task_list'}],
                              execute=AsyncMock(return_value=json.dumps({'tasks': [native]})),
                              execute_with_approval=AsyncMock(return_value=(json.dumps(native), None)))
    desktop = SimpleNamespace(declarations=[{'name': 'task_status'}, {'name': 'list_tasks'}],
                              execute=AsyncMock(return_value={'tasks': [file_task, background]}))
    skills = UnifiedSkills(control_skills=control, desktop_skills=desktop)

    listing = json.loads(await skills.execute('list_tasks', {}))
    assert listing['tasks'] == [file_task, background, native]
    control.execute.return_value = 'ERROR: native registry unavailable'
    assert await skills.execute('list_tasks', {}) == 'ERROR: native registry unavailable'

    for record in (file_task, background):
        desktop.execute.return_value = record
        assert json.loads(await skills.execute('task_status', {'task_id': record['id']})) == record
    assert json.loads(await skills.execute('task_status', {'task_id': native_id})) == native


@pytest.mark.asyncio
@pytest.mark.parametrize("task_id", ["file-job-42", "task-a1234567", "a" * 32])
async def test_approval_execution_preserves_task_status_routing(task_id, monkeypatch):
    control = ControlSkills(Config(tasks_enabled=True))
    desktop = SimpleNamespace(
        declarations=[{"name": "task_status"}],
        execute=AsyncMock(return_value={"status": "running", "owner": "desktop"}),
    )
    unified = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    monkeypatch.setattr(control.executor, "_tool_task_status",
                        lambda task_id: Result(True, '{"status":"running","owner":"control"}'))
    try:
        result, approval_id = await unified.execute_with_approval("task_status", {"task_id": task_id})
        assert approval_id is None
        assert json.loads(result)["owner"] == ("control" if len(task_id) == 32 else "desktop")
        if len(task_id) != 32:
            desktop.execute.assert_awaited_once_with("task_status", {"task_id": task_id})
        else:
            desktop.execute.assert_not_awaited()
    finally:
        await control.close()


@pytest.mark.asyncio
async def test_bound_control_receipts_replay_target_and_local_confirmation(monkeypatch):
    control = ControlSkills(Config())
    calls = []
    monkeypatch.setattr(control.executor, "_tool_test_publish",
                        lambda **args: calls.append(args) or Result(True, "published"), raising=False)
    try:
        _, original_id = control.executor.hold_for_confirmation_with_id(
            "test_publish", {"draft": "original", "target": "account-a"})
        control.executor.pending = ("test_publish", {"draft": "different", "target": "account-b"})
        replacement = control.executor.pending_approval()
        assert "no longer pending" in await control.confirm("yes", original_id)
        assert "receipt" in await control.execute("confirm_last", {"heard_phrase": "yes"})
        assert "did not clearly" in await control.confirm("yes, publish account-a", replacement["id"])
        assert calls == []
        assert await control.confirm("yes", replacement["id"]) == "published"
        assert calls == [{"draft": "different", "target": "account-b"}]
        assert "no longer pending" in await control.confirm("yes", replacement["id"])
        control.executor.hold_for_confirmation("test_publish", {"draft": "local", "target": "account-b"})
        assert await control.confirm_local() == "published"
        assert calls[-1]["draft"] == "local"
    finally:
        await control.close()
