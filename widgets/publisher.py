#!/usr/bin/env python3
"""Publish the active local Jarvis project to the native widget store."""
from __future__ import annotations

import fcntl
import hashlib
import os
import socketserver
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kernel.ipc import same_user_socket, unlink_owned_socket, user_socket
from widgets import protocol
from widgets.projects import (
    PREFIX,
    activation,
    active_project,
    locked_projects,
    project_data,
)
from widgets.store import (
    VISIBLE_SLOTS,
    _atomic_write,
    compact,
    locked_store,
    runtime_dir,
)
from widgets.workspace import SECTIONS, compile_workspace


def _snapshot(store):
    if store.active() is None:
        return None
    project = active_project(store)
    data = project_data(project, store.files(project["id"]))
    return PREFIX + project["id"], project["name"], activation(store), data


def _retire(state, current):
    """Remove only our previous panels, retaining a revision floor for a later open."""
    changed = False
    for key, group in list(state["workspaces"].items()):
        workspace = key.removeprefix("id:")
        if workspace == current or not (workspace.startswith(PREFIX) and group.get("activation")):
            continue
        changed = True
        for section in SECTIONS:
            panel = workspace + "__" + section
            marker = state["dismissed"].get("id:" + panel)
            if marker and marker["workspace"] == workspace:
                del state["dismissed"]["id:" + panel]
        for widget in list(state["widgets"]):
            if widget.get("workspace") == workspace:
                state["widgets"].remove(widget)
                state["drafts"].pop(widget["id"], None)
                if state["lastActive"] == widget["id"]:
                    state["lastActive"] = ""
        group.update(activation=None, digest="", closed=True)
    return changed


def update(manager, item):
    if manager.session_error:
        raise ValueError(manager.session_error)
    manager.prune()
    state = manager.state
    if item is None:
        if _retire(state, None):
            manager.save()
    else:
        workspace, title, opened, data = item
        key = "id:" + workspace
        old = state["workspaces"].get(key)
        revision = data["revision"]
        source = hashlib.sha256(compact([title, data["brief"], data["ideas"], data["tasks"]]).encode()).hexdigest()
        if old:
            if "project_revision" not in old:
                raise ValueError("Project ID already belongs to another workspace")
            if (revision < old["project_revision"]
                    or revision == old["project_revision"] and source != old["source"]):
                raise ValueError("Project revision is out of date")
        panel_ids = {workspace + "__" + section for section in SECTIONS}
        if any(w["id"] in panel_ids and w.get("workspace") != workspace for w in state["widgets"]):
            raise ValueError("Project panel ID already belongs to another widget")
        _retire(state, workspace)
        switched = old and old["activation"] != opened
        if (old and not switched and revision == old["project_revision"]
                and old["digest"] == compact([title, compile_workspace(data)["panels"]])):
            return
        if old:
            # A project switch can reopen a retired group. Keep individual dismissals across edits.
            old["closed"] = False
            if switched:
                for panel in panel_ids:
                    marker = state["dismissed"].get("id:" + panel)
                    if marker and marker["workspace"] == workspace:
                        del state["dismissed"]["id:" + panel]
        generation = max(revision, old["revision"] + 1 if old else 1)
        result = manager.show("workspace", title, {**data, "revision": generation},
                              widget_id=workspace, expires_seconds=0)
        if result.get("status") != "presented" or manager.session_error:
            raise ValueError("Cannot publish project")
        state["workspaces"][key].update(project_revision=revision, source=source, activation=opened)
        manager.save()
    if manager.session_error:
        raise ValueError(manager.session_error)


def _voice_card(args):
    """Build data only. A voice request cannot supply paths, actions, IDs or QML."""
    if not isinstance(args, dict):
        raise TypeError("Invalid widget")
    kind, title = args["kind"], args["title"]
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise ValueError("Invalid title")
    fields = args.keys() - {"kind", "title"}
    if kind == "note" and fields == {"text"} and isinstance(args["text"], str) and args["text"].strip():
        return "text", {"text": args["text"]}
    items = args["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 32 or any(
            not isinstance(label, str) or not label.strip() or len(label) > 160 for label in items):
        raise ValueError("Invalid items")
    if kind == "meters" and fields == {"items"}:
        return "live", {"meters": items}
    if kind == "checklist" and fields == {"items"}:
        tasks = [{"type": "toggle", "label": label, "bind": f"task_{i}"} for i, label in enumerate(items)]
        return "view", {"state": {task["bind"]: False for task in tasks},
                        "layout": {"type": "column", "children": tasks}}
    if kind == "chart" and fields == {"items", "values"}:
        return "chart", {"labels": items, "values": args["values"]}
    raise ValueError("Unsupported widget")


class WidgetRequest(socketserver.StreamRequestHandler):
    timeout = 1

    def handle(self):
        try:
            args = protocol.decode_frame(self.rfile.readline(protocol.MAX_EVENT_BYTES + 1))
            kind, data = _voice_card(args)
            with locked_store() as manager:
                manager.prune()
                if sum(w["pinned"] for w in manager.state["widgets"]) >= VISIBLE_SLOTS:
                    reply = {"status": "blocked", "errorCode": "cards_pinned"}
                else:
                    result = manager.show(kind, args["title"], data, widget_id="voice_" + uuid4().hex,
                                          expires_seconds=0)
                    reply = {"status": "succeeded" if result.get("visible") and not manager.session_error else "failed"}
        except (OSError, KeyError, ValueError, TypeError, RecursionError, OverflowError):
            reply = {"status": "failed", "errorCode": "invalid_or_unavailable_widget"}
        try:
            self.wfile.write(compact(reply).encode() + b"\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass


class _WidgetServer(socketserver.UnixStreamServer):
    def verify_request(self, request, client_address):
        return same_user_socket(request)


@contextmanager
def _publisher_socket(path):
    # Serialize stale-socket recovery through listen, not just bind.
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        try:
            node = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISSOCK(node.st_mode) or node.st_uid != os.getuid():
                raise PermissionError('Refusing to replace an unowned or non-socket widget path')
            try:
                with user_socket(path, 1):
                    raise RuntimeError('Widget publisher already running')
            except (ConnectionRefusedError, FileNotFoundError):
                unlink_owned_socket(path, (node.st_dev, node.st_ino))
        server = _WidgetServer(str(path), WidgetRequest)
        try:
            node = path.lstat()
            path.chmod(0o600)
        except BaseException:
            server.server_close()
            raise
    finally:
        os.close(directory)
    try:
        yield server
    finally:
        unlink_owned_socket(path, (node.st_dev, node.st_ino))
        server.server_close()


def run():
    ready = runtime_dir() / "project-ready"
    with _publisher_socket(protocol.socket_path()) as server:
        _publish_projects(server, ready)


def _publish_projects(server, ready):
    previous = object()
    failed = False
    try:
        while True:
            try:
                with locked_projects() as store:
                    item = _snapshot(store)
                if item != previous:
                    # Widget submissions take these locks in this order. Re-read
                    # under both so a concurrent edit cannot publish an old snapshot.
                    with locked_store() as manager, locked_projects() as store:
                        item = _snapshot(store)
                        update(manager, item)
                    previous = item
                _atomic_write(ready, "")
                failed = False
            except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
                ready.unlink(missing_ok=True)
                if not failed:
                    print(f"Cannot publish Jarvis project: {error}", file=sys.stderr)
                failed = True
            deadline = time.monotonic() + 2
            while (remaining := deadline - time.monotonic()) > 0:
                server.timeout = remaining
                server.handle_request()
    finally:
        ready.unlink(missing_ok=True)


if __name__ == "__main__":
    run()
