#!/usr/bin/env python3
"""Publish the JARVIS panel and Dynamic Island into an existing Omarchy shell."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PLUGIN_ID = "jarvis.widgets"
ISLAND_ID = "omarchy-dynamic-island"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.installation import panel_fingerprints


def source_root():
    current = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "jarvis-runtime/current"
    return current if current.resolve() == ROOT else ROOT


def _publish_plugin(base, plugin_id, *, refresh):
    island = plugin_id == ISLAND_ID
    source = ROOT / ("shell/island" if island else "widgets")
    destination = base / "plugins" / plugin_id
    record = base / "backups" / ("jarvis-island.json" if island else "jarvis-panel.json")
    ownership = json.loads(record.read_text()) if record.is_file() else {}
    if destination.is_symlink() or (destination.exists() and (
            not ownership or panel_fingerprints(destination) != ownership["files"])):
        if island:
            print(f"Keeping independently managed island: {destination}", file=sys.stderr)
            return False
        raise ValueError("Existing plugin is not managed by this release; nothing changed")
    if refresh and destination.is_dir() and ownership.get("release") == str(source):
        return True
    destination.parent.mkdir(parents=True, exist_ok=True)
    record.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as staging:
        staged = Path(staging) / "plugin"
        if island:
            shutil.copytree(source, staged, ignore=shutil.ignore_patterns(".*", "__pycache__", "*.pyc"))
        else:
            for directory in ("shell", "widgets"):
                target = staged / directory
                target.mkdir(parents=True)
                for path in (ROOT / directory).iterdir():
                    if path.suffix in (".js", ".qml") and path.is_file():
                        shutil.copyfile(path, target / path.name)
            shutil.copytree(ROOT / "shell/style", staged / "shell/style")
            shutil.copytree(ROOT / "widgets/inspector", staged / "inspector")
            manifest = json.loads((source / "manifest.json").read_text())
            manifest["entryPoints"] = {key: f"widgets/{path}" for key, path in manifest["entryPoints"].items()}
            (staged / "manifest.json").write_text(json.dumps(manifest))
        (staged / "release").write_text(str(source))
        ownership.update(release=str(source), files=panel_fingerprints(staged))
        new_record = Path(staging) / "receipt"
        new_record.write_text(json.dumps(ownership))
        previous = Path(staging) / "previous"
        if destination.exists():
            destination.rename(previous)
        try:
            staged.rename(destination)
            new_record.replace(record)
        except OSError:
            if destination.exists():
                destination.rename(staged)
            if previous.exists():
                previous.rename(destination)
            raise
    return True


def install(config_home=None, *, refresh=False):
    config_home = Path(config_home or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    shell_config = config_home / "omarchy/shell.json"
    source = source_root() / "widgets"
    for asset in ("widgets/Widgets.qml", "widgets/BarWidget.qml", "widgets/manifest.json",
                  "shell/style/ThemeFile.qml", "shell/island/manifest.json", "shell/island/Island.qml"):
        if not (ROOT / asset).is_file():
            raise ValueError(f"Incomplete JARVIS desktop: missing {asset}")
    destination = config_home / "omarchy/plugins" / PLUGIN_ID
    if shell_config.is_symlink():
        raise ValueError("Refusing to replace linked Omarchy settings")
    original = shell_config.read_bytes() if shell_config.exists() else None
    base = shell_config.parent
    from widgets.environment import omarchy_environment
    defaults = Path(omarchy_environment().get("OMARCHY_PATH") or "/usr/share/omarchy") / "config/omarchy/shell.json"
    stock = json.loads(defaults.read_bytes()) if defaults.is_file() else {"version": 1, "plugins": []}
    config = json.loads(original) if original is not None else stock
    if not isinstance(config, dict) or config.get("version") != 1 or not isinstance(config.get("plugins", []), list):
        raise ValueError("Unsupported shell configuration; nothing changed")
    had_island = (base / "backups/jarvis-island.json").is_file()
    _publish_plugin(base, PLUGIN_ID, refresh=refresh)
    managed_island = _publish_plugin(base, ISLAND_ID, refresh=refresh)
    if refresh and original is not None and (had_island or not managed_island):
        return
    backup_base = config_home / "omarchy/backups"
    backup_base.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="jarvis-widgets-" + time.strftime("%Y%m%d-%H%M%S") + "-", dir=backup_base))
    if original is not None:
        shutil.copy2(shell_config, backup / "shell.json")
    plugins = config.setdefault("plugins", [])
    ids = {item["id"] for item in plugins if isinstance(item, dict) and isinstance(item.get("id"), str)}
    new_entry = PLUGIN_ID not in ids and (not refresh or original is None)
    new_island = managed_island and ISLAND_ID not in ids
    old_layout = None
    if new_island:
        plugins.append({"id": ISLAND_ID})
        # Only move the stock clock cluster. Never rearrange a customized bar.
        bar = config.get("bar", {})
        layout = bar.get("layout") if isinstance(bar, dict) else None
        if (layout and bar.get("position") == "top" and layout == stock.get("bar", {}).get("layout")
                and layout.get("center")):
            old_layout = dict(layout)
            layout["left"] = [*layout.get("left", []), *layout.get("centerBegin", []),
                              *layout["center"], *layout.get("centerEnd", [])]
            for section in ("centerBegin", "center", "centerEnd"):
                layout[section] = []
    if new_entry:
        plugins.append({"id": PLUGIN_ID})
    updated = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
    # A concurrent settings edit must not be overwritten by this installation.
    if shell_config.is_symlink() or (shell_config.read_bytes() if shell_config.exists() else None) != original:
        raise RuntimeError("Shell settings changed during preparation; configuration not overwritten")
    descriptor, temporary = tempfile.mkstemp(prefix=".jarvis-widgets-", dir=shell_config.parent)
    try:
        if original is not None:
            os.fchmod(descriptor, shell_config.stat().st_mode & 0o777)
        with os.fdopen(descriptor, "wb") as output:
            output.write(updated)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, shell_config)
    finally:
        Path(temporary).unlink(missing_ok=True)
    if source.parent.name == "current" and source.parent.parent.name == "jarvis-runtime":
        record = source.parent.parent / "panel.json"
        ownership = json.loads(record.read_text()) if record.exists() else {}
        ownership["entry"] = ownership.get("entry", False) or new_entry
        ownership["island_entry"] = ownership.get("island_entry", False) or new_island
        if old_layout:
            ownership.update(previous_layout=old_layout, installed_layout=layout)
        theme = config_home / "omarchy/themes/jarvis"
        if not theme.exists() and not theme.is_symlink():
            theme.parent.mkdir(parents=True, exist_ok=True)
            theme.symlink_to(source.parent / "config/omarchy/themes/jarvis")
            ownership["theme"] = True
        record.write_text(json.dumps(ownership))
    return {"plugin": str(destination), "backup": str(backup), "shell_config": str(shell_config)}


def reload_panel(*, check_island=False):
    from widgets.environment import omarchy_environment
    env = omarchy_environment()
    deadline = time.monotonic() + 12
    last_error = "reloadPlugins did not succeed"
    while time.monotonic() < deadline:
        try:
            result = subprocess.run(
                ["omarchy-shell", "shell", "reloadPlugins"], env=env, check=False,
                timeout=min(2, deadline - time.monotonic()))
            if result.returncode == 0:
                break
            last_error = f"reloadPlugins exited with status {result.returncode}"
        except (OSError, subprocess.TimeoutExpired) as error:
            last_error = f"reloadPlugins failed: {error}"
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))
    else:
        raise RuntimeError(f"Omarchy shell did not reload JARVIS panel within 12s: {last_error}")

    last_error = "status did not acknowledge the current JARVIS panel"
    while time.monotonic() < deadline:
        try:
            probe = subprocess.run(
                ["omarchy-shell", "jarvis-canvas", "status"], capture_output=True, text=True,
                env=env, check=False, timeout=min(2, deadline - time.monotonic()))
        except (OSError, subprocess.TimeoutExpired) as error:
            last_error = f"status failed: {error}"
        else:
            if probe.returncode == 0:
                try:
                    receipt = json.loads(probe.stdout)
                except ValueError:
                    receipt = None
                if (isinstance(receipt, dict) and receipt.get("ok") is True
                        and receipt.get("engine") == "jarvis-native-v1"
                        and receipt.get("release") == str(ROOT / "widgets")):
                    if not check_island:
                        return receipt
                    try:
                        island = subprocess.run(
                            ["omarchy-shell", "dynamic-island", "state"], capture_output=True, text=True,
                            env=env, check=True, timeout=max(0, min(2, deadline - time.monotonic())))
                        state = json.loads(island.stdout)
                        if isinstance(state, dict) and state.get("view"):
                            return {**receipt, "island": True}
                    except (OSError, ValueError, subprocess.SubprocessError):
                        pass
                    last_error = "Dynamic Island did not answer"
                    time.sleep(min(0.25, max(0, deadline - time.monotonic())))
                    continue
            last_error = f"status exited with status {probe.returncode} or returned an unverified receipt"
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))
    raise RuntimeError(f"Omarchy did not acknowledge the current JARVIS panel within 12s: {last_error}")


def main():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--apply", action="store_true")
    action.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    base = config_home / "omarchy"
    if args.apply:
        print(json.dumps(install(config_home)))
    elif (base / "backups/jarvis-panel.json").is_file():
        install(config_home, refresh=True)
    check_island = False
    if (base / "backups/jarvis-island.json").is_file():
        settings = json.loads((base / "shell.json").read_bytes())
        check_island = ISLAND_ID not in settings.get("disabledPlugins", []) and any(
            isinstance(item, dict) and item.get("id") == ISLAND_ID for item in settings.get("plugins", []))
    print(json.dumps(reload_panel(check_island=check_island)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
