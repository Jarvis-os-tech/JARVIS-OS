"""Local project commands and the native panels' two permitted actions."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import stat
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from widgets.project_store import ProjectStore, WorkspaceError, identifier, now
from widgets.store import MAX_DATA_BYTES, _safe_dir, compact
from widgets.workspace import compile_workspace

PREFIX = "jarvis_project_"
PREVIEW = "Preview project file: "
PLAN = re.compile(r"(?:^|/)(?:project[ _-]*)?plan\.(?:md|markdown|txt)$", re.IGNORECASE)
LABELS = {"idea": "", "decision": "Decision: ", "note": "Note: "}
EXCLUDED = {".stl", ".step", ".stp", ".3mf", ".obj", ".glb", ".gltf", ".scad", ".fcstd", ".gcode",
            ".pdf", ".png", ".jpg", ".jpeg", ".webp"}


@contextmanager
def locked_projects():
    # Lock the directory, not workspace.json: every metadata save replaces its inode.
    root = _safe_dir(Path.home() / ".local/share/jarvis/projects")
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        workspace = root / "workspace.json"
        if workspace.is_symlink() or workspace.exists() and not workspace.is_file():
            raise WorkspaceError("Unsafe workspace metadata.")
        yield ProjectStore(root)
    finally:
        os.close(fd)


def active_project(store):
    pid = store.active()
    if pid is None:
        raise WorkspaceError("Open a project first.")
    project = store.project(pid)
    if (project["id"] != pid or type(project["revision"]) is not int or project["revision"] < 0
            or not isinstance(project["cards"], list)):
        raise WorkspaceError("Invalid project metadata.")
    return project


def project_data(project, files):
    ideas, tasks = [], []
    for card in project["cards"]:
        kind = card["kind"]
        if kind in LABELS:
            ideas.append({"id": card["id"], "label": LABELS[kind] + card["title"],
                          "detail": card.get("body", "")[:300]})
        elif kind == "task":
            tasks.append({"id": "task_" + identifier(card["id"]), "label": card["title"],
                          "done": card.get("done", False)})
    data = {"revision": project["revision"], "brief": (project["brief"].strip() or "No project brief yet.")[:2000],
            "ideas": ideas[-12:], "tasks": tasks[-30:], "plan": [], "files": []}
    # Reserve space for the plan. Adding a file must not change the task or idea selection.
    while len(compact(data).encode()) > MAX_DATA_BYTES - 12000:
        if len(data["ideas"]) > 1:
            data["ideas"].pop(0)
        elif data["tasks"]:
            data["tasks"].pop(0)
        else:
            raise WorkspaceError("Project entries exceed the widget size limit.")
    for entry in files:
        path = entry["path"]
        if (entry["folder"] or Path(path).suffix.lower() in EXCLUDED or len(path) > 512
                or "\\" in path or not path.strip() or any(ord(c) < 32 for c in path)):
            continue
        if not data["plan"] and PLAN.search(path):
            section = "plan"
        elif len(data["files"]) < 24:
            section = "files"
        else:
            continue
        data[section].append({"label": path, "prompt": PREVIEW + path})
        if data["plan"] and len(data["files"]) == 24:
            break
    while data["files"] and len(compact(data).encode()) > MAX_DATA_BYTES - 64:
        data["files"].pop()
    return data


def activation(store):
    # A close and reopen can both happen between publisher ticks.
    info = (store.root / "workspace.json").stat()
    return f"{info.st_ino}:{info.st_mtime_ns}"


def preview(store, pid, path, *, offset=0, limit=16000):
    target = store.path(pid, path)
    info = target.stat()
    if (target.suffix.lower() in EXCLUDED or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1 or info.st_uid != os.getuid()):
        raise WorkspaceError("Choose a local text file in the project.")
    result = store.read_file(pid, path, offset=offset, limit=limit)
    if "content" not in result:
        raise WorkspaceError("Only UTF-8 text files can be previewed.")
    return result


def apply_widget(manager, identifier, prompt, values, revision):
    """Called with the widget lock held. Always acquire the project lock second."""
    if not isinstance(prompt, str):
        raise WorkspaceError("Choose an action from the panel.")

    widget = next((w for w in manager.state["widgets"] if w["id"] == identifier), None)
    if (manager.session_error or not widget or type(revision) is not int
            or widget["revision"] != revision or not isinstance(values, dict)):
        raise WorkspaceError("This panel changed. Use the current project panel.")
    with locked_projects() as store:
        project = active_project(store)
        pid = project["id"]
        workspace = PREFIX + pid
        group = manager.state["workspaces"].get("id:" + workspace, {})
        section = widget.get("section")
        if (section not in ("tasks", "plan", "files") or widget.get("workspace") != workspace
                or identifier != workspace + "__" + section or group.get("revision") != revision
                or group.get("project_revision") != project["revision"]
                or group.get("activation") != activation(store)):
            raise WorkspaceError("The project changed. Use the current project panel.")
        data = project_data(project, store.files(pid))
        panel = next((p for p in compile_workspace(data)["panels"] if p["section"] == section), None)
        if not panel or widget["data"] != panel["view"]:
            raise WorkspaceError("This panel is out of date.")

        if section == "tasks":
            state = panel["view"]["state"]
            if (prompt != "Apply these task selections" or not values or values.keys() - state.keys()
                    or any(type(value) is not bool for value in values.values())):
                raise WorkspaceError("Choose tasks from this panel.")
            changes = {key: value for key, value in values.items() if state[key] != value}
            if changes:
                for card in project["cards"]:
                    key = "task_" + card["id"]
                    if card["kind"] == "task" and key in changes:
                        card.update(done=changes[key], updated_at=now())
                store.save(project)
            manager.manage(identifier, "state", values={**state, **values})
            return {"ok": True, "status": "saved"}

        path = next((row["label"] for row in data[section] if row["prompt"] == prompt), None)
        if values or not path:
            raise WorkspaceError("Choose a file from this panel.")
        result = preview(store, pid, path, limit=7900)
        body = result["content"] + ("\n\n[Preview truncated]" if result["truncated"] else "")
        return manager.show("text", Path(path).name[:160], {"text": body})


def _summary(project):
    return {key: project[key] for key in ("id", "name", "revision", "brief")}


def _dispatch(store, args):
    command = args.command
    if command == "list":
        return store.execute("list_projects", {})
    if command == "create":
        project = store.execute("create_project", {"name": args.name, "brief": args.brief,
                                                   "auto_demo_image": False})
    elif command == "open":
        projects = store.projects()
        matches = [p for p in projects if p["id"] == args.name]
        if not matches:
            matches = [p for p in projects if p["name"].casefold() == args.name.casefold()]
        if len(matches) != 1:
            raise WorkspaceError("Use a unique project name or an ID from 'jarvis projects list'.")
        pid = matches[0]["id"]
        if pid != store.active():
            store.execute("open_project", {"project_id": pid})
        project = active_project(store)
    elif command == "status" and store.active() is None:
        return {"active_id": None, "project": None, "files": []}
    else:
        project = active_project(store)
        pid = project["id"]
        if command == "status":
            cards = [c for c in project["cards"] if c["kind"] in LABELS or c["kind"] == "task"]
            return {"active_id": pid, "project": {**_summary(project), "cards": cards},
                    "files": store.files(pid)}
        if args.project is not None and identifier(args.project) != pid:
            raise WorkspaceError("A different project is open.")
        if args.revision is not None and args.revision != project["revision"]:
            raise WorkspaceError("The project changed. Run 'jarvis projects status' first.")
        if command == "close":
            return store.execute("close_project", {"project_id": pid})
        if command == "preview":
            return preview(store, pid, args.path, offset=args.offset)
        if command == "brief":
            if project["brief"] and args.revision is None:
                raise WorkspaceError("To replace the brief, pass --revision from 'jarvis projects status'.")
            project = store.execute("update_project", {"project_id": pid, "brief": args.text})
        else:
            card = store.execute("save_card", {"project_id": pid, "kind": command,
                                               "title": args.title, "body": args.body})
            return {"active_id": pid, "revision": store.project(pid)["revision"], "card": card}
    return {"active_id": project["id"], "project": _summary(project)}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="jarvis projects", description="Manage local Jarvis projects.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list project names and IDs")
    sub.add_parser("status", help="show the open project, revision, cards and file paths")
    create = sub.add_parser("create", help="create and open a project")
    create.add_argument("name")
    create.add_argument("--brief", default="")
    sub.add_parser("open", help="open by name or ID").add_argument("name")
    active = argparse.ArgumentParser(add_help=False)
    active.add_argument("--project", metavar="ID", help="require this project to be open")
    active.add_argument("--revision", type=int, help="require the revision shown by status")
    sub.add_parser("close", parents=[active], help="close the open project")
    for kind in ("idea", "task"):
        card = sub.add_parser(kind, parents=[active], help=f"add a project {kind}")
        card.add_argument("title")
        card.add_argument("--body", default="")
    brief = sub.add_parser("brief", parents=[active], help="set the brief; use --revision to replace it")
    brief.add_argument("text")
    read = sub.add_parser("preview", parents=[active], help="read text at a relative project path")
    read.add_argument("path")
    read.add_argument("--offset", type=int, default=0, help="start at this character offset")
    args = parser.parse_args(argv)
    try:
        with locked_projects() as store:
            result = _dispatch(store, args)
        print(json.dumps({"ok": True, **result}, allow_nan=False))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main())
