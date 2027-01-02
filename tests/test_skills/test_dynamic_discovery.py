"""Unit tests for dynamic desktop discovery, wl-copy handling, type_text fallback, and control_theme."""
from __future__ import annotations

import asyncio
import sys
import types
from unittest.mock import AsyncMock

import pytest

from skills import system_control
from skills.skills import DesktopSkills


def _patch_registry(monkeypatch, suggest_fn):
    fake_mod = types.ModuleType("control.capability_registry")
    if suggest_fn is not None:
        fake_mod.suggest_capabilities = suggest_fn
    monkeypatch.setitem(sys.modules, "control.capability_registry", fake_mod)


# ── _adapter_discover_domain_tools (skills/skills.py) ─────────────────

@pytest.mark.asyncio
async def test_discover_desktop_theme_returns_tool_and_capability(monkeypatch):
    def fake_suggest(query, limit=5):
        assert query == "theme"
        assert limit == 5
        return [{"id": "omarchy.theme", "description": "Switch Omarchy theme", "tier": "safe", "score": 10}]

    _patch_registry(monkeypatch, fake_suggest)
    skills = DesktopSkills()
    res = await skills._adapter_discover_domain_tools("desktop", query="theme", limit=10)

    assert res["status"] == "success"
    assert res["domain"] == "desktop"
    assert "control_theme" in {item["name"] for item in res["tools"]}
    assert "omarchy.theme" in {item["id"] for item in res["capabilities"]}
    assert "total_matches" in res
    assert "truncated" in res
    assert "execution" in res


@pytest.mark.asyncio
async def test_discover_desktop_unrelated_query_returns_empty_capabilities(monkeypatch):
    _patch_registry(monkeypatch, lambda query, limit=5: [])
    skills = DesktopSkills()
    res = await skills._adapter_discover_domain_tools("desktop", query="zzzznonexistenttoken999", limit=5)

    assert res["status"] == "success"
    assert res["tools"] == []
    assert res["capabilities"] == []
    assert res["total_matches"] == 0
    assert res["truncated"] is False


@pytest.mark.asyncio
async def test_discover_desktop_missing_suggest_capabilities_degrades_gracefully(monkeypatch):
    _patch_registry(monkeypatch, None)
    skills = DesktopSkills()
    res = await skills._adapter_discover_domain_tools("desktop", query="theme", limit=5)

    assert res["status"] == "success"
    assert "control_theme" in {item["name"] for item in res["tools"]}
    assert res["capabilities"] == []


@pytest.mark.asyncio
async def test_discover_empty_or_non_desktop_skips_capability_lookup(monkeypatch):
    called = []
    _patch_registry(monkeypatch, lambda query, limit=5: called.append((query, limit)) or [])
    skills = DesktopSkills()

    empty_res = await skills._adapter_discover_domain_tools("desktop", query="   ", limit=5)
    assert "capabilities" not in empty_res

    mem_res = await skills._adapter_discover_domain_tools("memory", query="theme", limit=5)
    assert "capabilities" not in mem_res
    assert called == []


# ── _subprocess_exec_bytes (skills/system_control.py) ─────────────────

@pytest.mark.asyncio
async def test_subprocess_exec_bytes_wl_copy_avoids_pipes_and_reads_stderr(monkeypatch):
    captured = {}

    class FakeProc:
        returncode = 1

        async def communicate(self, input_bytes=None):
            assert input_bytes == b"hello"
            captured["stderr"].write(b"wl-copy error detail")
            captured["stderr"].flush()
            return None, None

    async def fake_spawn(*args, **kwargs):
        captured.update(kwargs)
        return FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_spawn)
    rc, out, err = await system_control._subprocess_exec_bytes("/usr/bin/wl-copy", "--", input_bytes=b"hello")

    assert rc == 1
    assert out == b""
    assert err == b"wl-copy error detail"
    assert captured["stdout"] == asyncio.subprocess.DEVNULL
    assert captured["stderr"] != asyncio.subprocess.PIPE


@pytest.mark.asyncio
async def test_subprocess_exec_bytes_non_wl_copy_keeps_pipes(monkeypatch):
    captured = {}

    class FakeProc:
        returncode = 0

        async def communicate(self, input_bytes=None):
            return b"stdout-data", b"stderr-data"

    async def fake_spawn(*args, **kwargs):
        captured.update(kwargs)
        return FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_spawn)
    rc, out, err = await system_control._subprocess_exec_bytes("/usr/bin/wl-paste", "--list-types")

    assert (rc, out, err) == (0, b"stdout-data", b"stderr-data")
    assert captured["stdout"] == asyncio.subprocess.PIPE
    assert captured["stderr"] == asyncio.subprocess.PIPE


# ── type_text (skills/system_control.py) ──────────────────────────────

@pytest.mark.asyncio
async def test_type_text_ascii_falls_back_to_direct_when_wl_copy_fails(monkeypatch):
    window = {"address": "0x501", "pid": 51, "class": "code", "title": "Editor", "xwayland": False}
    monkeypatch.setattr(system_control, "_query_active_window", AsyncMock(return_value=window))
    monkeypatch.setattr(
        system_control.shutil,
        "which",
        lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wl-copy", "wl-paste") else None,
    )

    calls = []

    async def fake_exec(*args, input_bytes=None, timeout=5.0):
        calls.append((args, input_bytes))
        if args == ("/usr/bin/wl-paste", "--list-types"):
            return 1, b"", b"Nothing is copied"
        if args[0] == "/usr/bin/wl-copy":
            return 1, b"", b"command timed out"
        return 0, b"", b""

    monkeypatch.setattr(system_control, "_subprocess_exec_bytes", fake_exec)
    res = await system_control.type_text("hello world")

    assert res["status"] == "unverified_effect"
    assert res["dispatched"] is True
    assert res["method"] == "typed"
    assert not any(a[-1] == "v" for a, _ in calls)
    assert any("wayland_keyboard.py" in str(a) and inp == b"hello world" for a, inp in calls)
    assert not any(a == ("/usr/bin/wl-copy", "--clear") for a, _ in calls)


