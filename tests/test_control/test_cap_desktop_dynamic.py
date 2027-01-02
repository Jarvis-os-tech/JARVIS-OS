"""Tests for dynamic desktop/Omarchy capabilities, normalization, and catalog tools."""
from __future__ import annotations

import json
from unittest.mock import Mock

from control.cap_desktop import (
    _has_control_chars,
    _normalize_theme_key,
    _resolve_theme_target,
    execute,
)
from control.config import Config
from control.omarchy_skill import ROUTING
from control.tools import Executor, Result, normalise_omarchy


def _mock_executor(*outputs: str) -> Mock:
    obj = Mock()
    obj._shell.side_effect = [Result(True, value) for value in outputs]
    return obj


# --- _has_control_chars ---

def test_has_control_chars_positive_and_negative():
    assert _has_control_chars("Tokyo\nNight") is True
    assert _has_control_chars("bad\x00name") is True
    assert _has_control_chars("ansi\x1b[31m") is True
    assert _has_control_chars("del\x7f") is True


def test_has_control_chars_allows_plain_strings():
    assert _has_control_chars("Tokyo Night") is False
    assert _has_control_chars("first-app") is False
    assert _has_control_chars("/home/user/bg.png") is False


# --- _normalize_theme_key ---

def test_normalize_theme_key_collapses_case_spaces_and_separators():
    assert _normalize_theme_key("Tokyo Night") == "tokyo night"
    assert _normalize_theme_key("tokyo-night") == "tokyo night"
    assert _normalize_theme_key("  TOKYO__Night  ") == "tokyo night"


def test_normalize_theme_key_preserves_distinct_names():
    assert _normalize_theme_key("Tokyo Night") != _normalize_theme_key("Tokyo")
    assert _normalize_theme_key("Catppuccin") != _normalize_theme_key("Catppuccin Latte")


# --- _resolve_theme_target ---

def test_resolve_theme_target_cycles_next_prev_and_wraps():
    listed = "Catppuccin\nJarvis\nTokyo Night"
    assert _resolve_theme_target("next", listed, "Jarvis") == ("Tokyo Night", "Jarvis")
    assert _resolve_theme_target("next", listed, "Tokyo Night") == ("Catppuccin", "Tokyo Night")
    assert _resolve_theme_target("prev", listed, "Catppuccin") == ("Tokyo Night", "Catppuccin")
    assert _resolve_theme_target("previous", listed, "Jarvis") == ("Catppuccin", "Jarvis")


def test_resolve_theme_target_handles_normalized_exact_unchanged_and_errors():
    listed = "Catppuccin\nTokyo Night"
    assert _resolve_theme_target("tokyo-night", listed, "Catppuccin") == ("Tokyo Night", "Catppuccin")
    assert _resolve_theme_target("tokyo night", listed, "Tokyo Night") == (None, "Tokyo Night")
    assert _resolve_theme_target("next", "Solo Theme", "Solo Theme") == (None, "Solo Theme")
    try:
        _resolve_theme_target("next", "   \n  ", "Jarvis")
    except ValueError as exc:
        assert "no installed themes" in str(exc)
    else:
        raise AssertionError("expected ValueError for empty theme list")


# --- omarchy.theme ---

def test_omarchy_theme_set_normalizes_and_verifies_readback():
    ex = _mock_executor("Catppuccin\nTokyo Night", "Catppuccin", "", "tokyo-night")
    res = execute(ex, "omarchy.theme", "tokyo-night", {})
    assert res.ok
    data = json.loads(res.output)
    assert data == {"status": "changed", "verified": True, "theme": "tokyo-night"}
    assert ex._shell.call_args_list[2].args[0] == ["omarchy", "theme", "set", "Tokyo Night"]


def test_omarchy_theme_unchanged_skips_set():
    ex = _mock_executor("Catppuccin\nTokyo Night", "Tokyo Night")
    res = execute(ex, "omarchy.theme", "tokyo-night", {})
    assert res.ok
    assert json.loads(res.output) == {"status": "unchanged", "verified": True, "theme": "Tokyo Night"}
    assert ex._shell.call_count == 2


def test_omarchy_theme_next_and_prev_cycle_and_verify():
    ex_next = _mock_executor("Catppuccin\nJarvis\nTokyo Night", "Tokyo Night", "", "Catppuccin")
    res_next = execute(ex_next, "omarchy.theme", "next", {})
    assert res_next.ok
    assert json.loads(res_next.output) == {"status": "changed", "verified": True, "theme": "Catppuccin"}
    assert ex_next._shell.call_args_list[2].args[0] == ["omarchy", "theme", "set", "Catppuccin"]

    ex_prev = _mock_executor("Catppuccin\nJarvis\nTokyo Night", "Catppuccin", "", "Tokyo Night")
    res_prev = execute(ex_prev, "omarchy.theme", "previous", {})
    assert res_prev.ok
    assert json.loads(res_prev.output) == {"status": "changed", "verified": True, "theme": "Tokyo Night"}
    assert ex_prev._shell.call_args_list[2].args[0] == ["omarchy", "theme", "set", "Tokyo Night"]


