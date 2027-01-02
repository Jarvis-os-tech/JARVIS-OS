"""CLI for memory.proactive: local proactive sources, slots, and durable card inbox."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import select
import signal
import sqlite3
import stat
import sys
import threading
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfoNotFoundError

from foundation.timezones import default_timezone

from .attention import QuietHours
from .routine import ACTIVITIES, DEFAULTS, DISCIPLINE_MODES
from .runtime import ProactiveRuntime, default_root
from .sources import SourceRevoked


def _print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), flush=True)


def _quiet(args):
    raw = getattr(args, "quiet_hours", "")
    if not raw:
        return None
    return QuietHours.parse(raw, getattr(args, "timezone", None) or default_timezone())


def _publishes(args) -> bool:
    if args.command in {"add", "checkpoint", "snooze", "complete", "cancel", "ack", "sync-legacy"}:
        return True
    if args.command == "goal":
        return args.goal_command in {"add", "checkpoint"}
    if args.command == "slot":
        return args.slot_command == "add"
    if args.command == "source":
        return args.source_command in {"add", "enable", "disable", "ingest", "ingest-all"}
    return False


def _acquire_instance_lock(lock_dir: Path, lock_name: str = "proactive-followups.lock") -> int | None:
    if not lock_dir.is_absolute():
        raise ValueError("runtime path must be absolute")
    lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    dir_info = lock_dir.lstat()
    if not stat.S_ISDIR(dir_info.st_mode) or dir_info.st_uid != os.getuid() or dir_info.st_mode & 0o077:
        raise PermissionError(f"unsafe runtime directory: {lock_dir}")
    lock_path = lock_dir / lock_name
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError(f"unsafe lock file: {lock_path}")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise


def _serve(runtime: ProactiveRuntime, args) -> int:
    quiet = _quiet(args)
    interval = args.interval
    lock_dir = getattr(runtime, "runtime_dir", None)
    if lock_dir is None:
        base = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        lock_dir = base / "jarvis"
    lock_fd = _acquire_instance_lock(Path(lock_dir))
    if lock_fd is None:
        print("jarvis proactive: already running", file=sys.stderr, flush=True)
        return 0
    stopping = False
    stop_r: int | None = None
    stop_w: int | None = None
    previous_handlers: dict[signal.Signals, Any] = {}

    def _request_stop(_signum, _frame) -> None:
        nonlocal stopping
        stopping = True
        if stop_w is not None:
            try:
                os.write(stop_w, b"\x01")
            except OSError:
                pass

    is_main = threading.current_thread() is threading.main_thread()
    try:
        stop_r, stop_w = os.pipe()
        os.set_blocking(stop_r, False)
        os.set_blocking(stop_w, False)
        if is_main:
            for sig in (signal.SIGTERM, signal.SIGINT):
                previous_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, _request_stop)
        while not stopping:
            runtime.sync_legacy_followups()
            if stopping:
                break
            for source in runtime.source_list():
                if stopping:
                    break
                if source["enabled"]:
                    try:
                        runtime.source_ingest(source["source_id"])
                    except (SourceRevoked, ValueError, OSError, sqlite3.Error):
                        continue
            if stopping:
                break
            try:
                ids = runtime.tick(quiet=quiet, desktop_notify=args.desktop_notify)
            except (OSError, sqlite3.Error) as error:
                print(f"jarvis proactive: {error}", file=sys.stderr, flush=True)
                ids = []
            if ids:
                _print(ids)
            if stopping:
                break
            ready, _, _ = select.select([stop_r], [], [], interval)
            if ready:
                try:
                    os.read(stop_r, 1024)
                except OSError:
                    pass
                break
        return 0
    finally:
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
        for fd in (stop_r, stop_w):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="jarvis-memory proactive", description=__doc__)
    parser.add_argument("--root", type=Path, help="override Jarvis proactive state directory")
    parser.add_argument("--runtime-dir", type=Path, help="override runtime directory for proactive.json")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="create or reuse a goal and schedule a checkpoint slot")
    add.add_argument("goal")
    add.add_argument("--due", required=True, type=str)
    add.add_argument("--checkpoint", default="")
    add.add_argument("--grace-minutes", type=int, default=120)
    add.add_argument("--goal-id")
    add.add_argument("--urgent", action="store_true", help="mark this check-in important for focus review")

    routine = commands.add_parser("routine", help="show or edit the local daily schedule (HH:MM)")
    for field, default in DEFAULTS.items():
        routine.add_argument("--" + field.replace("_", "-"), help=f"initially {default or 'owner or system timezone'}",
                             choices=DISCIPLINE_MODES if field == "discipline_mode" else None)

    activity = commands.add_parser("activity", help="report current activity; protected modes last until changed")
    activity.add_argument("state", choices=ACTIVITIES, nargs="?")
    activity.add_argument("--application", default="", help="application ID required for off-task (valid five minutes)")

    checkpoint = commands.add_parser("checkpoint", help="save a fresh checkpoint on a goal or pending slot")
    checkpoint.add_argument("id")
    checkpoint.add_argument("text")

    snooze = commands.add_parser("snooze", help="reschedule a pending slot or snooze a card")
    snooze.add_argument("id")
    snooze.add_argument("--due", required=True, type=str)

    for name in ("complete", "cancel"):
        past = "completed" if name == "complete" else "canceled"
        child = commands.add_parser(name, help=f"mark a goal, slot or card {past}")
        child.add_argument("id")

    for name in ("ack", "show"):
        child = commands.add_parser(name)
        child.add_argument("id")

    for name in ("inbox", "history", "pause", "resume", "stop", "status", "source-list", "sync-legacy", "publish"):
        commands.add_parser(name)

    ledger = commands.add_parser("ledger")
    ledger.add_argument("--limit", type=int, default=100)

    goal = commands.add_parser("goal")
    goal_commands = goal.add_subparsers(dest="goal_command", required=True)
    ga = goal_commands.add_parser("add")
    ga.add_argument("id")
    ga.add_argument("title")
    ga.add_argument("--folder")
    ga.add_argument("--checkpoint", default="")
    gs = goal_commands.add_parser("show")
    gs.add_argument("id")
    gc = goal_commands.add_parser("checkpoint")
    gc.add_argument("id")
    gc.add_argument("text")

    slot = commands.add_parser("slot")
    slot_commands = slot.add_subparsers(dest="slot_command", required=True)
    sa = slot_commands.add_parser("add")
    sa.add_argument("goal_id")
    sa.add_argument("--due", required=True, type=str)
    sa.add_argument("--checkpoint", default="")
    sa.add_argument("--prompt", default="")
    sa.add_argument("--grace-minutes", type=int, default=120)
    sa.add_argument("--urgent", action="store_true", help="mark this check-in important for focus review")
    ss = slot_commands.add_parser("show")
    ss.add_argument("id")

    for command in ("tick", "serve"):
        child = commands.add_parser(command)
        child.add_argument("--quiet-hours", default=os.getenv("JARVIS_PROACTIVE_QUIET_HOURS", ""))
        child.add_argument("--timezone", default=os.getenv("JARVIS_PROACTIVE_TIMEZONE"))
        child.add_argument("--desktop-notify", action="store_true")
        if command == "serve":
            child.add_argument("--interval", type=int, default=15)
        else:
            child.add_argument("--now", type=str, help="set a test clock (aware ISO timestamp)")

    source = commands.add_parser("source")
    source_commands = source.add_subparsers(dest="source_command", required=True)
    src_add = source_commands.add_parser("add")
    src_add.add_argument("id")
    src_add.add_argument("--kind", required=True, choices=("calendar", "checkpoint", "battery", "reminders", "schedule", "study"))
    src_add.add_argument("--path", required=True)
    src_add.add_argument("--scope", default="{}", help="JSON scope object")
    src_add.add_argument("--enable", action="store_true", help="opt in immediately")
    for name in ("enable", "disable", "show"):
        child = source_commands.add_parser(name)
        child.add_argument("id")
    src_ingest = source_commands.add_parser("ingest")
    src_ingest.add_argument("id")
    src_ingest.add_argument("--now", type=str)
    source_commands.add_parser("list")
    source_commands.add_parser("ingest-all")

    args = parser.parse_args(argv)
    try:
        root = args.root if args.root is not None else default_root()
        runtime = ProactiveRuntime(root, runtime_dir=args.runtime_dir)
        command = args.command
        value: Any = None
        if command == "add":
            title = args.goal
            goal_id = args.goal_id or "goal-" + hashlib.sha256(title.encode()).hexdigest()[:8]
            try:
                existing = runtime.get_goal(goal_id)
            except ValueError:
                runtime.add_goal(goal_id, title, checkpoint=args.checkpoint)
            else:
                if existing["status"] != "open":
                    raise ValueError("goal is not open")
                if args.checkpoint and existing["checkpoint"] != args.checkpoint:
                    runtime.set_checkpoint(goal_id, args.checkpoint)
            value = runtime.add_slot(goal_id, args.due, grace_minutes=args.grace_minutes, urgent=args.urgent)
        elif command == "routine":
            value = runtime.routine(**{key: vars(args)[key] for key in DEFAULTS if vars(args)[key] is not None})
        elif command == "activity":
            value = runtime.activity(args.state, application=args.application)
        elif command == "checkpoint":
            value = runtime.checkpoint(args.id, args.text)
        elif command == "snooze":
            value = runtime.reschedule(args.id, args.due)["item"]
        elif command in ("complete", "cancel"):
            value = getattr(runtime, command)(args.id)["item"]
        elif command == "ack":
            value = runtime.ack(args.id)
        elif command == "show":
            value = runtime.show(args.id)
        elif command == "inbox":
            value = runtime.inbox()
        elif command == "history":
            value = runtime.history()
        elif command == "pause":
            value = runtime.pause()
        elif command == "resume":
            value = runtime.resume()
        elif command == "stop":
            value = runtime.stop_all()
        elif command == "status":
            value = {**runtime.control_state(), "inbox": len(runtime.inbox()), "sources": len(runtime.source_list())}
        elif command == "ledger":
            value = runtime.store.ledger_entries(args.limit)
        elif command == "sync-legacy":
            value = {"imported": runtime.sync_legacy_followups()}
        elif command == "publish":
            value = runtime.publish()
        elif command == "source-list":
            value = runtime.source_list()
        elif command == "goal":
            if args.goal_command == "add":
                value = runtime.add_goal(args.id, args.title, folder=args.folder, checkpoint=args.checkpoint)
            elif args.goal_command == "show":
                value = runtime.get_goal(args.id)
            else:
                value = runtime.set_checkpoint(args.id, args.text)
        elif command == "slot":
            if args.slot_command == "add":
                value = runtime.add_slot(args.goal_id, args.due, checkpoint=args.checkpoint, prompt=args.prompt,
                                         grace_minutes=args.grace_minutes, urgent=args.urgent)
            else:
                with runtime.store.connect() as db:
                    value = runtime._slot(runtime._slot_row(db, args.id))
        elif command == "tick":
            value = runtime.tick(args.now, _quiet(args), desktop_notify=args.desktop_notify)
        elif command == "serve":
            if not 1 <= args.interval <= 300:
                raise ValueError("interval must be 1–300 seconds")
            return _serve(runtime, args)
        elif command == "source":
            if args.source_command == "add":
                try:
                    scope = json.loads(args.scope)
                except (ValueError, RecursionError):
                    raise ValueError("scope must be valid JSON") from None
                value = runtime.source_add(args.id, args.kind, args.path, scope=scope, enabled=args.enable)
            elif args.source_command == "list":
                value = runtime.source_list()
            elif args.source_command == "enable":
                value = runtime.source_enable(args.id)
            elif args.source_command == "disable":
                value = runtime.source_disable(args.id)
            elif args.source_command == "show":
                value = next((item for item in runtime.source_list() if item["source_id"] == args.id), None)
                if value is None:
                    raise ValueError("unknown source ID")
            elif args.source_command == "ingest":
                value = runtime.source_ingest(args.id, args.now)
            else:
                value = [runtime.source_ingest(item["source_id"]) for item in runtime.source_list() if item["enabled"]]
        if _publishes(args):
            runtime.publish()
        _print(value)
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError, PermissionError, ValueError, ZoneInfoNotFoundError, sqlite3.Error) as error:
        parser.exit(2, f"jarvis proactive: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
