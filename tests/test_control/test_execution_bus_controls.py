"""Tests for UnifiedSkills catalog deduplication, Control system_control, cliphist, and type_text."""
from __future__ import annotations

import json
import subprocess
from unittest.mock import AsyncMock, Mock, patch

import pytest

from control.config import Config
from control.skills import ControlSkills, UnifiedSkills
from control.system_control import ACTIONS, SCHEMA, execute, validate
from control.tools import Executor, Result
from skills.skills import DesktopSkills


@pytest.mark.asyncio
async def test_unified_skills_prefers_desktop_and_keeps_legacy_executable(monkeypatch):
    control = ControlSkills(Config(dry_run=True))
    desktop = DesktopSkills()
    unified = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    try:
        live_names = [t["name"] for t in unified.live_declarations]
        assert len(live_names) <= 51
        assert len(live_names) == len(set(live_names))
        assert "type_text" in unified._desktop_names
        assert "lock_screen" in unified._control_names
        assert "shutdown_system" in unified._control_names
        assert "restart_system" in unified._control_names
        assert "system_power" in unified._control_names
        assert "show_widget" in unified._desktop_names

        # NeedsConfirmation / ExecutionAirlock gate must hold even when confirm=True is passed
        for power_tool in ("lock_screen", "shutdown_system", "restart_system"):
            res_hold = await unified.execute(power_tool, {"confirm": True})
            assert "needs spoken confirmation" in res_hold
            pending = control.executor.pending_approval()
            assert pending is not None
            cancel_msg = await unified.execute("cancel_system_action", {})
            assert "Cancelled" in cancel_msg
            assert control.executor.pending_approval() is None

        # execute_domain_tool / direct DesktopSkills bypass attempt with confirm=True is also blocked
        from skills.errors import SkillError
        from skills.system_power import POWER_MANAGER
        POWER_MANAGER.clear_pending()
        with patch.object(desktop, "_run", side_effect=AssertionError("must never lock")):
            for dom in ("core", "desktop"):
                with pytest.raises(SkillError):
                    await unified.execute("execute_domain_tool", {
                        "domain": dom,
                        "tool_name": "lock_screen",
                        "arguments_json": '{"confirm": true}',
                    })
            with pytest.raises(SkillError):
                await desktop.execute("lock_screen", {"confirm": True})
            held_direct = await desktop._adapter_lock_screen(confirm=True)
            assert held_direct["status"] == "error"
            POWER_MANAGER.clear_pending()

        # Legacy ControlSkills alias launch_app remains executable even though excluded from live_declarations
        assert "launch_app" not in set(live_names)
        assert "launch_app" in {t["name"] for t in unified.declarations}
        res = await unified.execute("launch_app", {"app": "nonexistent.desktop"})
        assert isinstance(res, str)

        # A model's unbound confirmation cannot select another approval domain.
        from skills.system_power import POWER_MANAGER
        with patch("widgets.backend.shell_call", return_value={"ok": True}):
            held = POWER_MANAGER.request_action("lock", confirm=False)
            try:
                with patch.object(desktop, "execute") as mock_exec:
                    conf = await unified.execute("confirm_system_action", {"heard_phrase": "yes"})
                    assert "original approval receipt" in conf
                    assert POWER_MANAGER.get_pending()["approval_id"] == held["approval_id"]
                    mock_exec.assert_not_called()
            finally:
                POWER_MANAGER.clear_pending()
    finally:
        await unified.close_agent_jobs()

