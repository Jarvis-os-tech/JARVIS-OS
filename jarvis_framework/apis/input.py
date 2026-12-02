"""
Input automation API - ydotool for Wayland virtual input.
"""

from __future__ import annotations
import asyncio
from dataclasses import dataclass
from typing import Any


@dataclass
class KeyEvent:
    key: str
    press: bool = True


@dataclass
class MouseEvent:
    x: int | None = None
    y: int | None = None
    dx: int = 0
    dy: int = 0
    button: str | None = None  # left, right, middle
    press: bool = True
    scroll_x: int = 0
    scroll_y: int = 0


class InputController:
    """Virtual keyboard/mouse via ydotool (requires ydotoold running)."""

    def __init__(self, socket: str = "/run/user/1000/.ydotool_socket"):
        self.socket = socket

    async def _run(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "ydotool", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"ydotool {' '.join(args)} failed: {stderr.decode().strip()}")
        return stdout.decode().strip()

    # --- Keyboard ---
    async def key(self, key: str, press: bool = True) -> str:
        """Press or release a key. Use 'key:press' format."""
        action = "key" if press else "keyup"
        return await self._run(action, key)

    async def tap(self, key: str) -> str:
        """Press and release a key."""
        await self.key(key, True)
        return await self.key(key, False)

    async def type(self, text: str, delay: int = 10) -> str:
        """Type text with delay between keystrokes (ms)."""
        return await self._run("type", text, "--delay", str(delay))

    async def key_combo(self, *keys: str) -> str:
        """Press multiple keys simultaneously (e.g., 'ctrl', 'c')."""
        for k in keys:
            await self.key(k, True)
        for k in reversed(keys):
            await self.key(k, False)
        return "ok"

    # --- Mouse ---
    async def mouse_move(self, x: int, y: int) -> str:
        """Move mouse to absolute position."""
        return await self._run("mousemove", "--absolute", str(x), str(y))

    async def mouse_move_relative(self, dx: int, dy: int) -> str:
        """Move mouse relative to current position."""
        return await self._run("mousemove", str(dx), str(dy))

    async def mouse_click(self, button: str = "left", press: bool = True) -> str:
        """Click or release mouse button."""
        action = "mousedown" if press else "mouseup"
        return await self._run(action, button)

    async def mouse_tap(self, button: str = "left") -> str:
        """Click and release."""
        await self.mouse_click(button, True)
        return await self.mouse_click(button, False)

    async def mouse_scroll(self, dx: int = 0, dy: int = 0) -> str:
        """Scroll mouse wheel."""
        return await self._run("mousescroll", str(dx), str(dy))

    # --- High-level ---
    async def write(self, text: str, enter: bool = False) -> str:
        await self.type(text)
        if enter:
            await self.tap("KEY_ENTER")
        return "ok"

    async def copy(self) -> str:
        return await self.key_combo("ctrl", "c")

    async def paste(self) -> str:
        return await self.key_combo("ctrl", "v")

    async def select_all(self) -> str:
        return await self.key_combo("ctrl", "a")

    async def cut(self) -> str:
        return await self.key_combo("ctrl", "x")

    async def undo(self) -> str:
        return await self.key_combo("ctrl", "z")

    async def redo(self) -> str:
        return await self.key_combo("ctrl", "shift", "z")

    async def save(self) -> str:
        return await self.key_combo("ctrl", "s")

    async def find(self) -> str:
        return await self.key_combo("ctrl", "f")

    async def new_tab(self) -> str:
        return await self.key_combo("ctrl", "t")

    async def close_tab(self) -> str:
        return await self.key_combo("ctrl", "w")

    async def switch_tab(self, n: int) -> str:
        """Switch to tab n (1-9)."""
        if 1 <= n <= 9:
            return await self.key_combo("ctrl", str(n))
        raise ValueError("Tab number must be 1-9")

    async def next_tab(self) -> str:
        return await self.key_combo("ctrl", "tab")

    async def prev_tab(self) -> str:
        return await self.key_combo("ctrl", "shift", "tab")


class WTypeController:
    """Alternative using wtype (simpler, no daemon needed)."""

    @staticmethod
    async def type(text: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "wtype", text, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return "ok"

    @staticmethod
    async def key(*keys: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "wtype", "-k", *keys, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return "ok"

    @staticmethod
    async def tap(*keys: str) -> str:
        # wtype taps by default
        return await WTypeController.key(*keys)


# Default controller (ydotool if available, else wtype)
async def get_input_controller() -> InputController | WTypeController:
    import shutil
    if shutil.which("ydotool"):
        return InputController()
    return WTypeController()