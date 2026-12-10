"""JARVIS OS Deep Integration Bridge Daemon Service.

Orchestrates DBusEventListener, DeviceWatcher, JournalStreamer, and FsWatcher.
Dispatches critical spoken alerts to jarvis-voice-speak.sock and publishes
bounded OS event metadata through private awareness snapshots.
"""
from __future__ import annotations

import asyncio
from collections import deque
import json
import logging
import os
import signal
import socket
import time
from typing import Any

from .constants import (
    EVENT_DEVICE_DISPLAY_CHANGED,
    EVENT_DEVICE_USB_ADDED,
    EVENT_DEVICE_USB_REMOVED,
    EVENT_FS_CONFIG_CHANGED,
    EVENT_FS_DOWNLOAD_COMPLETED,
    EVENT_FS_THEME_CHANGED,
    EVENT_JOURNAL_DISK_ERROR,
    EVENT_JOURNAL_OOM_KILL,
    EVENT_JOURNAL_SEGFAULT,
    EVENT_JOURNAL_SERVICE_FAILED,
    EVENT_NETWORK_STATE_CHANGED,
    EVENT_POWER_BATTERY_CHANGED,
    EVENT_POWER_LOW_BATTERY,
    EVENT_SESSION_LOCKED,
    EVENT_SESSION_SLEEP_PREPARE,
    EVENT_SESSION_UNLOCKED,
    SPEAK_SOCKET_PATH,
)
from .dbus_listener import DBusEventListener
from .device_watcher import DeviceWatcher
from .fs_watcher import FsWatcher
from .journal_streamer import JournalStreamer
from kernel import jarvis_dev
from kernel.awareness import write_snapshot, source_health

log = logging.getLogger("jarvis.bridge.service")


def speak_alert(text: str, priority: str = "normal", dedup_key: str | None = None) -> None:
    """Non-blocking dispatch to JARVIS voice speak socket."""
    if not text or not SPEAK_SOCKET_PATH.exists():
        return
    payload = json.dumps({
        "command": "speak",
        "text": text.strip(),
        "priority": priority,
        "source": "os_bridge",
        "dedup_key": dedup_key or f"bridge_{abs(hash(text)) % 100000}",
        "speak": True,
        "silent": False,
    }) + "\n"

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            s.connect(str(SPEAK_SOCKET_PATH))
            s.sendall(payload.encode("utf-8"))
            try:
                _ = s.recv(1024)
            except socket.timeout:
                pass
    except Exception as err:
        log.debug("Speech socket delivery failed: %s", err)


