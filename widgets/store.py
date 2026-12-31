"""Single native owner of JARVIS dynamic widgets.

Validated view data only: the shell renders trusted QML components driven by
these records and never executes generated QML, HTML or scripts.
"""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import math
import os
import re
import stat
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

try:
    from .native_cards import line_chart, objects
    from .native_cards import view as native_view
    from .view_schema import runtime_image, string, validate_view
    from .workspace import SECTIONS, compile_workspace
except ImportError:
    from native_cards import line_chart, objects  # type: ignore[no-redef]
    from native_cards import view as native_view  # type: ignore[no-redef]
    from view_schema import runtime_image, string, validate_view  # type: ignore[no-redef]
    from workspace import SECTIONS, compile_workspace  # type: ignore[no-redef]

VERSION = 1
ENGINE = "jarvis-native-v1"
MAX_WIDGETS = 24
VISIBLE_SLOTS = 5
MAX_DATA_BYTES = 48000
MAX_SESSION_BYTES = 16 * 1024 * 1024
DEFAULT_EXPIRY = 120
WIDGET_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
WORKSPACE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
FIELDS = {
    "live": {"meters"},
    "workspace": {"brief", "files", "ideas", "plan", "tasks", "revision", "reopen"},
    "metric": {"value", "unit", "detail"}, "list": {"items"},
    "actions": {"buttons"}, "form": {"fields", "submit"},
    "choices": {"prompt", "target_kind", "items", "cancel_label"},
    "text": {"text", "actions"}, "qr": {"content"},
    "pip": {"path", "caption", "actions"},
    "3d": {"script", "caption", "actions"},
    "image": {"path", "caption", "actions"},
    "table": {"columns", "rows"},
    "chart": {"labels", "values", "unit", "mode", "points"},
    "progress": {"text", "value", "maximum", "actions"},
    "view": {"state", "computed", "layout", "width"},
}
KINDS = frozenset(FIELDS)
NATIVE_KINDS = KINDS - {"3d"}
COMPILED_KINDS = {"view", "text", "table", "chart", "progress", "image", "pip", "live"}


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def now():
    return datetime.now(UTC).isoformat()


def _safe_dir(path: Path) -> Path:
    # Create missing parents privately too: mkdir(parents=True) applies mode
    # only to the leaf, leaving intermediate state directories world-readable.
    missing = []
    cursor = path
    while not (cursor.exists() or cursor.is_symlink()):
        missing.append(cursor)
        if cursor == cursor.parent:
            break
        cursor = cursor.parent
    for directory in reversed(missing):
        directory.mkdir(mode=0o700)
    path.mkdir(exist_ok=True, mode=0o700)
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError("Widget state directory must be private and owned by this user")
    return path


def _atomic_write(path: Path, payload: str, *, limit: int = MAX_SESSION_BYTES) -> None:
    data = payload.encode("utf-8")
    if len(data) > limit:
        raise ValueError("Widget state exceeds size limit")
    _safe_dir(path.parent)
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError("Widget state path is unsafe")
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def session_dir() -> Path:
    root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "jarvis/widget-session"
    return _safe_dir(root)


def runtime_dir() -> Path:
    root = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "jarvis"
    return _safe_dir(root)


def state_path() -> Path:
    directory = session_dir()
    native = directory / "native.json"
    return native if native.exists() else directory / "session.json"


def snapshot_path() -> Path:
    return runtime_dir() / "widgets.json"


def request_path() -> Path:
    return runtime_dir() / "widget-request.json"


def finite_number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e12:
        raise ValueError("Expected a bounded finite number")
    return value


def _actions(data):
    if not isinstance(data["actions"], list) or len(data["actions"]) > 16:
        raise ValueError("Too many actions")
    result = []
    for item in data["actions"]:
        if not isinstance(item, dict):
            raise TypeError("Invalid action")
        result.append({
            "label": string(item.get("label", ""), 40),
            "action": string(item.get("action", ""), 40),
            **({"prompt": string(item["prompt"], 100)} if "prompt" in item else {}),
            "primary": bool(item.get("primary", False)),
        })
    return result


