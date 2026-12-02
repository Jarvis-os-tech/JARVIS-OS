"""
Hyprland IPC bindings - direct socket communication for window management.
"""

from __future__ import annotations
import asyncio
import json
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HYPR_SOCKET_ENV = "HYPRLAND_INSTANCE_SIGNATURE"
SOCKET_DIR = Path("/tmp/hypr")


@dataclass
class HyprMonitor:
    id: int
    name: str
    description: str
    width: int
    height: int
    refresh_rate: float
    x: int
    y: int
    active_workspace: dict
    reserved: list[int]
    scale: float
    transform: int


@dataclass
class HyprWorkspace:
    id: int
    name: str
    monitor: str
    windows: int
    has_fullscreen: bool
    last_window: str
    last_window_title: str


@dataclass
class HyprWindow:
    address: str
    mapped: bool
    hidden: bool
    at: list[int]
    size: list[int]
    workspace: dict
    floating: bool
    pseudo: bool
    monitor: int
    class_name: str
    title: str
    initial_class: str
    initial_title: str
    pid: int
    xwayland: bool
    pinned: bool
    fullscreen: int
    tags: list[str]
    swallowing: str
    focus_history_id: int
    inhibiting_idle: bool


class HyprlandClient:
    """Async client for Hyprland IPC socket."""

    def __init__(self, instance_signature: str | None = None):
        self.instance_signature = instance_signature or os.environ.get(HYPR_SOCKET_ENV)
        self._socket_path: Path | None = None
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
        if not self._writer:
            await self.connect()
        self._writer.write(f"{command}\n".encode())
        await self._writer.drain()
        data = await self._reader.read(65536)
        return data.decode().strip()

    async def _send_async_command(self, command: str) -> str:
        """For commands that don't return immediately (dispatch)."""
        return await self._send_command(command)

    # --- Query commands ---
    async def get_monitors(self) -> list[HyprMonitor]:
        raw = await self._send_command("j/monitors")
        return [HyprMonitor(**m) for m in json.loads(raw)]

    async def get_workspaces(self) -> list[HyprWorkspace]:
        raw = await self._send_command("j/workspaces")
        return [HyprWorkspace(**w) for w in json.loads(raw)]

    async def get_clients(self) -> list[HyprWindow]:
        raw = await self._send_command("j/clients")
        return [HyprWindow(**w) for w in json.loads(raw)]

    async def get_active_window(self) -> HyprWindow | None:
        raw = await self._send_command("j/activewindow")
        data = json.loads(raw)
        if not data or data.get("address") == "0x0":
            return None
        return HyprWindow(**data)

    async def get_active_workspace(self) -> HyprWorkspace:
        raw = await self._send_command("j/activeworkspace")
        return HyprWorkspace(**json.loads(raw))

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
        return await self.dispatch("focuswindow", f"address:{address}")

    async def close_window(self, address: str) -> str:
        return await self.dispatch("closewindow", f"address:{address}")

    async def move_window(self, address: str, x: int, y: int) -> str:
        return await self.dispatch("movewindow", f"address:{address}, {x} {y}")

    async def resize_window(self, address: str, width: int, height: int) -> str:
        return await self.dispatch("resizewindow", f"address:{address}, {width} {height}")

    async def move_to_workspace(self, address: str, workspace: str) -> str:
        return await self.dispatch("movetoworkspace", f"address:{address}, {workspace}")

    async def toggle_floating(self, address: str) -> str:
        return await self.dispatch("togglefloating", f"address:{address}")

    async def toggle_fullscreen(self, address: str) -> str:
        return await self.dispatch("fullscreen", f"address:{address}")

    async def workspace(self, name: str) -> str:
        return await self.dispatch("workspace", name)

    async def workspace_next(self) -> str:
        return await self.dispatch("workspace", "e+1")

    async def workspace_prev(self) -> str:
        return await self.dispatch("workspace", "e-1")

    async def move_focus(self, direction: str) -> str:
        return await self.dispatch("movefocus", direction)

    async def exec(self, command: str) -> str:
        return await self.dispatch("exec", command)

    async def exec_silent(self, command: str) -> str:
        return await self.dispatch("exec", f"[silent] {command}")

    async def kill_active(self) -> str:
        return await self.dispatch("killactive")

    async def pin_window(self, address: str) -> str:
        return await self.dispatch("pin", f"address:{address}")

    async def set_opacity(self, address: str, opacity: float) -> str:
        return await self.dispatch("setprop", f"address:{address}, opacity {opacity}")

    # --- Event listening ---
    async def listen_events(self, callback: callable) -> None:
        """Listen for Hyprland events. Callback receives (event_type, data)."""
        if not self._event_reader:
            await self.connect_events()

        while True:
            line = await self._event_reader.readline()
            if not line:
                break
            line = line.decode().strip()
            if not line:
                continue
            parts = line.split(">>", 1)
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