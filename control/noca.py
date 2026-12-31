"""Explicit, single-click command path for the isolated NOCA target."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import guardian
from .noca_client import Client, NocaError

MAX_AGE = 30
STATE_ID = re.compile(r"state_[A-Za-z0-9_-]{4,122}\Z")


def _runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base or not Path(base).is_absolute():
        raise RuntimeError("NOCA needs a private XDG_RUNTIME_DIR")
    path = Path(base) / "jarvis-noca"
    path.mkdir(mode=0o700, exist_ok=True)
    for directory in (path.parent, path):
        info = directory.lstat()
        if directory.is_symlink() or not directory.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RuntimeError("NOCA runtime directory is not private")
    return path


@contextmanager
def _locked():
    root = _runtime_dir()
    lock_path = root / "lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield root / "latest.json", root / "latest.png"
    finally:
        os.close(fd)


def _publish(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _png_size(data: bytes) -> tuple[int, int]:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise RuntimeError("NOCA returned an invalid screenshot")
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if not width or not height:
        raise RuntimeError("NOCA returned an invalid screenshot")
    return width, height


def _fresh(timestamp):
    if not 0 <= time.time() - timestamp < MAX_AGE:
        raise RuntimeError("NOCA state is stale; observe again")


def observe() -> dict:
    with _locked() as (state_path, png_path):
        epoch = guardian.check_action("gui_input", {})
        state_path.unlink(missing_ok=True)
        png_path.unlink(missing_ok=True)
        started = time.time()
        state_id, png = Client().observe()
        width, height = _png_size(png)
        _fresh(started)
        guardian.check_action("gui_input", {}, epoch=epoch)
        result = {"state_id": state_id, "path": str(png_path), "width": width,
                  "height": height, "timestamp": started}
        _publish(png_path, png)
        _publish(state_path, json.dumps({**result, "epoch": epoch}).encode())
        return result


def _read_state(path, state_id, x, y):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if state["state_id"] != state_id:
            raise RuntimeError("NOCA state does not match the latest observation")
        _fresh(state["timestamp"])
        if type(x) is not int or type(y) is not int or not (0 <= x < state["width"] and 0 <= y < state["height"]):
            raise RuntimeError("NOCA click coordinates are out of bounds")
        return guardian.check_action("gui_input", {}, epoch=state["epoch"])
    except PermissionError:
        raise
    except (OSError, ValueError, KeyError, TypeError):
        raise RuntimeError("NOCA state is unavailable") from None


def click(state_id: str, x: int, y: int) -> dict:
    if not STATE_ID.fullmatch(state_id):
        raise RuntimeError("Invalid NOCA state id")
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise RuntimeError("NOCA click requires interactive terminal approval")
    with _locked() as (state_path, _):
        _read_state(state_path, state_id, x, y)
    print(f"Approve one NOCA click at ({x}, {y}) on state {state_id}? [y/N] ",
          end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip().casefold() != "y":
        raise RuntimeError("NOCA click denied")
    # Do not block another observation while waiting for the owner.
    with _locked() as (state_path, png_path):
        client = Client()
        epoch = _read_state(state_path, state_id, x, y)
        state_path.unlink()
        png_path.unlink(missing_ok=True)
        try:
            client.click(state_id, x, y, epoch=epoch)
        except NocaError:
            raise RuntimeError("NOCA dispatch unconfirmed; observe before retrying") from None
    return {"dispatched": True, "verified": False}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="jarvis computer")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("observe")
    click_parser = actions.add_parser("click")
    click_parser.add_argument("state_id")
    click_parser.add_argument("x", type=int)
    click_parser.add_argument("y", type=int)
    args = parser.parse_args(argv)
    try:
        result = observe() if args.action == "observe" else click(args.state_id, args.x, args.y)
        print(json.dumps(result))
        return 0
    except (PermissionError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("error: NOCA runtime unavailable", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