def _qr_image(content):
    try:
        import qrcode
    except ImportError as error:
        raise ValueError("The qrcode package is required for QR widgets") from error
    if not string(content, 2953).strip():
        raise ValueError("QR content cannot be empty")
    try:
        image = qrcode.make(content)
    except qrcode.exceptions.DataOverflowError as error:
        raise ValueError("Content exceeds QR capacity") from error
    assets = _safe_dir(runtime_dir() / "assets")
    with tempfile.NamedTemporaryFile(dir=assets, prefix="qr-", suffix=".png", delete=False) as output:
        path = Path(output.name)
        try:
            image.save(output, format="PNG")
        except OSError:
            path.unlink(missing_ok=True)
            raise
    return {"source": path.as_uri(), "caption": ""}


def _legacy_3d(title, data):
    if __package__:
        from .three_compiler import compile_3d
    else:
        from three_compiler import compile_3d
    if not isinstance(data.get("script"), str) or not data["script"].strip():
        raise ValueError("3D widget requires a Three.js script")
    caption = string(data.get("caption", ""), 1000)
    actions = _actions(data) if "actions" in data else []
    result = compile_3d(data["script"], title)
    if not result["valid"]:
        raise ValueError("3D script error: " + result["error"])
    model = result["model_path"]
    result.update(caption=caption, actions=[
        {"label": "Inspect 3D", "action": "inspect_3d:" + model, "primary": True},
        {"label": "Export GLB", "action": "export_glb:" + model, "primary": False},
        *actions,
    ])
    return result


def validate(kind: str, data: dict, *, compiled=False) -> dict:
    if kind not in (COMPILED_KINDS if compiled else NATIVE_KINDS) or not isinstance(data, dict):
        raise ValueError("Unsupported widget kind or data")
    fields = FIELDS[kind]
    if compiled and kind in ("image", "pip"):
        fields = {"source", "caption", "actions"}
    if data.keys() - fields:
        raise ValueError("Unexpected widget fields")
    if len(compact(data).encode("utf-8")) > MAX_DATA_BYTES:
        raise ValueError("Widget data exceeds 48 KiB")
    if kind == "qr":
        return _qr_image(data.get("content"))
    if kind == "live":
        meters = data.get("meters")
        if (not isinstance(meters, list) or not 1 <= len(meters) <= 5
                or any(key not in ("cpu", "memory", "battery", "network", "audio") for key in meters)
                or len(set(meters)) != len(meters)):
            raise ValueError("Choose distinct live system meters")
        return {"meters": meters}
    if kind == "workspace":
        return compile_workspace(data)
    if kind in {"metric", "list", "actions", "form", "choices"}:
        return native_view(kind, data)
    if kind == "view":
        return validate_view(data)
    if kind == "text":
        out = {"text": string(data.get("text", ""), 8000)}
        if "actions" in data:
            out["actions"] = _actions(data)
        return out
    if kind in ("image", "pip"):
        if compiled:
            source = string(data.get("source"), MAX_DATA_BYTES)
            path = Path(unquote(urlsplit(source).path))
            if not path.is_absolute() or path.as_uri() != source or path.resolve() != path:
                raise ValueError("Expected a local image URI")
            path = runtime_image(str(path))
            info = path.stat()
        else:
            path = Path(string(data.get("path"), 4096)).expanduser().resolve(strict=True)
            info = path.stat()
        if not stat.S_ISREG(info.st_mode) or path.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError("Choose a local supported image file")
        if info.st_size > 128 * 1024 * 1024:
            raise ValueError("Image exceeds the 128 MiB widget limit")
        out = {"source": path.as_uri(), "caption": string(data.get("caption", ""), 1000)}
        if "actions" in data:
            out["actions"] = _actions(data)
        return out
    if kind == "table":
        columns, rows = data.get("columns"), data.get("rows")
        if not isinstance(columns, list) or not 1 <= len(columns) <= 8:
            raise ValueError("Tables need 1–8 columns")
        columns = [string(item, 100) for item in columns]
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Tables support at most 100 rows per card")
        checked = []
        for row in rows:
            if not isinstance(row, list) or len(row) != len(columns):
                raise ValueError("Every row must match the columns")
            checked.append([string(str(item), 500) if type(item) in (str, int, float, bool)
                            else (_ for _ in ()).throw(ValueError("Invalid table cell")) for item in row])
        return {"columns": columns, "rows": checked}
    if kind == "chart":
        if "points" in data:
            if "labels" in data or "values" in data:
                raise ValueError("Choose points or labels/values")
            points = objects(data["points"], 20, {"label", "value"})
            data = {**data, "labels": [p.get("label") for p in points],
                    "values": [p.get("value") for p in points]}
        mode = data.get("mode", "bar")
        if mode not in {"bar", "line"}:
            raise ValueError("Chart mode must be bar or line")
        labels, values = data.get("labels"), data.get("values")
        if not isinstance(labels, list) or not isinstance(values, list) or not 1 <= len(labels) <= 20 or len(labels) != len(values):
            raise ValueError("Charts need 1–20 matching labels and values")
        values = [finite_number(value) for value in values]
        if mode == "bar" and any(value < 0 for value in values):
            raise ValueError("Bar charts support non-negative values")
        result = {"labels": [string(label, 80) for label in labels],
                  "values": values, "unit": string(data.get("unit", ""), 40)}
        return line_chart(result) if mode == "line" else result
    result = {"text": string(data.get("text", ""), 1000)}
    if "actions" in data:
        result["actions"] = _actions(data)
    if "value" in data:
        maximum = finite_number(data.get("maximum", 100))
        value = finite_number(data["value"])
        if maximum <= 0 or not 0 <= value <= maximum:
            raise ValueError("Progress must be within a positive maximum")
        result.update(value=value, maximum=maximum)
    elif "maximum" in data:
        raise ValueError("A maximum requires measured progress")
    return result


