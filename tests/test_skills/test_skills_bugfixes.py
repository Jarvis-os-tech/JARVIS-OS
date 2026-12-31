"""Focused regression tests for confirmed skills/ bug fixes."""
from unittest.mock import AsyncMock

import pytest

from skills import action_verification, ground_truth, system_control


@pytest.mark.parametrize(
    ("app_class", "expected"),
    [
        ("st", True),
        ("ST", True),
        ("foot", True),
        ("kitty", True),
        ("alacritty", True),
        ("steam", False),
        ("Postman", False),
        ("RStudio", False),
        ("stremio", False),
        ("google-chrome", False),
    ],
)
def test_is_terminal_class_exact_match_for_st(app_class, expected):
    assert system_control._is_terminal_class(app_class) is expected


@pytest.mark.asyncio
async def test_type_text_allows_rich_clipboard_when_plain_text_present(monkeypatch):
    window = {"address": "0x100", "pid": 10, "class": "code", "title": "editor"}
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
            return 0, b"text/plain\ntext/html\nchromium/x-source-url\n", b""
        if args == ("/usr/bin/wl-paste", "--no-newline", "--type", "text/plain"):
            # Return previous before copy, payload after copy.
            if any(a[0] == "/usr/bin/wl-copy" for a, _ in calls):
                return 0, b"hello\nworld", b""
            return 0, b"old clipboard", b""
        return 0, b"", b""

    monkeypatch.setattr(system_control, "_subprocess_exec_bytes", fake_exec)
    res = await system_control.type_text("hello\nworld")
    assert res["status"] == "unverified_effect"
    assert res["method"] == "clipboard_paste"
    assert any(a[0] == "/usr/bin/wl-copy" and inp == b"hello\nworld" for a, inp in calls)
    assert any(a[0] == "/usr/bin/wl-copy" and inp == b"old clipboard" for a, inp in calls)


@pytest.mark.asyncio
async def test_type_text_wl_copy_failure_not_clobbered_by_restore(monkeypatch):
    window = {"address": "0x101", "pid": 11, "class": "code", "title": "editor"}
    monkeypatch.setattr(system_control, "_query_active_window", AsyncMock(return_value=window))
    monkeypatch.setattr(
        system_control.shutil,
        "which",
        lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wl-copy", "wl-paste") else None,
    )

    async def fake_exec(*args, input_bytes=None, timeout=5.0):
        if args == ("/usr/bin/wl-paste", "--list-types"):
            return 1, b"", b"Nothing is copied"
        if args[0] == "/usr/bin/wl-copy":
            return 1, b"", b"copy failed"
        raise AssertionError(f"Unexpected wl-paste restore call: {args}")

    monkeypatch.setattr(system_control, "_subprocess_exec_bytes", fake_exec)
    res = await system_control.type_text("hello\nworld")
    assert res["status"] == "error"
    assert "clipboard copy failed" in res["message"]
    assert "restoration failed" not in res["message"].lower()


@pytest.mark.asyncio
async def test_clipboard_paste_item_blocks_on_auth_prompt(monkeypatch):
    auth_win = {
        "address": "0x200",
        "pid": 20,
        "class": "polkit-gnome-authentication-agent-1",
        "title": "Authenticate",
        "floating": True,
    }
    monkeypatch.setattr(system_control, "_query_active_window", AsyncMock(return_value=auth_win))
    monkeypatch.setattr(
        system_control.shutil,
        "which",
        lambda cmd: f"/usr/bin/{cmd}" if cmd in ("cliphist", "wl-copy", "wl-paste", "wtype") else None,
    )
    monkeypatch.setattr(
        system_control,
        "_subprocess_exec_bytes",
        AsyncMock(side_effect=[
            (0, b"1\tsecret\n", b""),
            (0, b"secret", b""),
            (0, b"", b""),
            (0, b"secret", b""),
        ]),
    )
    res = await system_control.clipboard_paste_item("1")
    assert res["status"] == "blocked"
    assert res["pasted"] is False


@pytest.mark.asyncio
async def test_action_verification_distinguishes_dispatched_from_failure(monkeypatch):
    window = {"address": "0x300", "pid": 30, "class": "editor"}
    monkeypatch.setattr(ground_truth, "prepare_action_target", AsyncMock(return_value={"verified": True, "window": window, "healed": False}))
    monkeypatch.setattr(system_control, "_query_active_window", AsyncMock(return_value=window))
    owner = type("Owner", (), {"_gui_control": lambda self: object()})()

    dispatched = await action_verification.verify_adapter_action(
        owner, "input.key", {}, AsyncMock(return_value={"status": "success"})
    )
    assert dispatched["status"] == "unverified_effect"
    assert dispatched["dispatched"] is True
    assert dispatched["effect_status"] == "dispatched_without_readback"
    assert dispatched["fallback"] == "observe_if_needed"

    unknown = await action_verification.verify_adapter_action(
        owner, "input.key", {}, AsyncMock(return_value={"status": "partial"})
    )
    assert unknown["status"] == "unverified_effect"
    assert unknown["fallback"] == "use_accessibility_or_cli"


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("http://127.0.0.1:8765/", True),
        ("http://127.0.0.1:8080/input?mode=voice", True),
        ("https://127.0.0.1:8765/", False),
        ("http://localhost:8765/", False),
        ("http://127.0.0.1/", False),
        ("file:///etc/passwd", False),
        ("http://127.0.0.1@evil.com:8765/", False),
        ("javascript:alert(1)", False),
    ],
)
def test_overlay_client_loopback_validation(url, allowed):
    import ast
    from pathlib import Path
    from urllib.parse import urlparse

    source = Path("skills/overlay_client.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    fn_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_is_allowed_loopback_url")
    ns = {"urlparse": urlparse}
    exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "skills/overlay_client.py", "exec"), ns)  # noqa: S102 - execute trusted repository AST without importing GTK
    assert ns["_is_allowed_loopback_url"](url) is allowed
