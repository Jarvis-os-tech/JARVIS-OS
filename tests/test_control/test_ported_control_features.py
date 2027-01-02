"""Tests for ported control_core/OMA-JAR features and live wiring fixes."""
from __future__ import annotations

import io
import json
import socket
import time
from unittest.mock import patch

import pytest

from control import (
    appimage,
    capability_registry,
    dag_workflows,
    hypr_native,
    package_mgr,
    safe_trash,
)
from control.config import Config
from control.framework_bridge import _parse_wpctl_audio
from control.nlu import NLUEngine
from control.skills import ControlSkills, UnifiedSkills
from control.tools import Executor, Result
from skills.skills import DesktopSkills


def test_hypr_native_rust_backend_and_helpers():
    assert hypr_native.BACKEND == "rust"
    assert hypr_native.desktop_change(b"openwindow>>0x1,1,foot,Foot\n") is True
    assert hypr_native.desktop_change(b"windowtitle>>0x1\nactivelayout>>main,us\n") is False
    digest = hypr_native.frame_digest(io.BytesIO(b"frame-bytes"), b"prefix:")
    assert len(digest) == 64


def test_hypr_socket_does_not_guess_between_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.chdir(tmp_path)
    for name in ("one", "two"):
        path = tmp_path / "hypr" / name / ".socket.sock"
        path.parent.mkdir(parents=True)
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(path.relative_to(tmp_path)))
    assert hypr_native.hypr_socket_path() is None
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "two")
    assert hypr_native.hypr_socket_path() == path
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "gone")
    assert hypr_native.hypr_socket_path() is None


@pytest.mark.parametrize("workspaces", [[], [None], [{"id": 1, "windows": "unknown"}]])
def test_compose_does_not_dispatch_if_free_workspace_unknown(workspaces):
    executor = Executor(Config())
    with patch.object(executor, "_query_json", return_value=workspaces), \
            patch.object(executor, "_dispatch_lua") as dispatch:
        result = executor._tool_compose_windows([{"kind": "terminal"}] * 2)
    assert not result.ok
    dispatch.assert_not_called()


@pytest.mark.parametrize("kind,target", [("terminal", "echo '"), ("tui", '"'), ("web", "http://[")])
def test_compose_rejects_malformed_panes_before_switching(kind, target):
    executor = Executor(Config())
    with patch.object(executor, "_dispatch_lua") as dispatch:
        result = executor._tool_compose_windows([{"kind": "terminal"}, {"kind": kind, "target": target}], workspace="2")
    assert not result.ok
    dispatch.assert_not_called()


def test_capability_registry_tiers_and_mapping():
    summary = capability_registry.summary()
    assert summary["total"] >= 247
    assert "audio.volume" in capability_registry.ROUTINE
    assert "account.password" in capability_registry.HARD_DENY_VOICE
    assert capability_registry.tier_for("audio.volume") == "autonomous"
    assert capability_registry.tier_for("account.password") == "hard_deny"
    assert capability_registry.tier_for("package.install") == "reviewed"
    mapped = capability_registry.map_to_executor_call("audio.volume", "local", {"percent": 40})
    assert mapped == ("system_control", {"action": "volume_set", "value": 40})



def test_window_capabilities_keep_address_and_requested_state():
    fullscreen = capability_registry.ALL_CAPABILITIES["window.fullscreen"]
    target = "0x123"
    params = {"state": "off"}
    assert fullscreen.validate(target, params) is None
    assert capability_registry.map_to_executor_call("window.fullscreen", target, params) == (
        "system_control", {"action": "window_fullscreen", "target": target, "enabled": False},
    )
    assert capability_registry.map_to_executor_call("window.center", target, {}) == (
        "system_control", {"action": "window_center", "target": target},
    )


def test_audio_readback_requires_the_mapped_sink_tools(monkeypatch):
    monkeypatch.setattr(capability_registry, '_tool_executable_exists', lambda tool: tool != 'pactl')
    for name in ('audio.mute', 'audio.volume', 'audio.state'):
        assert not capability_registry.ALL_CAPABILITIES[name].available()


def test_capability_catalog_reports_restrictions_dependencies_and_mappings(monkeypatch):
    monkeypatch.setattr(capability_registry, "_tool_executable_exists", lambda tool: tool != "missing-tool")
    specs = {
        "safe": capability_registry.CapabilitySpec("safe", "", 0, "", tools=("ready-tool",)),
        "restricted": capability_registry.CapabilitySpec("restricted", "", 1, "", hard_deny=True),
        "missing": capability_registry.CapabilitySpec("missing", "", 0, "", tools=("missing-tool",)),
        "unmapped": capability_registry.CapabilitySpec("unmapped", "", 0, ""),
    }
    monkeypatch.setattr(capability_registry, "ALL_CAPABILITIES", specs)
    monkeypatch.setattr(capability_registry, "map_to_executor_call", lambda name, target, params: ("system_control", {}) if name == "safe" else None)
    rows = {item["id"]: item for item in capability_registry.catalog()}
    assert {name: row["status"] for name, row in rows.items()} == {
        "safe": "executable", "restricted": "restricted",
        "missing": "missing_dependencies", "unmapped": "unmapped",
    }
    assert [row["id"] for row in capability_registry.catalog(available_only=True)] == ["safe"]

