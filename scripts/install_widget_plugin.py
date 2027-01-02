#!/usr/bin/env python3
"""Register the theme-gated panel with Omarchy without launching a second shell."""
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
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.installation import panel_fingerprints


def source_root():
    current = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "jarvis-runtime/current"
    return current if current.resolve() == ROOT else ROOT


def publish_panel(config_home, *, refresh=False):
    base = config_home / "omarchy"
    destination = base / "plugins" / PLUGIN_ID
    record = base / "backups/jarvis-panel.json"
    ownership = json.loads(record.read_text()) if record.is_file() else {}
    if destination.is_symlink() or (destination.exists() and (
            not ownership or panel_fingerprints(destination) != ownership["files"])):
        raise ValueError("Existing plugin is not managed by this release; nothing changed")
    if refresh and (not ownership or ownership["release"] == str(ROOT / "widgets")):
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    record.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as staging:
        staged = Path(staging) / "plugin"
        for directory in ("shell", "widgets"):
            target = staged / directory
            target.mkdir(parents=True)
            for path in (ROOT / directory).iterdir():
                if path.suffix in (".js", ".qml") and path.is_file():
                    shutil.copyfile(path, target / path.name)
        shutil.copytree(ROOT / "widgets/inspector", staged / "inspector")
        manifest = json.loads((ROOT / "widgets/manifest.json").read_text())
        manifest["entryPoints"]["panel"] = "widgets/Widgets.qml"
        (staged / "manifest.json").write_text(json.dumps(manifest))
        (staged / "release").write_text(str(ROOT / "widgets"))
        ownership.update(release=str(ROOT / "widgets"), files=panel_fingerprints(staged))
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


def install(config_home=None):
    config_home = Path(config_home or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    shell_config = config_home / "omarchy/shell.json"
    source = source_root() / "widgets"
    if not (source / "Widgets.qml").is_file() or not (source / "manifest.json").is_file():
        raise ValueError("Incomplete JARVIS panel")
    destination = config_home / "omarchy/plugins" / PLUGIN_ID
    original = shell_config.read_bytes()
    config = json.loads(original)
    if config.get("version") != 1 or not isinstance(config.get("plugins", []), list):
        raise ValueError("Unsupported shell configuration; nothing changed")
    if shell_config.is_symlink():
        raise ValueError("Refusing to replace linked Omarchy settings")
    backup_base = config_home / "omarchy/backups"
    backup_base.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="jarvis-widgets-" + time.strftime("%Y%m%d-%H%M%S") + "-", dir=backup_base))
    shutil.copy2(shell_config, backup / "shell.json")
    publish_panel(config_home)
    new_entry = not any(item.get("id") == PLUGIN_ID for item in config.get("plugins", []) if isinstance(item, dict))
    if new_entry:
        config.setdefault("plugins", []).append({"id": PLUGIN_ID})
    updated = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode()
    # A concurrent settings edit must not be overwritten by this installation.
    if shell_config.read_bytes() != original:
        raise RuntimeError("Shell settings changed during preparation; configuration not overwritten")
    descriptor, temporary = tempfile.mkstemp(prefix=".jarvis-widgets-", dir=shell_config.parent)
    try:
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
        theme = config_home / "omarchy/themes/jarvis"
        if not theme.exists() and not theme.is_symlink():
            theme.parent.mkdir(parents=True, exist_ok=True)
            theme.symlink_to(source.parent / "config/omarchy/themes/jarvis")
            ownership["theme"] = True
        record.write_text(json.dumps(ownership))
    return {"plugin": str(destination), "backup": str(backup), "shell_config": str(shell_config)}


def reload_panel():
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
                    return receipt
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
    if args.apply:
        result = install()
        print(json.dumps(result))
    else:
        publish_panel(config_home, refresh=True)
    print(json.dumps(reload_panel()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
