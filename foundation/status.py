"""Single source of truth for native JARVIS-OS subsystem state."""
from __future__ import annotations

import json
import os
import socket
import time
from datetime import datetime, timezone
from pathlib import Path

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def _service(path: Path) -> str:
    return "ready" if path.exists() else "offline"


def _projects() -> str:
    try:
        age = time.time() - (RUNTIME / "jarvis/project-ready").stat().st_mtime
    except OSError:
        return "offline"
    return "ready" if 0 <= age < 8 else "offline"


def _voice_reply() -> dict | None:
    sock_path = RUNTIME / "jarvis/control.sock"
    if not sock_path.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.settimeout(0.25)
            peer.connect(str(sock_path))
            peer.sendall(b"status --json\n")
            chunks: list[bytes] = []
            while True:
                chunk = peer.recv(16384)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\n" in chunk or sum(len(c) for c in chunks) > 262144:
                    break
        line = b"".join(chunks).decode("utf-8", errors="replace").splitlines()[0]
        reply = json.loads(line)
        return reply if isinstance(reply, dict) else None
    except (OSError, ValueError, IndexError):
        return None


def _voice_state(reply: dict | None) -> str:
    if reply is None:
        return "offline"
    state = str(reply.get("state") or reply.get("connection_state") or "").lower()
    mic = reply.get("microphone") or {}
    if reply.get("muted") or state == "muted":
        return "muted"
    if mic.get("muted") or state == "microphone_muted":
        return "mic muted"
    if mic.get("volume_percent") == 0 or mic.get("issue") or state == "microphone_silent":
        return "mic error"
    if reply.get("standby") or state == "standby":
        if reply.get("local_wake"):
            return "local wake"
        return "error" if reply.get("error") else "standby"
    if state == "offline":
        return "offline"
    if state == "connecting":
        return "connecting"
    if reply.get("error") or state == "error":
        return "error"
    if reply.get("connected") is True:
        return "live"
    return "offline"


def snapshot() -> dict:
    reply = _voice_reply()
    voice = _voice_state(reply)
    if reply is not None:
        memory = "ready" if reply.get("memory_enabled") else "offline"
        control = "ready" if reply.get("control_enabled") else "offline"
        tool_count = int(reply.get("tool_count") or 0)
        voice_error = str(reply.get("error") or "")
    else:
        memory = "offline"
        control = "offline"
        tool_count = 0
        voice_error = ""
    return {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "voice": voice,
        "memory": memory,
        "control": control,
        "kernel": _service(Path("/dev/jarvis")),
        "audio": _service(RUNTIME / "pipewire-0"),
        "projects": _projects(),
        "tool_count": tool_count,
        "voice_error": voice_error,
    }
