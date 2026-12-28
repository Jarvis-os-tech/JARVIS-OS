"""Unit tests for FrameworkBridge schema lookup, tier deduplication, and running-loop safety."""
from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from control.config import Config
from control.framework_bridge import (
    CAPABILITY_TIER,
    FrameworkBridge,
    _framework_list,
    _framework_schema,
)
from control.tools import Executor


def test_capability_tier_has_no_duplicate_keys_and_keeps_tier_2():
    bridge_path = Path(__file__).resolve().parents[2] / "control/framework_bridge.py"
    tree = ast.parse(bridge_path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CAPABILITY_TIER" for t in node.targets
        ):
            keys = [k.value for k in node.value.keys]
            assert len(keys) == len(set(keys))
            break
    else:
        pytest.fail("CAPABILITY_TIER assignment not found")

    assert CAPABILITY_TIER["network.wifi_disconnect"] == 2
    assert CAPABILITY_TIER["packages.remove"] == 2
    assert CAPABILITY_TIER["packages.clean_cache"] == 2


@pytest.mark.asyncio
async def test_get_tool_schema_returns_dotted_tool_schema():
    bridge = FrameworkBridge(Config())
    await bridge.initialize()
    schema = bridge.get_tool_schema("audio.volume_set")
    assert schema is not None
    assert schema["name"] == "framework.audio.volume_set"
    assert "parameters" in schema
    assert bridge.get_tool_schema("nonexistent.tool") is None
    assert bridge.get_tool_schema("nodot") is None


@pytest.mark.asyncio
async def test_framework_helpers_and_executor_work_inside_running_event_loop():
    dummy_exec = SimpleNamespace(dry_run=True)
    listed = _framework_list(dummy_exec)
    assert listed.ok is True
    tools = json.loads(listed.output)
    assert any(t["name"] == "audio.volume_set" for t in tools)

    schema_res = _framework_schema(dummy_exec, "audio.volume_set")
    assert schema_res.ok is True
    schema = json.loads(schema_res.output)
    assert schema["name"] == "framework.audio.volume_set"

    cfg = Config()
    cfg.dry_run = True
    executor = Executor(cfg)
    exec_list = executor._tool_framework_list()
    assert exec_list.ok is True
    exec_schema = executor._tool_framework_schema("audio.volume_set")
    assert exec_schema.ok is True
    exec_run = executor._tool_framework_execute("audio.sinks", {})
    assert exec_run.ok is True
    assert "[dry-run]" in exec_run.output


@pytest.mark.asyncio
async def test_list_tools_reports_accurate_policy_tiers():
    bridge = FrameworkBridge(Config())
    await bridge.initialize()
    tiers = {tool["name"]: tool["tier"] for tool in bridge.list_tools()}

    assert tiers["audio.sinks"] == 0
    assert tiers["files.list"] == 0
    assert tiers["audio.volume_set"] == 1
    assert tiers["files.delete"] == 2
    assert tiers["files.mount"] == 2
    assert tiers["packages.remove"] == 2
    assert tiers["network.wifi_disconnect"] == 2


@pytest.mark.asyncio
async def test_execute_enforces_tier2_confirmation_and_forbidden_precedence(monkeypatch):
    from unittest.mock import AsyncMock

    from control.security import TIER_FORBIDDEN, get_admin_tier

    cfg = Config()
    cfg.dry_run = False
    bridge = FrameworkBridge(cfg)
    await bridge.initialize()
    mock_dispatch = AsyncMock(return_value="should-not-run")
    monkeypatch.setattr(bridge._dispatcher, "execute", mock_dispatch)

    for tool_name, args in [
        ("files.delete", {"path": "/tmp/does_not_exist"}),
        ("packages.clean_cache", {"keep": 0}),
        ("network.wifi_disconnect", {}),
    ]:
        res = await bridge.execute(tool_name, args, dry_run=False)
        assert res.ok is False
        assert "Needs confirmation" in res.output

    # Executor wrapper path enforces confirmation and /etc/passwd deny_patterns precedence
    executor = Executor(cfg)
    res_confirm = executor._tool_framework_execute("files.delete", {"path": "/tmp/does_not_exist"})
    assert res_confirm.ok is False
    assert "Needs confirmation" in res_confirm.output

    res_denied = executor._tool_framework_execute("files.delete", {"path": "/etc/passwd"})
    assert res_denied.ok is False
    assert "Policy denied" in res_denied.output

    # TIER_FORBIDDEN must override confirm_patterns / NeedsConfirmation
    monkeypatch.setitem(CAPABILITY_TIER, "power.poweroff", TIER_FORBIDDEN)
    res_forbidden = await bridge.execute("power.poweroff", {}, dry_run=False)
    assert res_forbidden.ok is False
    assert "Policy denied" in res_forbidden.output

    mock_dispatch.assert_not_awaited()

    # Regression guards for get_admin_tier
    assert get_admin_tier("framework:files.delete") == 2
    assert get_admin_tier("framework:framework:files.delete") == TIER_FORBIDDEN
    assert get_admin_tier("power.lock") == 0
