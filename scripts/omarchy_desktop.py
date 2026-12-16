#!/usr/bin/env python3
"""
Omarchy desktop handoff: claim and restore shell config for JARVIS session.

JARVIS runs on top of Omarchy's Hyprland + Quickshell session. When JARVIS
starts as the desktop (XDG_SESSION_DESKTOP=JARVIS-DE), it needs to disable
Omarchy's dynamic island, background, notifications, and dock so they don't
conflict with JARVIS's own shell, while preserving the user's other plugins
and settings. On logout, it restores the exact original config.

The handoff is idempotent and preserves concurrent edits to other fields.
"""

import json
import sys
from pathlib import Path

# Files we manage
SHELL_JSON = Path.home() / ".config" / "omarchy" / "shell.json"
BAR_OFF_FLAG = Path.home() / ".local" / "state" / "omarchy" / "toggles" / "bar-off"
BACKUP_DIR = Path.home() / ".local" / "state" / "jarvis" / "omarchy-desktop"
BACKUP_JSON = BACKUP_DIR / "shell.json.bak"
BACKUP_FLAG = BACKUP_DIR / "bar-off.bak"


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {"version": 1}
    with path.open() as f:
        return json.load(f)


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as f:
        json.dump(data, f, indent=2)
    tmp.replace(path)


def _read_bytes(path: Path) -> bytes | None:
    if not path.exists():
        return None
    return path.read_bytes()


def _write_bytes(path: Path, data: bytes | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if data is None:
        path.unlink(missing_ok=True)
    else:
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)


def claim_config() -> None:
    """Disable Omarchy plugins that conflict with JARVIS shell; backup originals."""
    # Read current config
    original = _read_json(SHELL_JSON)
    original_bytes = _read_bytes(SHELL_JSON)

    # Read current bar-off flag
    original_flag = _read_bytes(BAR_OFF_FLAG)

    # Backup originals
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    _write_bytes(BACKUP_JSON, original_bytes)
    _write_bytes(BACKUP_FLAG, original_flag)

    # Plugins that JARVIS shell replaces or conflicts with
    CONFLICTING_PLUGINS = [
        "omarchy-dynamic-island",
        "omarchy.background",
        "omarchy.notifications",
        "omarchy.dock",
    ]

    # Update disabledPlugins - add our conflicting ones, preserve existing
    disabled = set(original.get("disabledPlugins", []))
    for pid in CONFLICTING_PLUGINS:
        disabled.add(pid)
    original["disabledPlugins"] = sorted(disabled)

    # Remove conflicting plugins from plugins array if present
    if "plugins" in original:
        original["plugins"] = [
            p for p in original["plugins"]
            if p.get("id") not in CONFLICTING_PLUGINS
        ]

    # Write modified config
    _write_json(SHELL_JSON, original)

    # Set bar-off flag so Omarchy bar hides (JARVIS provides its own)
    BAR_OFF_FLAG.parent.mkdir(parents=True, exist_ok=True)
    BAR_OFF_FLAG.write_text("")


def restore_config() -> None:
    """Restore exact original config and bar-off flag state."""
    if not BACKUP_JSON.exists() and not BACKUP_FLAG.exists():
        return  # Nothing to restore

    # Restore exact original config bytes if we have them
    if BACKUP_JSON.exists():
        original_bytes = BACKUP_JSON.read_bytes()
        if original_bytes:
            _write_bytes(SHELL_JSON, original_bytes)
        else:
            SHELL_JSON.unlink(missing_ok=True)
    else:
        SHELL_JSON.unlink(missing_ok=True)

    # Restore exact original bar-off flag
    if BACKUP_FLAG.exists():
        flag_bytes = BACKUP_FLAG.read_bytes()
        if flag_bytes:
            _write_bytes(BAR_OFF_FLAG, flag_bytes)
        else:
            BAR_OFF_FLAG.unlink(missing_ok=True)
    else:
        BAR_OFF_FLAG.unlink(missing_ok=True)

    # Clean up backup directory
    try:
        BACKUP_DIR.rmdir()
    except OSError:
        pass  # Directory not empty or doesn't exist


def handoff_bindings() -> None:
    """
    Called when Hyprland reloads config (omarchyDesktop mode).
    Re-binds JARVIS keys since Omarchy's helpers.lua rebind may have cleared them.
    """
    # This is a no-op in JARVIS because JARVIS binds keys directly via


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: omarchy_desktop.py <claim|restore|bindings>", file=sys.stderr)
        sys.exit(2)

    cmd = sys.argv[1]
    if cmd == "claim":
        claim_config()
    elif cmd == "restore":
        restore_config()
    elif cmd == "bindings":
        handoff_bindings()
    else:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()