def test_omarchy_theme_rejects_control_chars_flags_and_prefix_readback():
    for bad in ("", "   ", "-h", "Tokyo\nNight", "Tokyo\x1b[0m", "x" * 129):
        ex = _mock_executor()
        res = execute(ex, "omarchy.theme", bad, {})
        assert not res.ok
        ex._shell.assert_not_called()

    # Readback "Tokyo Night Dark" must not pass for desired "Tokyo Night".
    ex = _mock_executor("Catppuccin\nTokyo Night", "Catppuccin", "", "Tokyo Night Dark")
    res = execute(ex, "omarchy.theme", "Tokyo Night", {})
    assert not res.ok and "not verified" in res.output


# --- omarchy.themes ---

def test_omarchy_themes_returns_list_and_rejects_empty():
    ex_ok = _mock_executor("Catppuccin\nTokyo Night")
    res_ok = execute(ex_ok, "omarchy.themes", "local", {})
    assert res_ok.ok and "Tokyo Night" in res_ok.output

    ex_empty = _mock_executor("   \n  ")
    res_empty = execute(ex_empty, "omarchy.themes", "local", {})
    assert not res_empty.ok and "no installed themes" in res_empty.output


# --- omarchy.wallpaper ---

def test_omarchy_wallpaper_accepts_existing_supported_file(tmp_path):
    img = tmp_path / "wallpaper.PNG"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    ex = _mock_executor("applied")
    res = execute(ex, "omarchy.wallpaper", str(img), {})
    assert res.ok
    assert json.loads(res.output) == {"status": "dispatched", "verified": False, "target": str(img), "output": "applied"}
    ex._shell.assert_called_once_with(["omarchy", "theme", "bg", "set", str(img)], timeout=6, limit=16000)


def test_omarchy_wallpaper_rejects_relative_missing_control_and_bad_ext(tmp_path):
    txt = tmp_path / "notes.txt"
    txt.write_text("not an image", encoding="utf-8")
    ex = _mock_executor()
    for bad in ("relative.png", str(tmp_path / "missing.png"), str(txt), f"{tmp_path}/bad\n.png"):
        res = execute(ex, "omarchy.wallpaper", bad, {})
        assert not res.ok
    ex._shell.assert_not_called()


# --- omarchy.menu / bar / dock / layout / dnd ---

def test_omarchy_menu_supports_on_off_toggle_and_rejects_invalid():
    for target, subcmd in (("on", "summon"), ("off", "close"), ("toggle", "toggle")):
        ex = _mock_executor("")
        res = execute(ex, "omarchy.menu", target, {})
        assert res.ok
        ex._shell.assert_called_once_with(["omarchy", "menu", subcmd], timeout=6, limit=16000)

    ex_bad = _mock_executor()
    assert not execute(ex_bad, "omarchy.menu", "refresh", {}).ok
    assert not execute(ex_bad, "omarchy.menu", "on\n", {}).ok
    ex_bad._shell.assert_not_called()


def test_omarchy_bar_dock_layout_and_dnd_validate_strictly():
    ex_ok = _mock_executor("", "", "", "ok")
    assert execute(ex_ok, "omarchy.bar", "bottom", {}).ok
    assert execute(ex_ok, "omarchy.dock", "first-app", {}).ok
    assert execute(ex_ok, "omarchy.layout", "scrolling", {}).ok
    assert execute(ex_ok, "omarchy.dnd", "toggle", {}).ok

    ex_bad = _mock_executor()
    assert not execute(ex_bad, "omarchy.bar", "center", {}).ok
    assert not execute(ex_bad, "omarchy.dock", "invisible", {}).ok
    assert not execute(ex_bad, "omarchy.layout", "master", {}).ok
    assert not execute(ex_bad, "omarchy.dnd", "silent", {}).ok
    assert not execute(ex_bad, "notification.dnd", "local", {"state": ["on"]}).ok
    ex_bad._shell.assert_not_called()


# --- normalise_omarchy ---

def test_normalise_omarchy_strips_prefix_and_repairs_hyphenated_routes():
    argv, err = normalise_omarchy("omarchy omarchy theme list")
    assert err is None and argv == ["theme", "list"]

    argv, err = normalise_omarchy("launch-or-focus webapp x https://x.com")
    assert err is None and argv == ["launch", "or", "focus", "webapp", "x", "https://x.com"]


def test_normalise_omarchy_rejects_bad_types_control_chars_placeholders_and_browser_url():
    assert normalise_omarchy(None)[1] == "command must be a string"  # type: ignore[arg-type]
    assert "control characters" in (normalise_omarchy("theme set\nCatppuccin")[1] or "")
    assert "empty" in (normalise_omarchy("omarchy")[1] or "")
    assert "placeholder" in (normalise_omarchy("theme set <theme-name>")[1] or "")
    assert "open_page" in (normalise_omarchy("launch browser https://example.com")[1] or "")
    assert "could not parse" in (normalise_omarchy('theme set "unclosed')[1] or "")


# --- _tool_omarchy_cli ---