def _check_options(kind, title, widget_id, expires_seconds, revision, reopen):
    string(title, 160)
    if type(revision) is not int or not 0 <= revision <= 2**53 - 1 or type(reopen) is not bool:
        raise ValueError("Invalid revision or reopen flag")
    if type(expires_seconds) is not int or not 0 <= expires_seconds <= 86400:
        raise ValueError("Expiry must be 0–86400 seconds; zero retains the card")
    pattern = WORKSPACE_ID if kind == "workspace" else WIDGET_ID
    if not isinstance(widget_id, str) or not pattern.fullmatch(widget_id):
        raise ValueError("Invalid widget ID")
    if widget_id == "jarvis_tasks" or widget_id.startswith("jtask_"):
        raise ValueError("Task card IDs are reserved for task events")


def make_widget(kind, title, data, *, widget_id="", expires_seconds=DEFAULT_EXPIRY,
                revision=0, reopen=False, presentation="floating"):
    """The explicit Python API also accepts trusted, local Three.js scripts."""
    if presentation not in ("canvas", "floating"):
        raise ValueError("Presentation must be canvas or floating")
    if widget_id == "":
        widget_id = "widget-" + uuid.uuid4().hex[:16]
    _check_options(kind, title, widget_id, expires_seconds, revision, reopen)
    if kind == "3d":
        if not isinstance(data, dict) or data.keys() - FIELDS[kind]:
            raise ValueError("Unexpected widget fields")
        if len(compact(data).encode()) > MAX_DATA_BYTES:
            raise ValueError("Widget data exceeds 48 KiB")
        clean = _legacy_3d(title, data)
    else:
        clean = validate(kind, data)
    compiled_kind = "view" if kind in {"metric", "list", "actions", "form", "choices"} or (
        kind == "chart" and data.get("mode") == "line") else kind
    if kind == "qr":
        compiled_kind = "image"
    if kind == "workspace":
        if revision and clean["revision"] and revision != clean["revision"]:
            raise ValueError("Conflicting workspace revisions")
        clean["revision"] = revision = revision or clean["revision"]
        clean["reopen"] = reopen = reopen or clean["reopen"]
    return {"id": widget_id, "kind": compiled_kind, "title": title,
            "data": clean, "floating": presentation == "floating",
            "expires_seconds": expires_seconds, "revision": revision, "reopen": reopen}


def make_native_widget(kind, title, data, **options):
    if kind not in NATIVE_KINDS:
        raise ValueError("Unsupported native widget kind")
    return make_widget(kind, title, data, **options)


def _digest(widget):
    return hashlib.sha256(compact([widget["kind"], widget["title"], widget["data"]]).encode()).hexdigest()


def _key(identifier):
    return "id:" + identifier


def _compatible_state(spec, previous, existing):
    """Keep local edits only for fields that still exist with the same value type."""
    state = dict((spec or {}).get("state") or {})
    defaults = existing["data"].get("state", {}) if existing else {}
    for key, value in state.items():
        if (isinstance(previous, dict) and key in previous and type(previous[key]) is type(value)
                and previous[key] != defaults.get(key)):
            candidate = {**state, key: previous[key]}
            try:
                validate_view({**spec, "state": candidate})
            except ValueError:
                continue
            state[key] = previous[key]
    return state


