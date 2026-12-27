"""Local PyO3 Hyprland IPC & frame hashing, with pure-Python fallback.

Uses `control/jarvis_native.abi3.so` when available for low-latency Hyprland
Unix socket queries (`j/<kind>`), event stream filtering, and SHA-256 frame
digests. Falls back cleanly to pure Python if the compiled extension is absent.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import time
from pathlib import Path
from typing import Any

try:
    from .jarvis_native import desktop_change, frame_digest, query
except ImportError:
    BACKEND = "python"

    def query(connection, command, check):
        connection.sendall(f"j/{command}".encode())
        data = bytearray()
        while True:
            check()
            chunk = connection.recv(65536)
            if not chunk:
                return bytes(data)
            if len(data) + len(chunk) > 2 << 20:
                raise OverflowError("output_too_large")
            data.extend(chunk)

    def desktop_change(events: bytes) -> bool:
        ignored = (b"", b"windowtitle", b"windowtitlev2", b"activelayout", b"submap", b"urgent")
        return any(line.partition(b">")[0] not in ignored for line in events.split(b"\n"))

    def frame_digest(stream, prefix: bytes) -> str:
        digest = hashlib.sha256(prefix)
        while data := stream.read(65536):
            digest.update(data)
        return digest.hexdigest()
else:
    BACKEND = "rust"


def hypr_socket_path(sock_name: str = ".socket.sock") -> Path | None:
    """Resolve the active Hyprland UNIX socket path for the current user session."""
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    hypr_root = Path(runtime) / "hypr"
    if not hypr_root.is_dir():
        return None
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "").strip()
    if sig and "/" not in sig and ".." not in sig:
        candidate = hypr_root / sig / sock_name
        if candidate.is_socket():
            return candidate
    try:
        candidates = [
            entry / sock_name
            for entry in sorted(hypr_root.iterdir())
            if entry.is_dir() and (entry / sock_name).is_socket()
        ]
    except OSError:
        return None
    return candidates[0] if len(candidates) == 1 else (candidates[0] if candidates else None)


def hypr_socket_query(command: str, timeout: float = 2.0) -> bytes | None:
    """Execute a `j/<command>` read query directly over Hyprland's UNIX socket."""
    sock_path = hypr_socket_path(".socket.sock")
    if sock_path is None:
        return None
    deadline = time.monotonic() + timeout

    def _check():
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Hyprland IPC timeout on {command}")

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(str(sock_path))
            return bytes(query(conn, command, _check))
    except (OSError, TimeoutError, OverflowError, ValueError):
        return None


def hypr_query_json(kind: str, timeout: float = 2.0) -> Any | None:
    """Return parsed JSON from Hyprland's direct socket IPC, or None on unavailability."""
    raw = hypr_socket_query(kind, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, ValueError):
        return None