def test_dag_workflows_expiry_cycle_when_and_triggers(tmp_path):
    store = dag_workflows.WorkflowStore(tmp_path / "workflows.sqlite")
    engine = dag_workflows.DAGEngine(store)

    # Cycle rejected
    with pytest.raises(dag_workflows.WorkflowError, match="cyclic_dependency"):
        dag_workflows.validate_dag([
            {"action_id": "a1", "tool": "system_query", "args": {"topic": "uptime"}, "depends_on": ["a2"]},
            {"action_id": "a2", "tool": "system_query", "args": {"topic": "os"}, "depends_on": ["a1"]},
        ])

    # Size > 32 rejected
    with pytest.raises(dag_workflows.WorkflowError, match="invalid_workflow_size"):
        dag_workflows.validate_dag([
            {"action_id": f"a{i}", "tool": "system_query", "args": {"topic": "uptime"}}
            for i in range(33)
        ])

    # Conditional DAG execution with SHA-256 review + replay protection
    plan = dag_workflows.create_plan([
        {"action_id": "s1", "tool": "system_query", "args": {"topic": "uptime"}},
        {
            "action_id": "s2",
            "tool": "system_control",
            "args": {"action": "volume_get"},
            "depends_on": ["s1"],
            "when": {"action_id": "s1", "field": "ok", "equals": False},
        },
    ], ttl_seconds=60)
    review = store.review_plan(plan)

    class FakeExec:
        def call_workflow_step(self, tool, args, cancelled):
            return Result(True, json.dumps({"ok": True, "tool": tool}))

    with pytest.raises(dag_workflows.WorkflowError, match="approval_required"):
        engine.execute_plan(plan, FakeExec(), approval_digest="bad-digest")

    res = engine.execute_plan(plan, FakeExec(), approval_digest=review["digest"])
    assert res["status"] == "succeeded"
    assert res["results"][1]["status"] == "skipped_condition"

    # Idempotency prevents replay
    with pytest.raises(dag_workflows.WorkflowError, match="already_dispatched"):
        engine.execute_plan(plan, FakeExec(), approval_digest=review["digest"])

    # Expired plan rejected
    expired_plan = dag_workflows.create_plan(
        [{"action_id": "s1", "tool": "system_query", "args": {"topic": "uptime"}}],
        ttl_seconds=1,
    )
    expired_plan["deadline_ms"] = int((time.time() - 5) * 1000)
    with pytest.raises(dag_workflows.WorkflowError, match="plan_expired"):
        store.review_plan(expired_plan)

    # Trigger validation & registration
    reg = store.register_workflow(
        "night_check",
        [{"action_id": "s1", "tool": "system_query", "args": {"topic": "uptime"}}],
        {"kind": "battery_below", "percent": 15},
    )
    assert reg["ok"] is True
    assert any(w["name"] == "night_check" for w in store.list_workflows())


def test_safe_trash_and_sha256_snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    target = tmp_path / "note.txt"
    target.write_text("v1", encoding="utf-8")

    snap = safe_trash.create_file_snapshot(target)
    target.write_text("v2", encoding="utf-8")
    undo = safe_trash.undo_file_snapshot(target)
    assert undo["ok"] is True
    assert target.read_text(encoding="utf-8") == "v1"

    with pytest.raises(safe_trash.SafeTrashError, match="stale_revision"):
        safe_trash.safe_trash(target, expected_sha256="0" * 64)

    trashed = safe_trash.safe_trash(target, expected_sha256=snap["sha256"])
    assert not target.exists()
    assert any(e["id"] == trashed["id"] for e in safe_trash.trash_list())

    restored = safe_trash.trash_restore(trashed["id"])
    assert restored["ok"] is True
    assert target.read_text(encoding="utf-8") == "v1"


