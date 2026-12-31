"""Application discovery and bounded desktop-entry actions."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from . import cap_native
from .tools import Result

CAPABILITIES = frozenset({
    "app.association", "app.autostart_add", "app.autostart_remove", "app.crashes",
    "app.default", "app.inspect", "app.launch", "app.launch_on_workspace", "app.list",
    "app.open_document", "app.permission", "app.permissions", "app.running",
})
READ_ONLY = frozenset({"app.association", "app.crashes", "app.inspect", "app.list", "app.permissions", "app.running"})
_APP_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]*\.desktop$")
_FLATPAK_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z][A-Za-z0-9_-]*){2,}$")
_MIME = re.compile(r"^[a-z][a-z0-9.+-]*/[A-Za-z0-9_.+-]+$")


def _result(value):
    return Result(True, json.dumps(value, ensure_ascii=False))


def _desktop(app_id):
    if not isinstance(app_id, str) or not _APP_ID.fullmatch(app_id):
        return None
    from .discovery import desktop_paths, read_desktop
    path = desktop_paths().get(app_id.removesuffix('.desktop'))
    # Do not autostart or execute entries supplied from a user-writable tree.
    if path is None or path.is_symlink() or not str(path).startswith(("/usr/share/applications/", "/usr/local/share/applications/")):
        return None
    parser = read_desktop(path)
    if not parser.has_section("Desktop Entry") or parser.get("Desktop Entry", "Type", fallback="") != "Application":
        return None
    return path, parser


def _run(argv):
    return cap_native.run(argv)


def execute(executor, capability: str, target: str, params: dict) -> Result:
    if capability not in CAPABILITIES:
        return Result(False, f"Unsupported capability: {capability}")
    try:
        if capability == "app.list":
            from .discovery import applications
            return _result({"applications": [{"id": app_id + '.desktop', "name": name.split(';')[0]} for app_id, name in applications()], "verified": True})
        if capability == "app.inspect":
            found = _desktop(target)
            if not found:
                return Result(False, "Only installed system desktop entries can be inspected")
            path, parser = found
            section = parser["Desktop Entry"]
            return _result({"id": target, "name": section.get("Name", ""), "comment": section.get("Comment", ""), "categories": section.get("Categories", ""), "path": str(path), "verified": True})
        if capability == "app.association":
            if not _MIME.fullmatch(target):
                return Result(False, "Invalid MIME type")
            return _result({"mime": target, "default": _run(["xdg-mime", "query", "default", target]), "verified": True})
        if capability == "app.default":
            app_id = params.get("application", "")
            if not _MIME.fullmatch(target) or not _desktop(app_id):
                return Result(False, "Default requires a valid MIME type and installed system application")
            _run(["xdg-mime", "default", app_id, target])
            actual = _run(["xdg-mime", "query", "default", target])
            return _result({"mime": target, "application": actual, "verified": actual == app_id}) if actual == app_id else Result(False, "Default application readback did not match")
        if capability == "app.crashes":
            return _result({"crashes": cap_native.run(["coredumpctl", "--no-pager", "list", "--no-legend", "-n", "20"], empty_codes=(1,)).splitlines()})
        if capability == "app.running":
            rows = json.loads(cap_native.run(['hyprctl', '-j', 'clients'], limit=1_000_000))
            return _result({'applications': sorted({row['class'] for row in rows if row.get('class')})})
        if capability == "app.permissions":
            if not _FLATPAK_ID.fullmatch(target):
                return Result(False, "Invalid Flatpak application ID")
            return _result({"application": target, "permissions": _run(["flatpak", "--user", "info", "--show-permissions", target])})
        if capability == "app.permission":
            if not _FLATPAK_ID.fullmatch(target) or params.get("permission") not in ("network", "pulseaudio") or params.get("state") not in ("on", "off"):
                return Result(False, "Invalid Flatpak permission request")
            _run(['flatpak', '--user', 'info', target])
            network = params['permission'] == 'network'
            enable = params['state'] == 'on'
            option = ('share' if enable else 'unshare') if network else ('socket' if enable else 'nosocket')
            _run(['flatpak', '--user', 'override', f'--{option}={params["permission"]}', target])
            permissions = _run(['flatpak', '--user', 'info', '--show-permissions', target])
            key = 'shared=' if network else 'sockets='
            values: list[str] = next((line[len(key):].split(';') for line in permissions.splitlines() if line.startswith(key)), [])
            return _result({'application':target, 'verified': bool(permissions) and (params['permission'] in values) == enable})
        if capability == "app.autostart_remove":
            if not _APP_ID.fullmatch(target):
                return Result(False, "Invalid desktop entry ID")
            root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart"
            path = root / target
            if root.is_symlink() or path.is_symlink() or not path.is_file():
                return Result(False, "User autostart entry not found")
            path.unlink()
            return _result({"removed": target, "verified": not path.exists()})
        if capability == "app.autostart_add":
            found = _desktop(target)
            if not found:
                return Result(False, 'Require an installed system desktop application')
            root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config') / 'autostart'
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            if root.is_symlink():
                return Result(False, 'Refusing linked autostart directory')
            with found[0].open('rb') as src, (root / target).open('xb') as dest:
                shutil.copyfileobj(src, dest)
            return _result({'application': target, 'verified': (root / target).read_bytes() == found[0].read_bytes()})
        if capability in ("app.launch", "app.launch_on_workspace"):
            found = _desktop(target)
            if not found:
                return Result(False, "Only installed system desktop applications can be launched")
            if capability == "app.launch_on_workspace":
                workspace = params.get("workspace")
                if type(workspace) is not int or not 1 <= workspace <= 99:
                    return Result(False, "Invalid workspace")
            def windows():
                return json.loads(cap_native.run(['hyprctl', '-j', 'clients'], limit=1_000_000))
            before = {row['address'] for row in windows()}
            _run(["gio", "launch", str(found[0])])
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                matches = [row for row in windows() if row['address'] not in before and row.get('class') == params['class']]
                if len(matches) == 1:
                    address = matches[0]['address']
                    if capability == 'app.launch_on_workspace':
                        from .cap_window import execute as move_window
                        return move_window(executor, 'window.move', address, {'workspace': workspace})
                    return _result({'application': target, 'address': address, 'verified': True})
                if matches:
                    break
                time.sleep(.1)
            return _result({'application': target, 'verified': False, 'status': 'dispatched'})
        if capability == "app.open_document":
            if not target.startswith("/") or "\n" in target or "\r" in target or not Path(target).is_file():
                return Result(False, "Document must be an existing regular local file")
            _run(["gio", "open", "--", target])
            return _result({"document": target, "verified": False, "status": "dispatched"})
        return Result(False, f"Unsupported capability: {capability}")
    except (ValueError, OSError, RuntimeError) as exc:
        return Result(False, str(exc))
