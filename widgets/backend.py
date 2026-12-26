"""Command-line and NDJSON event entry point for native JARVIS dynamic widgets."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from . import protocol, store
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import protocol
    import store


def _read_json_arg(raw, file_path: Path | None = None, *, limit: int = 65536):
    if file_path == Path("-"):
        source = sys.stdin.readline(limit + 1)
    else:
        source = file_path.read_text(encoding="utf-8") if file_path else raw
    if source is None:
        raise ValueError("Provide --data or --data-file")
    if len(source.encode("utf-8")) > limit:
        raise ValueError("Widget input exceeds size limit")
    value = json.loads(source)
    protocol._check_data(value)
    return value


def apply_event(event: dict, manager: store.WidgetStore) -> dict:
    protocol.validate_event(event)
    action, identifier, payload = event["action"], event["id"], event.get("payload", {})
    if action in ("spawn_widget", "update_widget"):
        return manager.show(
            payload["kind"], payload.get("title", "JARVIS"), payload.get("data", {}),
            widget_id=identifier, revision=payload.get("revision", 0),
            reopen=payload.get("reopen", False),
            expires_seconds=payload.get("expires_seconds", store.DEFAULT_EXPIRY),
            presentation=payload.get("presentation", "floating"),
        )
    if action == "pin_widget":
        return manager.manage(identifier, "pin" if payload.get("pinned", True) else "unpin")
    if action == "dismiss_widget":
        return manager.manage(identifier, "dismiss")
    if action == "restore_widget":
        return manager.show(
            payload["kind"], payload.get("title", "JARVIS"), payload.get("data", {}),
            widget_id=identifier, revision=payload.get("revision", 0), reopen=True,
            expires_seconds=payload.get("expires_seconds", store.DEFAULT_EXPIRY),
        )
    raise ValueError("Unsupported widget event")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Native JARVIS dynamic widgets")
    sub = parser.add_subparsers(dest="command", required=True)

    show = sub.add_parser("show", help="create or update a validated widget")
    show.add_argument("kind", choices=sorted(store.KINDS))
    show.add_argument("--title", default="JARVIS")
    source = show.add_mutually_exclusive_group(required=True)
    source.add_argument("--data", help="JSON payload")
    source.add_argument("--data-file", type=Path, help="Read private JSON from a file")
    show.add_argument("--id", default="")
    show.add_argument("--floating", action="store_true")
    show.add_argument("--canvas", action="store_true")
    show.add_argument("--expires", type=int, default=store.DEFAULT_EXPIRY)
    show.add_argument("--revision", type=int, default=0)
    show.add_argument("--reopen", action="store_true")

    manage = sub.add_parser("manage", help="pin, dismiss, select or save widget state")
    manage.add_argument("id")
    manage.add_argument("action", choices=("dismiss", "pin", "unpin", "float", "canvas",
                                           "select", "state", "focus"))
    manage.add_argument("--index", type=int)
    manage.add_argument("--dismiss", action="store_true")
    state = manage.add_mutually_exclusive_group()
    state.add_argument("--data", help="Inline JSON state payload")
    state.add_argument("--state-file", type=Path, help="Read state JSON from a file")

    event = sub.add_parser("event", help="apply one validated NDJSON widget event from stdin")
    event.add_argument("--frame", help="one JSON event line instead of stdin")

    sub.add_parser("status")
    sub.add_parser("snapshot")
    clear = sub.add_parser("clear")
    clear.add_argument("--all", action="store_true")
    sub.add_parser("prune")
    interact = sub.add_parser("interact")
    interact.add_argument("id")
    interact.add_argument("mode", choices=("on", "off"))
    pause = sub.add_parser("pause")
    pause.add_argument("mode", nargs="?", choices=("on", "off"), default="on")
    submit = sub.add_parser("submit")
    submit.add_argument("id")
    submit.add_argument("prompt")
    submit.add_argument("--revision", type=int)
    submit.add_argument("--state", help="Inline JSON state payload")
    submit.add_argument("--state-file", type=Path, help="Read state JSON from a file")

    args = parser.parse_args(argv)
    if args.command == "event" and args.frame is None:
        args.frame = sys.stdin.readline(protocol.MAX_EVENT_BYTES + 1)
    with store.locked_store() as manager:
        return _dispatch(args, manager)


def _dispatch(args, manager):
    try:
        if args.command == "show":
            data = _read_json_arg(args.data, args.data_file)
            result = manager.show(
                args.kind, args.title, data, widget_id=args.id,
                expires_seconds=args.expires, revision=args.revision,
                reopen=args.reopen,
                presentation="canvas" if args.canvas else "floating",
            )
        elif args.command == "manage":
            values = _read_json_arg(args.data, args.state_file) if (args.data or args.state_file) else None
            result = manager.manage(args.id, args.action, index=args.index,
                                    dismiss_after=args.dismiss, values=values)
        elif args.command == "event":
            result = apply_event(protocol.decode_event(args.frame.encode("utf-8")), manager)
        elif args.command == "status":
            result = manager.status()
        elif args.command == "snapshot":
            snapshot = manager._publish()
            print(store.compact(snapshot))
            return 0
        elif args.command == "clear":
            result = manager.clear_all() if args.all else manager.clear()
        elif args.command == "prune":
            result = manager.prune()
        elif args.command == "interact":
            manager.interact(args.id, args.mode == "on")
            result = {"ok": True, "id": args.id, "interacting": args.mode == "on"}
        elif args.command == "pause":
            manager.pause(args.mode == "on")
            result = {"ok": True, "paused": args.mode == "on"}
        elif args.command == "submit":
            values = _read_json_arg(args.state, args.state_file) if (args.state or args.state_file) else {}
            if args.revision is not None:
                if __package__:
                    from .projects import apply_widget
                else:
                    from projects import apply_widget
                result = apply_widget(manager, args.id, args.prompt, values, args.revision)
            else:
                result = manager.submit(args.prompt, widget_id=args.id, values=values)
        else:
            raise ValueError("Unknown widget command")
        if manager.session_error and args.command != "status":
            raise ValueError(manager.session_error)
        print(store.compact(result))
        return 0 if result.get("ok") is not False else 1
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError,
            protocol.ProtocolError) as error:
        print(store.compact({"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