def test_safe_trash_state_root_fallback_and_exdev_mismatch(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(safe_trash.Path, "home", lambda: tmp_path / "home")
    assert safe_trash._state_root() == tmp_path / "home" / ".local/state" / "jarvis"

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    target = tmp_path / "keep.txt"
    target.write_text("important", encoding="utf-8")

    def fake_rename(_src, _dst):
        raise OSError(18, "Invalid cross-device link")

    def fake_copy2(_src, dst):
        dst.write_text("corrupted", encoding="utf-8")

    monkeypatch.setattr(safe_trash.os, "rename", fake_rename)
    monkeypatch.setattr(safe_trash.shutil, "copy2", fake_copy2)
    with pytest.raises(safe_trash.SafeTrashError, match="verification failed"):
        safe_trash.safe_trash(target)
    assert target.exists()
    assert target.read_text(encoding="utf-8") == "important"
    items_dir = safe_trash.trash_root() / "items"
    assert not any(items_dir.iterdir())


def test_package_mgr_grants_and_protection(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.delenv("JARVIS_GRANTS", raising=False)
    assert package_mgr.has_install_grant() is False
    denied = package_mgr.install_package("htop")
    assert denied["ok"] is False
    assert "standing grant" in denied["message"]

    # Protected OS package removal blocked even with grant
    monkeypatch.setenv("JARVIS_GRANTS", "manage_packages_remove")
    assert package_mgr.has_remove_grant() is True
    blocked = package_mgr.remove_package("hyprland")
    assert blocked["ok"] is False
    assert "Blocked removal" in blocked["message"]


def test_appimage_path_validation(tmp_path):
    missing = appimage.appimage_info(tmp_path / "missing.AppImage")
    assert missing["ok"] is False
    bad = tmp_path / "not_elf.AppImage"
    bad.write_text("not an elf binary" * 200, encoding="utf-8")
    res = appimage.appimage_info(bad)
    assert res["ok"] is False
    assert "not a valid ELF" in res["message"]


def test_wpctl_audio_parser_handles_box_drawing():
    sample = """
PipeWire 'pipewire-0' [1.6.12, gopi@gopi, cookie:1]
Audio
 ├─ Sinks:
 │      57. alsa_output.HDMI3 [vol: 1.00]
 │  *   60. alsa_output.Speaker [vol: 0.55]
 │  
 ├─ Sources:
 │  *   62. alsa_input.Mic1 [vol: 0.38] [MUTED]
"""
    with patch("subprocess.run") as run_mock:
        run_mock.return_value.returncode = 0
        run_mock.return_value.stdout = sample
        sinks = _parse_wpctl_audio("sink")
        sources = _parse_wpctl_audio("source")
    assert len(sinks) == 2
    assert sinks[1]["id"] == 60 and sinks[1]["default"] is True and sinks[1]["volume"] == 0.55
    assert len(sources) == 1
    assert sources[0]["id"] == 62 and sources[0]["mute"] is True


@pytest.mark.asyncio
async def test_unified_skills_wires_packages_and_domain_control_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.delenv("JARVIS_GRANTS", raising=False)
    cs = ControlSkills(Config())
    ds = DesktopSkills()
    us = UnifiedSkills(control_skills=cs, desktop_skills=ds)
    try:
        assert "manage_packages" in us._control_names
        assert "manage_appimage" in us._control_names
        res = json.loads(await us.execute("manage_packages_install", {"package_name": "htop"}))
        assert res["ok"] is False and "standing grant" in res["message"]

        disc = json.loads(await us.execute("discover_domain_tools", {"domain": "desktop", "query": "manage_packages"}))
        assert any(t["name"] == "manage_packages" for t in disc["tools"])

        out = await us.execute("execute_domain_tool", {
            "domain": "desktop",
            "tool_name": "capability_catalog",
            "arguments_json": json.dumps({"query": "audio", "limit": 3}),
        })
        parsed = json.loads(out)
        assert parsed["summary"]["total"] >= 247
    finally:
        await us.close_agent_jobs()


def test_nlu_resolve_local_command():
    assert NLUEngine.resolve_local_command("turn volume up by 10") == (
        "system_control", {"action": "volume_adjust", "value": 10}
    )
    assert NLUEngine.resolve_local_command("mute audio") == (
        "system_control", {"action": "mute_set", "enabled": True}
    )
    assert NLUEngine.resolve_local_command("memory status") == (
        "system_query", {"topic": "memory"}
    )

def test_memory_and_legacy_page_tools_dispatch_with_memory_disabled(tmp_path, monkeypatch):
    config_home = tmp_path / "config"
    voice_config = config_home / "jarvis-voice" / "config.toml"
    voice_config.parent.mkdir(parents=True)
    voice_config.write_text("[memory]\nenabled = false\n", encoding="utf-8")
    memory_path = tmp_path / "memory"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("JARVIS_MEMORY_PATH", str(memory_path))

    executor = Executor(Config())
    recalled = executor.call("memory_recall", {"query": "private fact"})
    assert not recalled.ok
    assert "memory is disabled" in recalled.output
    assert "unknown tool" not in recalled.output
    assert not memory_path.exists()

    monkeypatch.setattr(executor, "_tool_read_url",
                        lambda url: Result(True, f"read {url}"))
    fetched = executor.call("fetch_web_page", {"url": "https://example.com"})
    assert fetched == Result(True, "read https://example.com")