@pytest.mark.asyncio
async def test_system_control_extension_unifies_both_routes_and_keeps_service_stop_gated():
    control = ControlSkills(Config())
    desktop = DesktopSkills()
    unified = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    try:
        declarations = [tool for tool in unified.declarations
                        if tool["name"] == "system_control_extension"]
        assert len(declarations) == 1
        actions = declarations[0]["parameters"]["properties"]["action"]["enum"]
        assert {"network_status", "wifi_scan", "set_default", "next"} <= set(actions)
        assert "category" not in declarations[0]["parameters"]["required"]
        live_names = {tool["name"] for tool in unified.live_declarations}
        assert "execute_domain_tool" in live_names
        assert "system_control_extension" not in live_names

        with patch("control.system_control_extension.execute",
                   return_value=Result(True, "legacy route")) as legacy:
            assert await unified.execute("system_control_extension", {
                "action": "network_status",
            }) == "legacy route"
        legacy.assert_called_once()
        native_result = {"status": "success", "players": ["mpv"]}
        with patch("skills.system_extensions.system_control_extension",
                   new=AsyncMock(return_value=native_result)) as native:
            call = {
                "domain": "desktop",
                "tool_name": "system_control_extension",
                "arguments_json": json.dumps({"category": "media", "action": "list"}),
            }
            result = await unified.execute("execute_domain_tool", call)
            assert json.loads(result) == native_result
            native.assert_awaited_once_with("media", "list", None)

            call["arguments_json"] = json.dumps({
                "category": "user_service", "action": "stop", "target": "synthetic.service",
            })
            held = await unified.execute("execute_domain_tool", call)
            assert "needs spoken confirmation" in held
            assert native.await_count == 1
            assert control.executor.pending_approval() is not None

            confirmed = await control.confirm_local()
            assert json.loads(confirmed) == native_result
            native.assert_awaited_with("user_service", "stop", "synthetic.service")
    finally:
        await unified.close_agent_jobs()


@pytest.mark.asyncio
async def test_unified_control_confirmation_checks_phrase_and_snapshotted_approval(monkeypatch):
    from control.nlu import ConfirmationDecision, NLUEngine

    control = ControlSkills(Config())
    unified = UnifiedSkills(control_skills=control)
    calls = []
    monkeypatch.setattr(
        control.executor, "_tool_test_request",
        lambda **args: calls.append(args) or Result(True, "executed"),
        raising=False,
    )
    try:
        control.executor.hold_for_confirmation("test_request", {"value": "original"})
        original = control.executor.pending_approval()

        ambiguous = await unified.confirm_approval("maybe", original["id"])
        assert "did not clearly confirm or cancel" in ambiguous
        assert control.executor.pending_approval() == original
        assert calls == []

        def replace_pending(cls, heard_phrase, **kwargs):
            assert heard_phrase == "yes"
            control.executor.pending = ("test_request", {"value": "replacement"})
            return ConfirmationDecision.AFFIRMED

        monkeypatch.setattr(NLUEngine, "evaluate_confirmation", classmethod(replace_pending))
        stale = await unified.confirm_approval("yes", original["id"])
        replacement = control.executor.pending_approval()

        assert "no longer pending" in stale
        assert replacement["id"] != original["id"]
        assert calls == []
        captured_id = replacement["id"]
        control.executor.pending = ("test_request", {"value": "newer replacement"})
        newer = control.executor.pending_approval()
        stale_receipt = await unified.confirm_approval("yes", captured_id)

        assert "no longer pending" in stale_receipt
        assert control.executor.pending_approval() == newer
        assert calls == []
    finally:
        await unified.close_agent_jobs()




def test_control_system_control_directional_window_actions():
    assert {"window_minimize", "window_move_monitor", "window_move_direction", "window_swap", "window_split", "window_resize"} <= set(ACTIONS)
    assert "direction" in SCHEMA["input_schema"]["properties"]
    assert validate("window_move_direction", direction="bogus") is not None
    assert validate("window_resize") is not None
    assert validate("window_resize", value=40, direction="invalid") is not None

    state = {
        "active": {"address": "0x100", "pid": 55, "monitor": 0, "at": [0, 0], "size": [800, 900], "workspace": {"id": 1, "name": "1"}},
        "clients": [{"address": "0x100", "pid": 55, "monitor": 0, "at": [0, 0], "size": [800, 900], "workspace": {"id": 1, "name": "1"}}],
        "monitors": [
            {"id": 0, "name": "eDP-1", "x": 0, "y": 0, "disabled": False},
            {"id": 1, "name": "DP-1", "x": 1920, "y": 0, "disabled": False},
        ],
    }
    dispatches = []
    executor = Mock()

    def query(kind):
        return Result(True, json.dumps(state[{"activewindow": "active", "clients": "clients", "monitors": "monitors"}[kind]]))

    def dispatch(lua):
        dispatches.append(lua)
        c = state["clients"][0]
        if "special:scratchpad" in lua:
            c["workspace"] = {"id": -99, "name": "special:scratchpad"}
        elif 'monitor = "DP-1"' in lua:
            c["monitor"] = 1
        elif "window.move" in lua:
            c["at"] = [960, 0]
        elif "window.swap" in lua:
            c["at"] = [0, 0]
        elif "togglesplit" in lua:
            c["size"] = [1600, 450]
        elif "window.resize" in lua:
            c["size"] = [860, 900]
        state["active"] = c.copy()
        return Result(True, "ok")

    executor._tool_hypr_query.side_effect = query
    executor._tool_hypr_dispatch.side_effect = dispatch

    assert execute(executor, "window_minimize").ok
    assert execute(executor, "window_move_monitor", target="DP-1").ok
    assert execute(executor, "window_move_direction", direction="right").ok
    assert execute(executor, "window_swap", direction="left").ok
    assert execute(executor, "window_split").ok
    assert execute(executor, "window_resize", direction="right", value=60).ok