class BridgeService:
    """Core daemon managing all deep OS integration event sources."""

    def __init__(self):
        self.dbus_listener = DBusEventListener(on_event=self._on_bridge_event)
        self.device_watcher = DeviceWatcher(on_event=self._on_bridge_event)
        self.journal_streamer = JournalStreamer(on_event=self._on_bridge_event)
        self.fs_watcher = FsWatcher(on_event=self._on_bridge_event)
        self._running = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._events = deque(maxlen=10)
        self._heartbeat_task = None

    def _publish_awareness(self) -> None:
        proc = self.journal_streamer._proc
        sources = {
            "dbus_system": bool(self.dbus_listener._system_bus and self.dbus_listener._system_bus.connected),
            "dbus_session": bool(self.dbus_listener._session_bus and self.dbus_listener._session_bus.connected),
            "devices": self.device_watcher._fd is not None,
            "filesystem": bool(self.fs_watcher._watch_descriptors),
            "journal": bool(proc and proc.returncode is None),
        }
        try:
            telemetry = jarvis_dev.sysfs_snapshot()
            health = source_health()
            write_snapshot("os", {"available": self._running, "sources": sources,
                                  "kernel": telemetry, "events": list(self._events),
                                  "source_health": health})
        except (OSError, ValueError) as err:
            log.warning("Awareness publication unavailable: %s", err)

    async def _heartbeat(self) -> None:
        while self._running:
            self._publish_awareness()
            await asyncio.sleep(5)

    async def start(self) -> None:
        """Start all bridge subsystems."""
        self._running = True
        self._loop = asyncio.get_running_loop()
        log.info("Starting JARVIS OS Deep Integration Bridge...")

        for name, collector, asynchronous in (
            ("dbus", self.dbus_listener, True),
            ("devices", self.device_watcher, False),
            ("journal", self.journal_streamer, True),
            ("filesystem", self.fs_watcher, False),
        ):
            try:
                if asynchronous:
                    await collector.start()
                else:
                    collector.start(loop=self._loop)
            except Exception:
                log.exception("Bridge collector %s failed to start", name)
                if asynchronous:
                    await collector.close()
                else:
                    collector.close()

        # 5. linux-jarvisos kernel driver status registration (best-effort)
        access = jarvis_dev.device_access_status()
        if access["accessible"]:
            jarvis_dev.set_daemon_state(jarvis_dev.JARVIS_STATE_IDLE)
            log.info("Registered daemon IDLE state with /dev/jarvis kernel driver")
        elif access["device_exists"]:
            log.warning("/dev/jarvis present but not accessible (%s); run: sudo usermod -aG jarvis $USER", access["error"])

        self._publish_awareness()
        self._heartbeat_task = asyncio.create_task(self._heartbeat())
        log.info("Bridge started; individual awareness sources report availability")

    async def stop(self) -> None:
        """Stop all bridge subsystems cleanly."""
        self._running = False
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass
        log.info("Stopping JARVIS OS Bridge...")

        jarvis_dev.set_daemon_state(jarvis_dev.JARVIS_STATE_OFFLINE)
        self.fs_watcher.close()
        self.device_watcher.close()
        await self.journal_streamer.close()
        await self.dbus_listener.close()
        self._publish_awareness()

        log.info("JARVIS OS Bridge stopped cleanly")

    def _on_bridge_event(self, event_name: str, payload: dict[str, Any]) -> None:
        """Handle incoming hardware/OS events and publish local awareness."""
        log.info("Bridge event: %s -> %s", event_name, payload)
        if event_name in {
            EVENT_DEVICE_USB_ADDED, EVENT_DEVICE_USB_REMOVED, EVENT_DEVICE_DISPLAY_CHANGED,
            EVENT_FS_CONFIG_CHANGED, EVENT_FS_DOWNLOAD_COMPLETED, EVENT_FS_THEME_CHANGED,
            EVENT_JOURNAL_DISK_ERROR, EVENT_JOURNAL_OOM_KILL, EVENT_JOURNAL_SEGFAULT,
            EVENT_JOURNAL_SERVICE_FAILED, EVENT_NETWORK_STATE_CHANGED,
            EVENT_POWER_BATTERY_CHANGED, EVENT_POWER_LOW_BATTERY,
            EVENT_SESSION_LOCKED, EVENT_SESSION_UNLOCKED, EVENT_SESSION_SLEEP_PREPARE,
        }:
            self._events.append({"event": event_name, "observed_at": time.time()})
            self._publish_awareness()

        # 1. Hardware Removable Media
        if event_name == EVENT_DEVICE_USB_ADDED:
            label = payload.get("label") or payload.get("model") or "USB Storage"
            speak_alert(f"Removable drive connected: {label}.", priority="normal", dedup_key=f"usb_add_{label}")

        elif event_name == EVENT_DEVICE_USB_REMOVED:
            label = payload.get("label") or "drive"
            speak_alert(f"Removable {label} was disconnected.", priority="normal", dedup_key=f"usb_rm_{label}")

        # 2. Display Hotplug
        elif event_name == EVENT_DEVICE_DISPLAY_CHANGED:
            status = payload.get("status", "changed")
            log.info("Display hotplug event: %s", status)

        # 3. Battery Alerts
        elif event_name == EVENT_POWER_LOW_BATTERY:
            pct = payload.get("percentage", 15)
            speak_alert(f"Warning. System battery is down to {int(pct)} percent.", priority="critical", dedup_key="low_battery")

        # 4. Journal Anomalies (OOM, Crash, Disk)
        elif event_name == EVENT_JOURNAL_OOM_KILL:
            proc = payload.get("process", "A process")
            speak_alert(f"{proc} was terminated by the Linux kernel out of memory killer.", priority="critical", dedup_key=f"oom_{proc}")

        elif event_name == EVENT_JOURNAL_SEGFAULT:
            proc = payload.get("process", "A process")
            speak_alert(f"Application error: {proc} crashed with a segmentation fault.", priority="critical", dedup_key=f"segfault_{proc}")

        elif event_name == EVENT_JOURNAL_DISK_ERROR:
            comp = payload.get("component", "storage")
            speak_alert(f"Storage alert: Disk input-output error detected on {comp}.", priority="critical", dedup_key=f"disk_{comp}")

        # 5. Filesystem Activity
        elif event_name == EVENT_FS_DOWNLOAD_COMPLETED:
            fn = payload.get("filename", "")
            if fn:
                speak_alert(f"Download complete: {fn}.", priority="normal", dedup_key=f"dl_{fn}")

        elif event_name == EVENT_FS_CONFIG_CHANGED:
            log.info("Configuration modified: %s (%s)", payload.get("component"), payload.get("file"))

        elif event_name == EVENT_FS_THEME_CHANGED:
            log.info("Theme file updated: %s", payload.get("file"))



async def run_daemon() -> None:
    """Run bridge service until SIGINT/SIGTERM."""
    service = BridgeService()
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await service.start()
    try:
        await stop_event.wait()
    finally:
        await service.stop()
