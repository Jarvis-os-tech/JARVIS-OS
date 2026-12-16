"""
Hyprland IPC bindings - direct socket communication for window management.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

HYPR_SOCKET_ENV = "HYPRLAND_INSTANCE_SIGNATURE"
SOCKET_DIR = Path("/run/user") / str(os.getuid()) / "hypr" if os.getuid() else Path("/tmp/hypr")


@dataclass
class HyprMonitor:
    id: int
    name: str
    description: str = ""
    width: int = 0
    height: int = 0
    refresh_rate: float = 60.0
    x: int = 0
    y: int = 0
    active_workspace: dict = field(default_factory=dict)
    reserved: list[int] = field(default_factory=lambda: [0, 0, 0, 0])
    scale: float = 1.0
    transform: int = 0

    @classmethod
    def from_hyprctl(cls, data: dict) -> HyprMonitor:
        """Create HyprMonitor from hyprctl JSON (camelCase or snake_case keys)."""
        mapping = {
            "id": "id",
            "name": "name",
            "description": "description",
            "width": "width",
            "height": "height",
            "refreshRate": "refresh_rate",
            "refresh_rate": "refresh_rate",
            "x": "x",
            "y": "y",
            "activeWorkspace": "active_workspace",
            "active_workspace": "active_workspace",
            "reserved": "reserved",
            "scale": "scale",
            "transform": "transform",
        }
        kwargs = {}
        for json_key, field_name in mapping.items():
            if json_key in data:
                kwargs[field_name] = data[json_key]
        return cls(**kwargs)


@dataclass
class HyprWorkspace:
    id: int
    name: str
    monitor: str
    windows: int
    has_fullscreen: bool
    last_window: str
    last_window_title: str
    address: str = ""
    type: str = "normal"
    monitor_id: int = 0
    hasfullscreen: bool = False
    lastwindow: str = ""
    lastwindowtitle: str = ""
    ispersistent: bool = False
    tiledlayout: str = ""

    @classmethod
    def from_hyprctl(cls, data: dict) -> HyprWorkspace:
        """Create HyprWorkspace from hyprctl JSON (camelCase keys)."""
        mapping = {
            "address": "address",
            "id": "id",
            "type": "type",
            "name": "name",
            "monitor": "monitor",
            "monitorID": "monitor_id",
            "windows": "windows",
            "hasfullscreen": "has_fullscreen",
            "lastwindow": "last_window",
            "lastwindowtitle": "last_window_title",
            "ispersistent": "ispersistent",
            "tiledLayout": "tiledlayout",
        }
        kwargs = {}
        for json_key, field_name in mapping.items():
            if json_key in data:
                kwargs[field_name] = data[json_key]
        return cls(**kwargs)


@dataclass
class HyprWindow:
    address: str
    mapped: bool
    hidden: bool
    visible: bool
    accepts_input: bool
    at: list[int]
    size: list[int]
    workspace: dict
    floating: bool
    monitor: int
    class_name: str
    title: str
    initial_class: str
    initial_title: str
    pid: int
    xwayland: bool
    pinned: bool
    pin_fullscreened: bool
    fullscreen: int
    fullscreen_client: int
    fullscreen_handler: str
    allowed_over_fullscreen: bool
    grouped: list[str]
    tags: list[str]
    swallowing: str
    focus_history_id: int
    inhibiting_idle: bool
    xdg_tag: str = ""
    xdg_description: str = ""
    content_type: str = "none"
    tearing_hint: bool = False
    stable_id: str = ""

    @classmethod
    def from_hyprctl(cls, data: dict) -> HyprWindow:
        """Create HyprWindow from hyprctl JSON (camelCase keys)."""
        mapping = {
            "address": "address",
            "mapped": "mapped",
            "hidden": "hidden",
            "visible": "visible",
            "acceptsInput": "accepts_input",
            "at": "at",
            "size": "size",
            "workspace": "workspace",
            "floating": "floating",
            "monitor": "monitor",
            "class": "class_name",
            "title": "title",
            "initialClass": "initial_class",
            "initialTitle": "initial_title",
            "pid": "pid",
            "xwayland": "xwayland",
            "pinned": "pinned",
            "pinFullscreened": "pin_fullscreened",
            "fullscreen": "fullscreen",
            "fullscreenClient": "fullscreen_client",
            "fullscreenHandler": "fullscreen_handler",
            "allowedOverFullscreen": "allowed_over_fullscreen",
            "grouped": "grouped",
            "tags": "tags",
            "swallowing": "swallowing",
            "focusHistoryID": "focus_history_id",
            "inhibitingIdle": "inhibiting_idle",
            "xdgTag": "xdg_tag",
            "xdgDescription": "xdg_description",
            "contentType": "content_type",
            "tearingHint": "tearing_hint",
            "stableId": "stable_id",
        }
        kwargs = {}
        for json_key, field_name in mapping.items():
            if json_key in data:
                kwargs[field_name] = data[json_key]
        return cls(**kwargs)


class HyprlandClient:
    """Async client for Hyprland IPC socket."""

    def __init__(self, instance_signature: str | None = None):
        self.instance_signature = instance_signature or os.environ.get(HYPR_SOCKET_ENV)
        self._socket_path: Path | None = None
        self._event_socket_path: Path | None = None
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._event_reader: asyncio.StreamReader | None = None
        self._event_writer: asyncio.StreamWriter | None = None

    @property
    def socket_path(self) -> Path:
        if self._socket_path is None:
            if not self.instance_signature:
                raise RuntimeError("HYPRLAND_INSTANCE_SIGNATURE not set")
            self._socket_path = SOCKET_DIR / self.instance_signature / ".socket.sock"
        return self._socket_path

    @property
    def event_socket_path(self) -> Path:
        if not self.instance_signature:
            raise RuntimeError("HYPRLAND_INSTANCE_SIGNATURE not set")
        return SOCKET_DIR / self.instance_signature / ".socket2.sock"

    async def connect(self) -> None:
        self._reader, self._writer = await asyncio.open_unix_connection(str(self.socket_path))

    async def connect_events(self) -> None:
        self._event_reader, self._event_writer = await asyncio.open_unix_connection(
            str(self.event_socket_path)
        )

    async def close(self) -> None:
        for writer in (self._writer, self._event_writer):
            if writer:
                writer.close()
                await writer.wait_closed()

    async def _send_command(self, command: str) -> str:
        # Use hyprctl as subprocess for reliable JSON output
        # Hyprland socket protocol is unreliable; hyprctl -j is stable
        # Remove 'j/' prefix if present, use -j flag for query commands
        raw_cmd = command.removeprefix("j/")
        parts = shlex.split(raw_cmd)
        args = ["hyprctl"]
        if not parts or parts[0] not in ("dispatch", "keyword", "reload"):
            args.append("-j")
        args.extend(parts)
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            detail = stderr.decode().strip() or stdout.decode().strip()
            raise RuntimeError(f"hyprctl {raw_cmd} failed: {detail}")
        return stdout.decode().strip()

    async def _send_async_command(self, command: str) -> str:
        """For commands that don't return immediately (dispatch)."""
        return await self._send_command(command)

    # --- Query commands ---
    async def get_monitors(self) -> list:
        raw = await self._send_command("j/monitors")
        return [HyprMonitor.from_hyprctl(m) for m in json.loads(raw)]

    async def get_workspaces(self) -> list:
        raw = await self._send_command("j/workspaces")
        data = json.loads(raw)
        return [HyprWorkspace.from_hyprctl(w) for w in data]

    async def get_clients(self) -> list:
        raw = await self._send_command("j/clients")
        data = json.loads(raw)
        return [HyprWindow.from_hyprctl(w) for w in data]

    async def get_active_window(self):
        raw = await self._send_command("j/activewindow")
        data = json.loads(raw)
        if not data or data.get("address") == "0x0":
            return None
        return HyprWindow.from_hyprctl(data)

    async def get_active_workspace(self):
        raw = await self._send_command("j/activeworkspace")
        return HyprWorkspace.from_hyprctl(json.loads(raw))

    async def get_devices(self) -> dict:
        raw = await self._send_command("j/devices")
        return json.loads(raw)

    async def get_binds(self) -> list[dict]:
        raw = await self._send_command("j/binds")
        return json.loads(raw)

    async def get_options(self) -> dict:
        raw = await self._send_command("j/options")
        return json.loads(raw)

    async def get_version(self) -> dict:
        raw = await self._send_command("j/version")
        return json.loads(raw)

    # --- Dispatch commands (actions) ---
    async def dispatch(self, command: str, args: str = "") -> str:
        full = f"dispatch {command} {args}".strip()
        return await self._send_async_command(full)

    async def focus_window(self, address: str) -> str:
        target = address if address.startswith("address:") else f"address:{address}"
        return await self.dispatch("focuswindow", target)

    async def _dispatch_window(self, address: str, action: str, options: str = "") -> str:
        raw = address.removeprefix("address:") if isinstance(address, str) else ""
        if not re.fullmatch(r"0x[0-9a-fA-F]{1,16}", raw) or not int(raw, 16):
            raise ValueError("Expected a nonzero hexadecimal window address")

        # Resolve inside the dispatch: a missing window must never default to the focused one.
        target = f'assert(hl.get_window("address:{int(raw, 16):#x}"), "window not found")'
        fields = f"{options}, " if options else ""
        lua = f"hl.dsp.window.{action}({{ {fields}window = {target} }})"
        result = await self.dispatch(shlex.quote(lua))
        if result != "ok":  # hyprctl can report warnings on stdout with exit status zero.
            raise RuntimeError(f"hyprctl {action} failed: {result}")
        return result

    async def close_window(self, address: str) -> str:
        return await self._dispatch_window(address, "close")

    async def move_window(self, address: str, x: int, y: int) -> str:
        if type(x) is not int or type(y) is not int:
            raise ValueError("Window coordinates must be integers")
        return await self._dispatch_window(address, "move", f"x = {x}, y = {y}, relative = false")

    async def resize_window(self, address: str, width: int, height: int) -> str:
        if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
            raise ValueError("Window dimensions must be positive integers")
        return await self._dispatch_window(
            address, "resize", f"x = {width}, y = {height}, relative = false"
        )

    async def move_to_workspace(self, address: str, workspace: str) -> str:
        if (
            not isinstance(workspace, str)
            or not re.fullmatch(r"(?:name:|special:)?\w[\w .-]*|[erm][+~-][0-9]+", workspace)
            or workspace.endswith(" ")
            or (workspace.isdecimal() and not 1 <= int(workspace) <= 2**31 - 1)
        ):
            raise ValueError("Invalid workspace selector")
        return await self._dispatch_window(address, "move", f'workspace = "{workspace}", follow = false')

    async def toggle_floating(self, address: str) -> str:
        target = address if address.startswith("address:") else f"address:{address}"
        return await self.dispatch("togglefloating", target)

    async def toggle_fullscreen(self, address: str) -> str:
        return await self._dispatch_window(address, "fullscreen", 'mode = "fullscreen", action = "toggle"')

    async def pin_window(self, address: str) -> str:
        return await self._dispatch_window(address, "pin", 'action = "enable"')

    async def set_opacity(self, address: str, opacity: float) -> str:
        return await self.dispatch("setprop", f"address:{address}, opacity {opacity}")

    # Workspace & focus actions via hyprctl dispatch
    async def workspace(self, name: str) -> str:
        return await self.dispatch("workspace", str(name))

    async def workspace_next(self) -> str:
        return await self.dispatch("workspace", "e+1")

    async def workspace_prev(self) -> str:
        return await self.dispatch("workspace", "e-1")

    async def move_focus(self, direction: str) -> str:
        return await self.dispatch("movefocus", direction)

    async def exec(self, command: str) -> str:
        return await self.dispatch("exec", f"({command})")

    async def exec_silent(self, command: str) -> str:
        return await self.dispatch("exec", f"[silent] {command}")

    async def kill_active(self) -> str:
        return await self.dispatch("killactive")

    # --- Event listening ---
    async def listen_events(self, callback: Callable[[str, str], Awaitable[None]]) -> None:
        """Listen for Hyprland events. Callback receives (event_type, data)."""
        reader = self._event_reader
        if reader is None:
            await self.connect_events()
            reader = self._event_reader
            if reader is None:
                raise RuntimeError("Hyprland event connection did not provide a reader")

        while True:
            line = await reader.readline()
            if not line:
                break
            decoded = line.decode().strip()
            if not decoded:
                continue
            parts = decoded.split(">>", 1)
            if len(parts) == 2:
                event_type, data = parts
                await callback(event_type, data)
    # --- Config/keywords ---
    async def reload_config(self) -> str:
        return await self._send_command("reload")

    async def set_keyword(self, keyword: str, value: str) -> str:
        return await self._send_command(f"keyword {keyword} {value}")


# Convenience singleton
_client: HyprlandClient | None = None


def get_client() -> HyprlandClient:
    global _client
    if _client is None:
        _client = HyprlandClient()
    return _client