def test_tool_omarchy_cli_executes_argv_and_handles_null_client_fields(monkeypatch):
    ex = Executor(Config())
    monkeypatch.setattr(ex, "_shell", lambda argv, **_kw: Result(True, f"ran:{argv!r}"))
    res = ex._tool_omarchy_cli("omarchy theme list")
    assert res.ok and "['omarchy', 'theme', 'list']" in res.output

    monkeypatch.setattr(ex, "_query_json", lambda _kind: [
        {"address": "0x1", "class": None, "initialClass": None, "initialTitle": None, "title": None}
    ])
    monkeypatch.setattr(ex, "_tool_open_page", lambda url, read=False: Result(True, f"opened:{url}:{read}"))
    res_web = ex._tool_omarchy_cli("launch-or-focus webapp ex https://example.com")
    assert res_web.ok and res_web.output == "opened:https://example.com:False"


def test_tool_omarchy_cli_rejects_invalid_command_before_shell(monkeypatch):
    ex = Executor(Config())
    called = []
    monkeypatch.setattr(ex, "_shell", lambda argv, **_kw: called.append(argv) or Result(True, ""))
    res = ex._tool_omarchy_cli("theme set\nBad")
    assert not res.ok and "control characters" in res.output
    assert called == []


# --- _tool_type_text ---

def test_tool_type_text_does_not_misclassify_steam_as_terminal(monkeypatch):
    ex = Executor(Config())
    sent = []
    monkeypatch.setattr(ex, "_window_geometry", lambda _q: ({"address": "0x2", "pid": 42, "class": "steam"}, ""))
    monkeypatch.setattr(ex, "_shell", lambda argv, **_kw: sent.append(argv) or Result(True, "ok"))
    monkeypatch.setattr(ex, "_tool_send_shortcut", lambda mods, key, win: sent.append((mods, key, win)) or Result(True, "ok"))
    res = ex._tool_type_text("line1\nline2", press_enter=True)
    assert res.ok
    assert ("", "Return", "address:0x2") in sent


def test_tool_type_text_still_blocks_multiline_and_enter_in_st_terminal(monkeypatch):
    ex = Executor(Config())
    monkeypatch.setattr(ex, "_window_geometry", lambda _q: ({"address": "0x3", "pid": 99, "class": "st-256color"}, ""))
    assert not ex._tool_type_text("line1\nline2").ok
    assert not ex._tool_type_text("echo hi", press_enter=True).ok


# --- _tool_capability_run ---

def test_tool_capability_run_dispatches_and_redacts_output(monkeypatch):
    monkeypatch.setattr("control.capability_registry._tool_executable_exists",
                        lambda tool: tool in {"env", "../share/omarchy/bin/omarchy", "omarchy"})
    ex = Executor(Config())
    outputs = iter([
        Result(True, "Catppuccin\nTokyo Night"),
        Result(True, "Catppuccin"),
        Result(True, ""),
        Result(True, "Tokyo Night"),
    ])
    monkeypatch.setattr(ex, "_shell", lambda *_a, **_kw: next(outputs))
    res = ex._tool_capability_run("omarchy.theme", "Tokyo Night", {})
    assert res.ok and json.loads(res.output)["theme"] == "Tokyo Night"


def test_tool_capability_run_handles_missing_handler_and_invalid_request(monkeypatch):
    monkeypatch.setattr("control.capability_registry._tool_executable_exists", lambda tool: tool in {"omarchy", "pactl"})
    ex = Executor(Config())
    res_bad = ex._tool_capability_run("does.not.exist", "local", {})
    assert not res_bad.ok

    # Capability exists in registry but has no direct handler.
    res_no_handler = ex._tool_capability_run("audio.state", "local", {})
    assert not res_no_handler.ok and "no direct handler" in res_no_handler.output


# --- _tool_capability_catalog ---

def test_tool_capability_catalog_filters_and_reports_summary():
    ex = Executor(Config())
    res = ex._tool_capability_catalog(query="theme", limit=10)
    assert res.ok
    data = json.loads(res.output)
    assert data["summary"]["total"] > 0
    ids = {row["id"] for row in data["capabilities"]}
    assert "omarchy.theme" in ids
    assert all("tier" in row for row in data["capabilities"])


def test_tool_capability_catalog_validates_inputs_and_clamps_limit():
    ex = Executor(Config())
    assert not ex._tool_capability_catalog(query=123).ok  # type: ignore[arg-type]
    assert not ex._tool_capability_catalog(tier="bogus").ok
    assert not ex._tool_capability_catalog(tier=None).ok  # type: ignore[arg-type]
    assert not ex._tool_capability_catalog(limit=True).ok  # type: ignore[arg-type]
    assert not ex._tool_capability_catalog(limit="5").ok  # type: ignore[arg-type]

    clamped = ex._tool_capability_catalog(query="theme", limit=0)
    assert clamped.ok and len(json.loads(clamped.output)["capabilities"]) == 1


# --- omarchy_skill.ROUTING ---

def test_omarchy_skill_routing_encourages_dynamic_discovery():
    assert "capability_catalog" in ROUTING
    assert "capability_run" in ROUTING
    assert "omarchy_help" in ROUTING
    assert "Never claim" in ROUTING
