"""Unit tests for jarvis_framework.apis.hyprland.HyprlandClient dispatch & deduplication."""
from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from jarvis_framework.apis.hyprland import (
    HyprlandClient,
    HyprMonitor,
    HyprWindow,
    HyprWorkspace,
)


def test_hyprland_client_has_no_duplicate_method_definitions():
    path = Path(__file__).resolve().parents[2] / "jarvis_framework/apis/hyprland.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HyprlandClient"
    )
    methods = [
        n.name for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    assert len(methods) == len(set(methods))


@pytest.mark.asyncio
async def test_hyprland_client_real_dispatch_commands():
    client = HyprlandClient(instance_signature="test")
    mock_send = AsyncMock(return_value="ok")
    client._send_command = mock_send

    assert await client.workspace("2") == "ok"
    assert await client.workspace_next() == "ok"
    assert await client.workspace_prev() == "ok"
    assert await client.move_focus("l") == "ok"
    assert await client.focus_window("0x1234") == "ok"
    assert await client.focus_window("address:0x5678") == "ok"
    assert await client.toggle_floating("0x1234") == "ok"

    commands = [call.args[0] for call in mock_send.await_args_list]
    assert commands == [
        "dispatch workspace 2",
        "dispatch workspace e+1",
        "dispatch workspace e-1",
        "dispatch movefocus l",
        "dispatch focuswindow address:0x1234",
        "dispatch focuswindow address:0x5678",
        "dispatch togglefloating address:0x1234",
    ]


@pytest.mark.asyncio
async def test_window_dispatch_preserves_one_targeted_lua_argument(monkeypatch):
    client = HyprlandClient(instance_signature="test")
    proc = AsyncMock(returncode=0)
    proc.communicate.return_value = (b"ok\n", b"")
    spawn = AsyncMock(return_value=proc)
    monkeypatch.setattr("asyncio.create_subprocess_exec", spawn)

    assert await client.close_window("0xABC") == "ok"
    assert await client.move_window("address:0xabc", -30, 0) == "ok"
    assert await client.resize_window("0xabc", 800, 600) == "ok"
    assert await client.move_to_workspace("0xabc", "3") == "ok"
    assert await client.move_to_workspace("0xabc", "special:scratchpad") == "ok"
    assert await client.toggle_fullscreen("address:0xabc") == "ok"
    assert await client.pin_window("0xabc") == "ok"

    target = 'window = assert(hl.get_window("address:0xabc"), "window not found")'
    expected = [
        f"hl.dsp.window.close({{ {target} }})",
        f"hl.dsp.window.move({{ x = -30, y = 0, relative = false, {target} }})",
        f"hl.dsp.window.resize({{ x = 800, y = 600, relative = false, {target} }})",
        f'hl.dsp.window.move({{ workspace = "3", follow = false, {target} }})',
        f'hl.dsp.window.move({{ workspace = "special:scratchpad", follow = false, {target} }})',
        f'hl.dsp.window.fullscreen({{ mode = "fullscreen", action = "toggle", {target} }})',
        f'hl.dsp.window.pin({{ action = "enable", {target} }})',
    ]
    assert [call.args for call in spawn.await_args_list] == [
        ("hyprctl", "dispatch", lua) for lua in expected
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("method, args", [
    ("close_window", ("",)),
    ("close_window", ("address:0x000",)),
    ("toggle_fullscreen", ("activewindow",)),
    ("pin_window", ('0x123"), hl.dsp.window.close()',)),
    ("move_window", ("address:address:0xabc", 10, 20)),
    ("move_window", ("0xabc", "0, window = nil", 20)),
    ("resize_window", ("0xabc", 0, 600)),
    ("resize_window", ("0xabc", 800, True)),
    ("move_to_workspace", ("0xabc", "0")),
    ("move_to_workspace", ("0xabc", '3", window = "activewindow')),
])
async def test_invalid_window_dispatch_never_runs(method, args):
    client = HyprlandClient(instance_signature="test")
    client._send_command = AsyncMock()
    with pytest.raises(ValueError):
        await getattr(client, method)(*args)
    client._send_command.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("code, reply", [(0, b"warning: window not found"), (7, b"error: window not found")])
async def test_missing_window_fails_without_focused_retry(monkeypatch, code, reply):
    client = HyprlandClient(instance_signature="test")
    proc = AsyncMock(returncode=code)
    proc.communicate.return_value = (reply, b"")
    spawn = AsyncMock(return_value=proc)
    monkeypatch.setattr("asyncio.create_subprocess_exec", spawn)

    with pytest.raises(RuntimeError, match="window not found"):
        await client.toggle_fullscreen("0xabc")
    spawn.assert_awaited_once()


@pytest.mark.asyncio
async def test_hyprland_client_get_monitors_and_queries():
    import json

    client = HyprlandClient(instance_signature="test")

    monitor_payload = [
        {
            "id": 0,
            "name": "eDP-1",
            "description": "Built-in Display",
            "make": "BOE",
            "model": "0x095F",
            "width": 1920,
            "height": 1080,
            "refreshRate": 60.001,
            "x": 0,
            "y": 0,
            "activeWorkspace": {"id": 1, "name": "1"},
            "specialWorkspace": {"id": 0, "name": ""},
            "reserved": [0, 32, 0, 0],
            "scale": 1.0,
            "transform": 0,
            "focused": True,
            "availableModes": ["1920x1080@60.00Hz"],
        }
    ]
    workspace_payload = {
        "id": 1,
        "name": "1",
        "monitor": "eDP-1",
        "monitorID": 0,
        "windows": 2,
        "hasfullscreen": False,
        "lastwindow": "0xabc",
        "lastwindowtitle": "Terminal",
    }
    window_payload = {
        "address": "0xabc",
        "mapped": True,
        "hidden": False,
        "visible": True,
        "acceptsInput": True,
        "at": [10, 40],
        "size": [800, 600],
        "workspace": {"id": 1, "name": "1"},
        "floating": False,
        "monitor": 0,
        "class": "foot",
        "title": "Terminal",
        "initialClass": "foot",
        "initialTitle": "foot",
        "pid": 1234,
        "xwayland": False,
        "pinned": False,
        "pinFullscreened": False,
        "fullscreen": 0,
        "fullscreenClient": 0,
        "fullscreenHandler": "none",
        "allowedOverFullscreen": False,
        "grouped": [],
        "tags": [],
        "swallowing": "0x0",
        "focusHistoryID": 0,
        "inhibitingIdle": False,
    }

    responses = {
        "j/monitors": json.dumps([]),
        "j/workspaces": json.dumps([workspace_payload]),
        "j/clients": json.dumps([window_payload]),
        "j/activewindow": json.dumps({"address": "0x0"}),
        "j/activeworkspace": json.dumps(workspace_payload),
        "j/version": json.dumps({"branch": "main", "commit": "abc123"}),
    }

    async def fake_send(cmd: str) -> str:
        return responses[cmd]

    client._send_command = AsyncMock(side_effect=fake_send)
    assert await client.get_monitors() == []

    responses["j/monitors"] = json.dumps(monitor_payload)
    monitors = await client.get_monitors()
    assert len(monitors) == 1
    assert isinstance(monitors[0], HyprMonitor)
    assert monitors[0].name == "eDP-1"
    assert monitors[0].refresh_rate == 60.001
    assert monitors[0].active_workspace == {"id": 1, "name": "1"}

    workspaces = await client.get_workspaces()
    assert len(workspaces) == 1 and isinstance(workspaces[0], HyprWorkspace)
    assert workspaces[0].last_window_title == "Terminal"

    clients = await client.get_clients()
    assert len(clients) == 1 and isinstance(clients[0], HyprWindow)
    assert clients[0].class_name == "foot"

    assert await client.get_active_window() is None
    responses["j/activewindow"] = json.dumps(window_payload)
    active_win = await client.get_active_window()
    assert isinstance(active_win, HyprWindow) and active_win.address == "0xabc"

    active_ws = await client.get_active_workspace()
    assert isinstance(active_ws, HyprWorkspace) and active_ws.id == 1

    version = await client.get_version()
    assert version["commit"] == "abc123"
