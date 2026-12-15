"""Zero-Polling Filesystem Watcher for JARVIS OS.

Uses native Linux inotify to monitor ~/Downloads, config changes,
and desktop theme adjustments via asyncio add_reader (Zero Polling Invariant).
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import inotify_simple
from inotify_simple import flags

from .constants import (
    EVENT_FS_CONFIG_CHANGED,
    EVENT_FS_DOWNLOAD_COMPLETED,
    EVENT_FS_THEME_CHANGED,
)

log = logging.getLogger("jarvis.bridge.fs_watcher")

EventCallback = Callable[[str, dict[str, Any]], None]

_WATCH_PATHS = {
    "downloads": "Downloads",
    "hypr_config": ".config/hypr",
    "theme": ".local/state/omarchy/current/theme",
}
_WATCH_MASK = flags.ONLYDIR | flags.CLOSE_WRITE | flags.MOVED_TO | flags.MOVE_SELF | flags.DELETE_SELF

# Temporary extensions to ignore until completed
INCOMPLETE_EXTENSIONS = frozenset({
    ".crdownload",
    ".part",
    ".tmp",
    ".download",
    ".aria2",
})


class FsWatcher:
    """Async inotify watcher for downloads, configurations, and themes."""

    def __init__(self, on_event: EventCallback | None = None):
        self.on_event = on_event
        self._inotify: inotify_simple.INotify | None = None
        self._watch_descriptors: dict[int, str] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._fd: int | None = None

    def start(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        """Initialize inotify and add watched paths to asyncio reader."""
        self._loop = loop or asyncio.get_running_loop()
        self._inotify = inotify_simple.INotify()
        self._fd = self._inotify.fileno()

        try:
            self._loop.add_reader(self._fd, self._on_fs_event)
        except (OSError, RuntimeError, ValueError):
            self.close()
            raise
        self.refresh_watches()
        log.info("FsWatcher registered watches on %d paths (fd %d)", len(self._watch_descriptors), self._fd)

    def refresh_watches(self) -> None:
        """Rearm missing paths without disturbing live watches."""
        if not self._inotify or len(self._watch_descriptors) == len(_WATCH_PATHS):
            return
        home = Path.home()
        for category, relative_path in _WATCH_PATHS.items():
            if category in self._watch_descriptors.values():
                continue
            try:
                wd = self._inotify.add_watch(str(home / relative_path), _WATCH_MASK)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as err:
                log.warning("Could not watch %s: %s", category, err)
                continue
            self._watch_descriptors[wd] = category

    def close(self) -> None:
        """Clean up inotify watches and reader."""
        if self._loop and self._fd is not None:
            try:
                self._loop.remove_reader(self._fd)
            except (OSError, RuntimeError) as e:
                log.debug("Could not detach inotify reader: %s", e)
            self._fd = None

        if self._inotify:
            try:
                self._inotify.close()
            except OSError as e:
                log.debug("Could not close inotify reader: %s", e)
            self._inotify = None
        self._watch_descriptors.clear()
        log.info("FsWatcher closed")

    def _emit(self, event_name: str, payload: dict[str, Any]) -> None:
        if self.on_event and callable(self.on_event):
            try:
                self.on_event(event_name, payload)
            except Exception as err:  # noqa: BLE001 - isolate event callback failures
                log.error("Error in FsWatcher callback for %s: %s", event_name, err)

    def _on_fs_event(self) -> None:
        """Non-blocking handler called when inotify has event bytes ready."""
        if not self._inotify:
            return
        try:
            events = self._inotify.read(timeout=0)
            for event in events:
                if event.mask & (flags.MOVE_SELF | flags.DELETE_SELF | flags.IGNORED):
                    if self._watch_descriptors.pop(event.wd, None) is None:
                        continue
                    # Unlike deletion, a rename leaves inotify following the old inode.
                    if event.mask & flags.MOVE_SELF:
                        try:
                            self._inotify.rm_watch(event.wd)
                        except OSError as err:
                            log.debug("Could not remove moved watch: %s", err)
                    self.refresh_watches()
                    continue
                category = self._watch_descriptors.get(event.wd)
                filename = event.name
                if not filename:
                    continue

                if category == "downloads":
                    ext = Path(filename).suffix.lower()
                    if ext in INCOMPLETE_EXTENSIONS or filename.startswith("."):
                        continue
                    full_path = Path.home() / "Downloads" / filename
                    size_bytes = 0
                    try:
                        size_bytes = full_path.stat().st_size
                    except OSError:
                        pass

                    self._emit(EVENT_FS_DOWNLOAD_COMPLETED, {
                        "filename": filename,
                        "path": str(full_path),
                        "size_bytes": size_bytes,
                    })

                elif category == "hypr_config":
                    if filename.endswith((".conf", ".lua")):
                        self._emit(EVENT_FS_CONFIG_CHANGED, {
                            "component": "hyprland",
                            "file": filename,
                        })

                elif category == "theme":
                    self._emit(EVENT_FS_THEME_CHANGED, {
                        "file": filename,
                    })
        except (OSError, RuntimeError, TypeError, ValueError) as err:
            log.warning("Error reading inotify events: %s", err)