def test_executor_clipboard_cliphist_history_and_paste_item(monkeypatch):
    executor = Executor(Config())
    monkeypatch.setattr("control.tools.shutil.which", lambda cmd: f"/usr/bin/{cmd}" if cmd in ("cliphist", "wl-copy", "wl-paste") else None)
    clipboard_bytes = {"buf": b""}

    def fake_run(argv, capture_output=False, text=False, input=None, stdout=None, stderr=None, timeout=None, env=None, check=False):
        assert check is False
        prog = argv[0]
        if prog == "cliphist" and argv[1] == "list":
            return subprocess.CompletedProcess(argv, 0, "42\talpha line\n43\tbeta line\n", "")
        if prog == "cliphist" and argv[1] == "decode":
            assert argv[2] == "42"
            return subprocess.CompletedProcess(argv, 0, b"alpha line", b"")
        if prog == "wl-copy":
            clipboard_bytes["buf"] = input or b""
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        if prog == "wl-paste":
            return subprocess.CompletedProcess(argv, 0, clipboard_bytes["buf"], b"")
        raise AssertionError(f"unexpected subprocess: {argv}")

    monkeypatch.setattr("control.tools.subprocess.run", fake_run)
    win = {"address": "0x200", "pid": 77, "class": "antigravity", "focusHistoryID": 0}
    monkeypatch.setattr(executor, "_window_geometry", lambda _target="activewindow": (win, None))
    shortcut_mock = Mock(return_value=Result(True, "ok"))
    monkeypatch.setattr(executor, "_tool_send_shortcut", shortcut_mock)

    hist = executor.call("clipboard", {"action": "history", "limit": 5})
    assert hist.ok
    assert json.loads(hist.output)["items"][0]["id"] == "42"

    pasted = executor.call("clipboard", {"action": "paste_item", "item_id": "42", "paste": True})
    assert pasted.ok
    assert json.loads(pasted.output)["verified"] is True
    shortcut_mock.assert_called_once_with("CTRL", "v", "address:0x200")


def test_executor_type_text_wayland_electron_and_terminal_without_scrollback(monkeypatch):
    executor = Executor(Config())
    win_electron = {"address": "0x300", "pid": 88, "class": "antigravity", "xwayland": False, "focusHistoryID": 0}
    monkeypatch.setattr(executor, "_window_geometry", lambda _target="activewindow": (win_electron, None))
    pasted = []
    monkeypatch.setattr("control.tools.page_text.paste_text", lambda text, paste_fn, _focused: (paste_fn(), pasted.append(text)))
    monkeypatch.setattr(executor, "_tool_send_shortcut", lambda mods, key, window: Result(True, f"{mods}+{key}@{window}"))

    res = executor.call("type_text", {"text": "hello antigravity", "press_enter": True})
    assert res.ok and pasted == ["hello antigravity"]

    # Typing into a terminal does not authorize reading its scrollback.
    win_term = {"address": "0x301", "pid": 1, "class": "foot", "xwayland": False, "focusHistoryID": 0}
    monkeypatch.setattr(executor, "_window_geometry", lambda _target="activewindow": (win_term, None))
    monkeypatch.setattr("control.tools.shutil.which", lambda cmd: "/usr/bin/tmux" if cmd == "tmux" else None)
    monkeypatch.setattr(executor, "_shell", lambda argv, input_text="": Result(True, "ok"))

    monkeypatch.setattr("control.tools.subprocess.run", Mock(side_effect=AssertionError("unexpected terminal read")))
    term_res = executor.call("type_text", {"text": "pwd"})
    assert term_res.ok
    data = json.loads(term_res.output)
    assert data["verified"] is False