def _choice_node(node, index):
    if not isinstance(node, dict):
        return None
    if node.get("type") == "choice" and node.get("index") == index:
        return node
    for child in node.get("children", []) or []:
        found = _choice_node(child, index)
        if found:
            return found
    return None


def _blank_state():
    return {"version": VERSION, "widgets": [], "dismissed": {}, "versions": {},
            "workspaces": {}, "drafts": {}, "lastActive": "",
            "interacting": [], "paused": False}


def _validate_state(state):
    if not isinstance(state, dict) or set(state) - {"version", "widgets", "dismissed", "versions",
                                                    "workspaces", "drafts", "lastActive",
                                                    "interacting", "paused"}:
        raise ValueError("Invalid saved widget session")
    if state.get("version") != VERSION or not isinstance(state.get("widgets"), list) or len(state["widgets"]) > MAX_WIDGETS:
        raise ValueError("Invalid saved widget session")
    for field in ("dismissed", "versions", "workspaces", "drafts"):
        value = state.get(field)
        if not isinstance(value, dict) or isinstance(value, list):
            raise TypeError("Invalid saved widget session")
    if not isinstance(state.get("lastActive", ""), str):
        raise TypeError("Invalid saved widget session")
    if "paused" in state and type(state["paused"]) is not bool:
        raise ValueError("Invalid saved widget session")
    interacting = state.get("interacting", [])
    if not isinstance(interacting, list) or any(
            not isinstance(item, str) or not WIDGET_ID.fullmatch(item) for item in interacting):
        raise ValueError("Invalid saved widget session")
    ids = set()
    missing = set()
    for item in state["widgets"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] in ids:
            raise ValueError("Invalid saved widget")
        ids.add(item["id"])
        try:
            _check_options(item["kind"], item["title"], item["id"], 0, item["revision"], False)
            validate(item["kind"], item["data"], compiled=True)
        except FileNotFoundError:
            # Runtime images can disappear at logout. Do not lose unrelated cards.
            missing.add(item["id"])
            continue
        except (ValueError, TypeError, KeyError, OSError) as error:
            raise ValueError("Invalid saved widget content") from error
        if item.get("workspace") and (not WORKSPACE_ID.fullmatch(item["workspace"])
                                      or item["section"] not in SECTIONS
                                      or item["id"] != item["workspace"] + "__" + item["section"]):
            raise ValueError("Invalid saved workspace panel")
        if type(item.get("pinned")) is not bool or type(item.get("floating")) is not bool:
            raise ValueError("Invalid saved widget flags")
        if type(item.get("expires_at")) not in (int, float) or item["expires_at"] < 0:
            raise ValueError("Invalid saved widget expiry")
    if missing:
        state["widgets"] = [item for item in state["widgets"] if item["id"] not in missing]
    for marker in state["dismissed"].values():
        if (not isinstance(marker, dict) or type(marker.get("revision")) is not int
                or marker["revision"] < 0 or not isinstance(marker.get("workspace"), str)
                or marker["workspace"] and not WORKSPACE_ID.fullmatch(marker["workspace"])):
            raise ValueError("Invalid saved dismissal")
    for record in list(state["versions"].values()) + list(state["workspaces"].values()):
        if (not isinstance(record, dict) or type(record.get("revision")) is not int
                or record["revision"] < 0 or not isinstance(record.get("digest"), str)):
            raise ValueError("Invalid saved revision")
    for record in state["workspaces"].values():
        if type(record.get("closed")) is not bool:
            raise ValueError("Invalid saved workspace record")
    for widget_id, draft in state["drafts"].items():
        if not WIDGET_ID.fullmatch(widget_id) or not isinstance(draft, dict):
            raise ValueError("Invalid saved draft")
    return state


