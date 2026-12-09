"""Manage and run local proactive follow-ups without a live voice session."""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import time
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfoNotFoundError

from memory.config import load_config
from memory.paths import get_config_dir

from .followups import Followups, QuietHours

if TYPE_CHECKING:
    from .control import AutonomyState
    from .followups import Followup


def _default_root() -> Path:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    config = load_config(config_home / "jarvis-voice" / "config.toml")
    return Path(config.memory.path or get_config_dir()).expanduser() / "proactive"


def _json_default(obj: Followup | AutonomyState) -> dict[str, object] | str:
    return asdict(obj) if is_dataclass(obj) else str(obj)


def _print(value: Followup | AutonomyState | list[Followup] | list[str]) -> None:
    print(json.dumps(value, default=_json_default,
                     ensure_ascii=False, indent=2), flush=True)


def _pulse(count: int) -> None:
    exe = shutil.which("notify-send")
    if not exe:
        return
    # Do not expose goals/checkpoints in an OS notification preview.
    try:
        result = subprocess.run(
            [exe, "--app-name=Jarvis", "Jarvis follow-up", f"{count} new in your Jarvis inbox."],
            check=False, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if result.returncode:
            logging.warning("Desktop notification unavailable; follow-ups are still in the inbox")
    except (OSError, subprocess.TimeoutExpired):
        logging.warning("Desktop notification unavailable; follow-ups are still in the inbox")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="override Jarvis proactive state directory")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add")
    add.add_argument("goal")
    add.add_argument("--due", required=True, type=datetime.fromisoformat)
    add.add_argument("--checkpoint", default="")
    add.add_argument("--grace-minutes", type=int, default=120)

    checkpoint = commands.add_parser("checkpoint")
    checkpoint.add_argument("id")
    checkpoint.add_argument("text")

    snooze = commands.add_parser("snooze")
    snooze.add_argument("id")
    snooze.add_argument("--due", required=True, type=datetime.fromisoformat)

    for command in ("complete", "cancel", "ack", "show"):
        commands.add_parser(command).add_argument("id")
    for command in ("inbox", "history", "pause", "resume", "stop"):
        commands.add_parser(command)

    for command in ("tick", "serve"):
        child = commands.add_parser(command)
        child.add_argument("--quiet-hours", default=os.getenv("JARVIS_FOLLOWUP_QUIET_HOURS", ""))
        child.add_argument("--timezone", default=os.getenv("JARVIS_FOLLOWUP_TIMEZONE", "UTC"))
        child.add_argument("--desktop-notify", action="store_true")
        if command == "serve":
            child.add_argument("--interval", type=int, default=15)
        else:
            child.add_argument("--now", type=datetime.fromisoformat, help="set a test clock")

    args = parser.parse_args(argv)
    try:
        store = Followups(args.root or _default_root())
        command = args.command
        value: Followup | AutonomyState | list[Followup] | list[str]
        if command == "add":
            value = store.add(args.goal, args.due, checkpoint=args.checkpoint,
                              grace_minutes=args.grace_minutes)
        elif command == "checkpoint":
            value = store.update(args.id, checkpoint=args.text)
        elif command == "snooze":
            value = store.update(args.id, due=args.due)
        elif command in {"complete", "cancel"}:
            value = store.close(args.id, {"complete": "completed", "cancel": "cancelled"}[command])
        elif command in {"ack", "show"}:
            value = (store.ack if command == "ack" else store.get)(args.id)
        elif command in {"inbox", "history"}:
            value = (store.inbox if command == "inbox" else store.history)()
        elif command in {"pause", "resume", "stop"}:
            value = {"pause": store.control.pause, "resume": store.control.resume,
                     "stop": store.control.stop_all}[command]()
        else:
            quiet = QuietHours.parse(args.quiet_hours, args.timezone) if args.quiet_hours else None
            if command == "serve" and not 1 <= args.interval <= 300:
                raise ValueError("interval must be 1–300 seconds")
            while True:
                value = store.tick(getattr(args, "now", None), quiet=quiet)
                if value and args.desktop_notify and store.control.get_state().can_run:
                    _pulse(len(value))
                if command == "tick":
                    break
                time.sleep(args.interval)
        _print(value)
        return 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, ZoneInfoNotFoundError, OSError, sqlite3.Error) as error:
        parser.exit(2, f"jarvis follow-ups: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
