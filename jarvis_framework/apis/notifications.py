"""
Notifications API - DBus org.freedesktop.Notifications.
"""

from __future__ import annotations
import asyncio
import json
from dataclasses import dataclass
from typing import Any


@dataclass
class Notification:
    id: int
    app_name: str
    replaces_id: int
    app_icon: str
    summary: str
    body: str
    actions: list[str]
    hints: dict
    timeout: int


class NotificationListener:
    """Listen for desktop notifications via DBus."""

    def __init__(self):
        self._callbacks: list[callable] = []
        self._proc: asyncio.Process | None = None

    async def start(self) -> None:
        """Start monitoring notifications using dbus-monitor."""
        self._proc = await asyncio.create_subprocess_exec(
            "dbus-monitor",
            "interface='org.freedesktop.Notifications',member='Notify'",
            "--profile",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        asyncio.create_task(self._read_events())

    async def _read_events(self) -> None:
        if not self._proc or not self._proc.stdout:
            return
        async for line in self._proc.stdout:
            line = line.decode().strip()
            if "Notify" in line:
                # Parse the notification - this is simplified
                # Real parsing would need to handle the dbus-monitor output format
                for cb in self._callbacks:
                    await cb({"raw": line})

    def on_notification(self, callback: callable) -> None:
        self._callbacks.append(callback)

    async def stop(self) -> None:
        if self._proc:
            self._proc.terminate()
            await self._proc.wait()


class NotificationSender:
    """Send notifications via notify-send (libnotify)."""

    @staticmethod
    async def send(
        summary: str,
        body: str = "",
        app_name: str = "Jarvis",
        icon: str | None = None,
        urgency: str = "normal",  # low, normal, critical
        timeout: int = 5000,  # ms
        actions: list[str] | None = None,
    ) -> str:
        args = ["notify-send", "-a", app_name, "-u", urgency, "-t", str(timeout)]
        if icon:
            args.extend(["-i", icon])
        if actions:
            # notify-send doesn't support actions directly
            pass
        args.extend([summary, body])

        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return "sent"

    @staticmethod
    async def close(notification_id: int) -> str:
        # Requires gdbus call to close specific notification
        proc = await asyncio.create_subprocess_exec(
            "gdbus", "call", "--session",
            "--dest", "org.freedesktop.Notifications",
            "--object-path", "/org/freedesktop/Notifications",
            "--method", "org.freedesktop.Notifications.CloseNotification",
            str(notification_id),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        return "closed"


class NotificationHistory:
    """Query notification history from various sources."""

    @staticmethod
    async def get_dunst_history() -> list[dict]:
        """Get history from dunst (if running)."""
        proc = await asyncio.create_subprocess_exec(
            "dunstctl", "history", "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        try:
            return json.loads(stdout.decode())
        except json.JSONDecodeError:
            return []

    @staticmethod
    async def get_mako_history() -> list[dict]:
        """Get history from mako (if running)."""
        # Mako doesn't have a direct CLI, would need DBus
        return []


notification_sender = NotificationSender()
notification_history = NotificationHistory()