@contextmanager
def locked_store():
    # The shell and project publisher must read and replace the session under one lock.
    with (session_dir() / "widgets.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield WidgetStore()


class WidgetStore:
    """Authoritative, private, file-backed widget lifecycle."""

    def __init__(self, path: Path | None = None, snapshot: Path | None = None,
                 request: Path | None = None):
        self.path = Path(path) if path else state_path()
        self.snapshot = Path(snapshot) if snapshot else snapshot_path()
        self.request = Path(request) if request else request_path()
        self.interacting: set[str] = set()
        self.expiry_paused = False
        self.session_loaded = False
        self.session_error = ""
        self.session_saved = False
        self.state = _blank_state()
        self.load()

    def load(self):
        try:
            if self.path.is_symlink():
                raise ValueError("Widget session path is a symlink")
            raw = self.path.read_bytes()
            if len(raw) > MAX_SESSION_BYTES:
                raise ValueError("Saved widget session exceeds limit")
            saved = json.loads(raw.decode("utf-8"))
            # The old desktop owns a different v1 format. Never overwrite its tasks.
            if (isinstance(saved, dict) and saved.keys() == {"version", "widgets", "tasks", "workspaces", "drafts"}
                    and saved["version"] == 1 and isinstance(saved["tasks"], dict)
                    and self.path.name == "session.json"):
                self.path = self.path.with_name("native.json")
                return self.load()
            self.state = _validate_state(saved)
            self.interacting = set(self.state.get("interacting", []))
            self.expiry_paused = bool(self.state.get("paused", False))
            self.session_error = ""
            self.session_saved = True
        except FileNotFoundError:
            self.state = _blank_state()
            self.interacting = set()
            self.expiry_paused = False
            self.session_error = ""
            self.session_saved = True
        except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as error:
            # Never overwrite a corrupt or unsupported saved session.
            self.state = _blank_state()
            self.interacting = set()
            self.expiry_paused = False
            self.session_error = "Saved widget session could not be restored: " + str(error)
            self.session_saved = False
        self.session_loaded = True
        self._publish()

    def save(self):
        if self.session_error:
            return
        try:
            _atomic_write(self.path, compact(self.state))
            self.session_saved = True
            self.session_error = ""
        except (OSError, ValueError) as error:
            self.session_saved = False
            self.session_error = "Cannot save widget session: " + str(error)
            raise ValueError(self.session_error) from error
        self._publish()

    def _prune_expired(self, now_ms: int | None = None):
        now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
        keep = []
        changed = False
        for item in self.state["widgets"]:
            live = (item["pinned"] or not item["expires_at"] or item["expires_at"] > now_ms
                    or item["id"] in self.interacting or self.expiry_paused)
            if live:
                keep.append(item)
            else:
                changed = True
                self.state["drafts"].pop(item["id"], None)
        if changed:
            self.state["widgets"] = keep
            self.save()

    def visible_widgets(self):
        items = self.state["widgets"]
        pinned = [item for item in items if item["pinned"]]
        rest = [item for item in items if not item["pinned"]]
        rest.sort(key=lambda item: (item["id"] == self.state.get("lastActive", ""),
                                    item.get("updated_at", "")), reverse=True)
        # A pinned project card must not promote its entire group over a new voice card.
        return (pinned + rest)[:VISIBLE_SLOTS]

    def _publish(self):
        visible = self.visible_widgets()
        visible_ids = {item["id"] for item in visible}
        snapshot = {
            "version": VERSION,
            "engine": ENGINE,
            "at": now(),
            "paused": self.expiry_paused,
            "sessionSaved": self.session_saved,
            "sessionError": self.session_error,
            "visible": copy.deepcopy(visible),
            "mounted": [{"id": item["id"], "title": item["title"], "kind": item["kind"],
                         "pinned": item["pinned"], "floating": item["floating"],
                         "workspace": item.get("workspace", ""),
                         "section": item.get("section", ""),
                         "visible": item["id"] in visible_ids,
                         "state": copy.deepcopy(self.state["drafts"].get(item["id"], {}))}
                        for item in self.state["widgets"]],
        }
        try:
            _atomic_write(self.snapshot, compact(snapshot))
        except (OSError, ValueError) as error:
            self.session_error = "Cannot publish widget snapshot: " + str(error)
            raise ValueError(self.session_error) from error
        return snapshot

    def show(self, kind, title, data, *, widget_id="", revision=0, reopen=False,
             expires_seconds=DEFAULT_EXPIRY, presentation="floating", now_ms=None):
        candidate = make_native_widget(kind, title, data, widget_id=widget_id,
                                       expires_seconds=expires_seconds, revision=revision,
                                       reopen=reopen, presentation=presentation)
        return self._present(candidate, now_ms)

    def present(self, candidate):
        """Accept an already compiled Python card, never a script or raw widget input."""
        kind = candidate["kind"]
        _check_options(kind, candidate["title"], candidate["id"], candidate["expires_seconds"],
                       candidate["revision"], candidate["reopen"])
        if type(candidate["floating"]) is not bool:
            raise ValueError("Invalid presentation")
        data = candidate["data"]
        if kind == "workspace":
            panels = data["panels"]
            if (data["revision"] != candidate["revision"] or data["reopen"] != candidate["reopen"]
                    or not isinstance(panels, list) or not 1 <= len(panels) <= len(SECTIONS)):
                raise ValueError("Invalid workspace")
            sections = set()
            for panel in panels:
                if (not isinstance(panel, dict) or panel.keys() != {"section", "view"}
                        or panel["section"] not in SECTIONS or panel["section"] in sections):
                    raise ValueError("Invalid workspace panel")
                sections.add(panel["section"])
                validate("view", panel["view"], compiled=True)
        else:
            validate(kind, data, compiled=True)
        return self._present(candidate)

    def _present(self, candidate, now_ms=None):
        if self.session_error:
            return {"ok": False, "error": self.session_error}
        now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
        self._prune_expired(now_ms)
        if self.session_error:
            return {"ok": False, "error": self.session_error}
        if candidate["kind"] == "workspace":
            return self._show_workspace(candidate, now_ms)
        return self._show_one(candidate, now_ms)

    def _show_one(self, widget, now_ms, *, workspace="", section=""):
        key = _key(widget["id"])
        digest = _digest(widget)
        previous = self.state["versions"].get(key)
        marker = self.state["dismissed"].get(key)
        revision = widget["revision"]
        if previous and revision < previous["revision"]:
            return {"ok": True, "status": "stale", "id": widget["id"], "mounted": 0, "visible": 0}
        if marker and (not widget["reopen"] or revision <= marker["revision"]):
            return {"ok": True, "status": "dismissed", "id": widget["id"], "mounted": 0, "visible": 0}
        if revision and previous and revision == previous["revision"] and previous["digest"] != digest:
            raise ValueError("Widget revision conflict; increment revision for changed content")
        existing = next((item for item in self.state["widgets"] if item["id"] == widget["id"]), None)
        if self.state["workspaces"].get(key) or (existing and existing.get("workspace")) or (marker and marker["workspace"]):
            raise ValueError("This ID belongs to a workspace")
        if not existing and len(self.state["widgets"]) >= MAX_WIDGETS:
            raise ValueError("Close a widget before adding more")
        state = _compatible_state(widget["data"], self.state["drafts"].get(widget["id"]), existing)
        record = {
            "id": widget["id"], "kind": widget["kind"], "title": widget["title"],
            "data": widget["data"], "pinned": existing["pinned"] if existing else False,
            "floating": widget["floating"], "expires_at": widget["expires_seconds"] and now_ms + widget["expires_seconds"] * 1000,
            "revision": revision, "workspace": workspace, "section": section,
            "created_at": existing["created_at"] if existing else now(),
            "updated_at": now(),
        }
        if existing:
            self.state["widgets"][self.state["widgets"].index(existing)] = record
        else:
            self.state["widgets"].append(record)
        if widget["kind"] == "view":
            self.state["drafts"][widget["id"]] = state
        else:
            self.state["drafts"].pop(widget["id"], None)
        if revision:
            self.state["versions"][key] = {"revision": revision, "digest": digest}
        self.state["dismissed"].pop(key, None)
        self.state["lastActive"] = widget["id"]
        self.save()
        visible = self.visible_widgets()
        return {"ok": True, "status": "presented", "id": widget["id"], "title": widget["title"],
                "kind": widget["kind"], "mounted": len(self.state["widgets"]),
                "visible": 1 if any(item["id"] == widget["id"] for item in visible) else 0}

    def _show_workspace(self, widget, now_ms):
        data = widget["data"]
        group_key = _key(widget["id"])
        old = self.state["workspaces"].get(group_key)
        revision = data["revision"]
        digest = compact([widget["title"], data["panels"]])
        if (self.state["versions"].get(group_key) or self.state["dismissed"].get(group_key)
                or any(item["id"] == widget["id"] for item in self.state["widgets"])):
            raise ValueError("This ID belongs to an ordinary widget")
        for panel in data["panels"]:
            panel_id = panel.get("id") or widget["id"] + "__" + panel["section"]
            panel_key = _key(panel_id)
            marker = self.state["dismissed"].get(panel_key)
            if (self.state["workspaces"].get(panel_key) or self.state["versions"].get(panel_key)
                    or (marker and not marker["workspace"])
                    or any(item["id"] == panel_id and item.get("workspace") != widget["id"]
                           for item in self.state["widgets"])):
                raise ValueError("Workspace panel ID belongs to an ordinary widget")
        if old and old["revision"] and revision < old["revision"]:
            return {"ok": True, "status": "stale", "id": widget["id"], "mounted": 0, "visible": 0}
        if old and old["closed"] and (not data["reopen"] or revision <= old["revision"]):
            return {"ok": True, "status": "dismissed", "id": widget["id"], "mounted": 0, "visible": 0}
        if old and revision and revision == old["revision"] and old["digest"] != digest:
            raise ValueError("Workspace revision conflict; increment revision for changed content")
        reopening = []
        incoming = []
        pinned = {item["id"] for item in self.state["widgets"] if item["pinned"]}
        for panel in data["panels"]:
            panel_id = panel.get("id") or widget["id"] + "__" + panel["section"]
            panel_key = _key(panel_id)
            marker = self.state["dismissed"].get(panel_key)
            if marker and data["reopen"] and revision > marker["revision"]:
                reopening.append(panel_key)
            elif marker:
                continue
            incoming.append({
                "id": panel_id, "kind": "view", "title": widget["title"],
                "data": panel["view"], "pinned": panel_id in pinned, "floating": widget["floating"],
                "expires_at": widget["expires_seconds"] and now_ms + widget["expires_seconds"] * 1000,
                "revision": revision, "workspace": widget["id"], "section": panel["section"],
                "created_at": now(), "updated_at": now(),
            })
        others = [item for item in self.state["widgets"] if item.get("workspace") != widget["id"]]
        if len(others) + len(incoming) > MAX_WIDGETS:
            raise ValueError("Close a workspace before adding more")
        self.state["workspaces"][group_key] = {
            "revision": revision or (old["revision"] if old else 0),
            "digest": digest, "closed": False,
        }
        for key in reopening:
            del self.state["dismissed"][key]
        existing = {w["id"]: w for w in self.state["widgets"] if w.get("workspace") == widget["id"]}
        for item in incoming:
            previous = existing.pop(item["id"], None)
            self.state["drafts"][item["id"]] = _compatible_state(
                item["data"], self.state["drafts"].get(item["id"]), previous)
            self.state["versions"].pop(_key(item["id"]), None)
        for removed in existing:
            self.state["drafts"].pop(removed, None)
        self.state["widgets"] = others + incoming
        self.state["lastActive"] = incoming[0]["id"] if incoming else ""
        self.save()
        visible = self.visible_widgets()
        return {"ok": True, "status": "presented", "id": widget["id"],
                "mounted": len(incoming),
                "visible": sum(1 for item in visible if item.get("workspace") == widget["id"])}

    def _dismiss(self, item):
        identifier = item["id"]
        workspace = item.get("workspace", "")
        self.state["dismissed"][_key(identifier)] = {"revision": item["revision"], "workspace": workspace}
        self.state["widgets"].remove(item)
        self.state["drafts"].pop(identifier, None)
        self.interacting.discard(identifier)
        self.state["interacting"] = sorted(self.interacting)
        if self.state.get("lastActive") == identifier:
            self.state["lastActive"] = self.latest_id()
        if workspace and not any(w.get("workspace") == workspace for w in self.state["widgets"]):
            group = self.state["workspaces"].get(_key(workspace))
            if group:
                group["closed"] = True

    def manage(self, identifier, action, *, index=None, dismiss_after=False, values=None):
        if not self.session_loaded:
            self.load()
        if self.session_error:
            return {"ok": False, "error": self.session_error}
        self._prune_expired()
        if identifier == "":
            identifier = self.latest_id()
        item = next((w for w in self.state["widgets"] if w["id"] == identifier), None)
        if item is None:
            raise ValueError("Widget not found")
        revision = item.get("revision", 0)
        if action == "dismiss":
            self._dismiss(item)
        elif action == "pin":
            item["pinned"] = True
        elif action == "unpin":
            item["pinned"] = False
            if item["expires_at"]:
                item["expires_at"] = int(time.time() * 1000) + DEFAULT_EXPIRY * 1000
        elif action == "float":
            item["floating"] = True
        elif action == "canvas":
            item["floating"] = False
        elif action == "focus":
            self.state["lastActive"] = identifier
        elif action == "state" and values is None:
            return {"ok": True, "id": identifier, "action": action, "revision": revision,
                    "state": copy.deepcopy(self.state["drafts"].get(identifier, {}))}
        elif action == "state":
            if item["kind"] != "view":
                raise ValueError("Only view widgets have local state")
            base = (item["data"].get("state") or {})
            incoming = values
            if (not isinstance(incoming, dict) or set(incoming) - set(base)
                    or any(type(incoming[k]) is not type(base[k]) for k in incoming)):
                raise ValueError("Invalid widget state")
            candidate = {**base, **incoming}
            validate_view({**item["data"], "state": candidate})
            self.state["drafts"][identifier] = candidate
        elif action == "select":
            if item["kind"] != "view" or type(index) is not int or not 1 <= index <= 9:
                raise ValueError("Selecting a choice requires an integer index 1–9")
            if type(dismiss_after) is not bool:
                raise ValueError("Dismiss must be boolean")
            choice = _choice_node(item["data"].get("layout"), index)
            if not choice:
                raise ValueError("Choice not found")
            current = self.state["drafts"].get(identifier) or (item["data"].get("state") or {})
            next_state = {**current, "selected_index": choice["index"],
                          "selected_id": choice.get("id", "choice_" + str(index)),
                          "selected_value": choice.get("value", choice["label"]),
                          "selected_label": choice["label"]}
            self.state["drafts"][identifier] = next_state
            if dismiss_after:
                result = self.manage(identifier, "dismiss")
                return {**result, "action": action, "state": next_state, "dismissed": True}
        else:
            raise ValueError("Unknown widget action")
        self.save()
        visible = self.visible_widgets()
        return {"ok": True, "id": identifier, "action": action,
                "state": copy.deepcopy(self.state["drafts"].get(identifier, {})),
                "visible": 1 if any(w["id"] == identifier for w in visible) else 0}

    def interact(self, identifier, active=True):
        if not WIDGET_ID.fullmatch(identifier):
            raise ValueError("Invalid widget ID")
        if active:
            self.interacting.add(identifier)
        else:
            self.interacting.discard(identifier)
        self.state["interacting"] = sorted(self.interacting)
        self.save()

    def pause(self, paused=True):
        self.expiry_paused = bool(paused)
        self.state["paused"] = self.expiry_paused
        self.save()

    def prune(self, now_ms=None):
        before = len(self.state["widgets"])
        self._prune_expired(now_ms)
        return {"ok": True, "removed": before - len(self.state["widgets"]),
                "mounted": len(self.state["widgets"])}

    def clear(self, keep_pinned=True):
        if self.session_error:
            return {"ok": False, "error": self.session_error}
        before = len(self.state["widgets"])
        for item in reversed(self.state["widgets"]):
            if not keep_pinned or not item["pinned"]:
                self._dismiss(item)
        if before != len(self.state["widgets"]):
            self.save()
        return {"ok": True, "retained": len(self.state["widgets"])}

    def clear_all(self):
        return self.clear(keep_pinned=False)

    def submit(self, prompt, *, widget_id="", values=None):
        clean_prompt = string(prompt, 16000).strip()
        if not clean_prompt:
            raise ValueError("Enter a request first")
        payload = {"at": now(), "prompt": clean_prompt, "widget_id": widget_id,
                   "state": values if isinstance(values, dict) else {}}
        _atomic_write(self.request, compact(payload))
        return {"ok": True, "status": "saved", "handled": False, "widget_id": widget_id}

    def latest_id(self):
        active = self.state.get("lastActive", "")
        item = max(self.state["widgets"], key=lambda w: (w["id"] == active, w["updated_at"]), default=None)
        return item["id"] if item else ""

    def status(self):
        visible = self.visible_widgets()
        visible_ids = {item["id"] for item in visible}
        return {"ok": True, "engine": ENGINE, "mode": "native",
                "mounted": len(self.state["widgets"]), "visible": len(visible),
                "paused": self.expiry_paused,
                "sessionSaved": self.session_saved, "sessionError": self.session_error,
                "active_widget_id": self.latest_id(),
                "widgets": [{"id": item["id"], "title": item["title"], "kind": item["kind"],
                             "revision": item.get("revision", 0),
                             "pinned": item["pinned"], "visible": item["id"] in visible_ids,
                             "state": copy.deepcopy(self.state["drafts"].get(item["id"], {}))}
                            for item in self.state["widgets"]]}