@pytest.mark.asyncio
async def test_type_text_multiline_fails_cleanly_when_wl_copy_fails(monkeypatch):
    window = {"address": "0x502", "pid": 52, "class": "code", "title": "Editor", "xwayland": False}
    monkeypatch.setattr(system_control, "_query_active_window", AsyncMock(return_value=window))
    monkeypatch.setattr(
        system_control.shutil,
        "which",
        lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wl-copy", "wl-paste") else None,
    )

    calls = []

    async def fake_exec(*args, input_bytes=None, timeout=5.0):
        calls.append(args)
        if args == ("/usr/bin/wl-paste", "--list-types"):
            return 1, b"", b"Nothing is copied"
        if args[0] == "/usr/bin/wl-copy":
            return 1, b"", b"copy rejected"
        return 0, b"", b""

    monkeypatch.setattr(system_control, "_subprocess_exec_bytes", fake_exec)
    res = await system_control.type_text("line 1\nline 2", press_enter=True)

    assert res["status"] == "error"
    assert res["dispatched"] is False
    assert "clipboard copy failed" in res["message"]
    assert not any("wayland_keyboard.py" in str(a) for a in calls)
    assert not any(a[-1] in ("v", "Return") for a in calls)


@pytest.mark.asyncio
async def test_type_text_ascii_reports_error_when_wl_copy_and_direct_both_fail(monkeypatch):
    window = {"address": "0x503", "pid": 53, "class": "code", "title": "Editor", "xwayland": False}
    monkeypatch.setattr(system_control, "_query_active_window", AsyncMock(return_value=window))
    monkeypatch.setattr(
        system_control.shutil,
        "which",
        lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wl-copy", "wl-paste") else None,
    )

    async def fake_exec(*args, input_bytes=None, timeout=5.0):
        if args == ("/usr/bin/wl-paste", "--list-types"):
            return 1, b"", b"Nothing is copied"
        return 1, b"", b"failed"

    monkeypatch.setattr(system_control, "_subprocess_exec_bytes", fake_exec)
    res = await system_control.type_text("hello")

    assert res["status"] == "error"
    assert res["verified"] is False
    assert res["partial"] is True
    assert "text delivery failed" in res["message"]


# ── control_theme (skills/system_control.py) ──────────────────────────

@pytest.mark.asyncio
async def test_control_theme_cycle_next_prev_and_previous(monkeypatch):
    monkeypatch.setattr(system_control, "get_control_panel_script", lambda name: "/mock/system-control.sh")
    monkeypatch.setattr(system_control.shutil, "which", lambda name, *, path=None: f"/usr/bin/{name}")
    runner = AsyncMock(side_effect=[
        (0, "Nord\nTokyo Night\nGruvbox", ""),  # list
        (0, "Nord", ""),                        # get
        (0, "Nord\nTokyo Night\nGruvbox", ""),  # list inside set
        (0, "", ""),                            # theme-set Tokyo Night
        (0, "Tokyo Night", ""),                 # readback
    ])
    monkeypatch.setattr(system_control, "_run_command", runner)

    nxt = await system_control.control_theme("next")
    assert nxt["status"] == "success"
    assert nxt["current"] == "Tokyo Night"
    assert nxt["verified"] is True

    runner.side_effect = [
        (0, "Nord\nTokyo Night\nGruvbox", ""),  # list
        (0, "Nord", ""),                        # get
        (0, "Nord\nTokyo Night\nGruvbox", ""),  # list inside set
        (0, "", ""),                            # theme-set Gruvbox
        (0, "Gruvbox", ""),                     # readback
    ]
    prev = await system_control.control_theme("previous")
    assert prev["status"] == "success"
    assert prev["current"] == "Gruvbox"
    assert prev["verified"] is True


@pytest.mark.asyncio
async def test_control_theme_unchanged_when_single_theme_cycled(monkeypatch):
    monkeypatch.setattr(system_control, "get_control_panel_script", lambda name: "/mock/system-control.sh")
    monkeypatch.setattr(system_control.shutil, "which", lambda name, *, path=None: f"/usr/bin/{name}")
    runner = AsyncMock(side_effect=[
        (0, "Nord", ""),  # list
        (0, "Nord", ""),  # get
    ])
    monkeypatch.setattr(system_control, "_run_command", runner)

    res = await system_control.control_theme("next")
    assert res["status"] == "success"
    assert res["verified"] is True
    assert res["unchanged"] is True
    assert res["current"] == "Nord"
    assert not any("theme-set" in call.args for call in runner.call_args_list)


@pytest.mark.asyncio
async def test_control_theme_rejects_unknown_and_control_chars(monkeypatch):
    monkeypatch.setattr(system_control, "get_control_panel_script", lambda name: "/mock/system-control.sh")
    monkeypatch.setattr(system_control.shutil, "which", lambda name, *, path=None: f"/usr/bin/{name}")
    runner = AsyncMock(return_value=(0, "Nord\nTokyo Night", ""))
    monkeypatch.setattr(system_control, "_run_command", runner)

    unknown = await system_control.control_theme("set", "nonexistent-theme")
    assert unknown["status"] == "error"
    assert unknown["verified"] is False

    bad_action = await system_control.control_theme("spin")
    assert bad_action["status"] == "error"

    ctrl = await system_control.control_theme("set", "Nord\nrm -rf /")
    assert ctrl["status"] == "error"
    assert not any("theme-set" in call.args for call in runner.call_args_list)
