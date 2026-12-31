"""Collision-checking Hyprland Lua shortcut preview/installer & native computer CLI."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from . import cap_access, wayland_pointer
from .execution_policy import OBSERVATION_STATE, STOP_CONTROLLER

_BIND_RE = re.compile(r'hl\.bind\(\s*"([^"]+)"')
DEFAULT_SHORTCUTS: tuple[tuple[str, str], ...] = (
    ('SUPER + Escape', 'jarvis-voice emergency-stop'),
    ('SUPER + ALT + J', 'jarvis-voice listen toggle'),
    ('SUPER + ALT + S', 'jarvis-voice standby toggle'),
)


def _norm_chord(chord: str) -> str:
    parts = [p.strip().upper() for p in re.split(r'[+,\s]+', chord.strip()) if p.strip()]
    if not parts:
        return ''
    mods = sorted(p for p in parts[:-1] if p)
    return '+'.join([*mods, parts[-1]])


def parse_lua_bindings(lua_text: str) -> set[str]:
    """Extract normalized key chords already bound in a Hyprland Lua config."""
    return {_norm_chord(m.group(1)) for m in _BIND_RE.finditer(lua_text) if _norm_chord(m.group(1))}


def _hypr_bindings() -> set[str]:
    try:
        raw = subprocess.run(
            ['hyprctl', '-j', 'binds'],
            capture_output=True, text=True, timeout=2, check=True,
        ).stdout
        data = json.loads(raw)
    except (OSError, ValueError, subprocess.SubprocessError):
        return set()
    if not isinstance(data, list):
        return set()
    found: set[str] = set()
    for row in data:
        if not isinstance(row, dict):
            continue
        key = str(row.get('key', '')).strip()
        mod = str(row.get('mod', '')).strip()
        if not key:
            continue
        chord = f'{mod}+{key}' if mod else key
        norm = _norm_chord(chord)
        if norm:
            found.add(norm)
    return found


def check_config_errors() -> str:
    try:
        raw = subprocess.run(
            ['hyprctl', 'configerrors'],
            capture_output=True, text=True, timeout=2, check=False,
        )
        return (raw.stdout or '').strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def preview_shortcuts(
    lua_path: Path,
    candidates: Iterable[tuple[str, str]] = DEFAULT_SHORTCUTS,
    *,
    existing_live: set[str] | None = None,
) -> dict[str, object]:
    """Return free vs conflicting shortcuts without modifying lua_path."""
    text = lua_path.read_text(encoding='utf-8') if lua_path.exists() else ''
    used = parse_lua_bindings(text) | (set(_hypr_bindings()) if existing_live is None else set(existing_live))
    free: list[dict[str, str]] = []
    conflicts: list[dict[str, str]] = []
    for chord, cmd in candidates:
        entry = {'chord': chord, 'normalized': _norm_chord(chord), 'command': cmd}
        if entry['normalized'] in used:
            conflicts.append(entry)
        else:
            free.append(entry)
    return {'file': str(lua_path), 'free': free, 'conflicts': conflicts}


def apply_shortcuts(
    lua_path: Path,
    candidates: Iterable[tuple[str, str]] = DEFAULT_SHORTCUTS,
    *,
    existing_live: set[str] | None = None,
    error_checker=check_config_errors,
) -> dict[str, object]:
    """Append only non-conflicting hl.bind() lines and verify hyprctl configerrors."""
    plan = preview_shortcuts(lua_path, candidates, existing_live=existing_live)
    free: list[dict[str, str]] = plan['free']  # type: ignore[assignment]
    if not free:
        return {**plan, 'applied': 0, 'config_errors': error_checker()}
    lines = [f'hl.bind("{item["chord"]}", hl.dsp.exec_cmd("{item["command"]}"))' for item in free]
    existing = lua_path.read_text(encoding='utf-8') if lua_path.exists() else ''
    sep = '' if (not existing or existing.endswith('\n')) else '\n'
    lua_path.write_text(existing + sep + '\n'.join(lines) + '\n', encoding='utf-8')
    errors = error_checker()
    return {**plan, 'applied': len(free), 'config_errors': errors}


def native_observe() -> dict[str, object]:
    """Observe the active Hyprland window and mint a single-use state ID (no X11/NOCA)."""
    if STOP_CONTROLLER.stopped:
        raise RuntimeError(f'emergency_stop: observe aborted ({STOP_CONTROLLER.reason or "stopped"})')
    win = wayland_pointer.query('activewindow')
    if not isinstance(win, dict) or not win.get('address'):
        raise RuntimeError('No active Hyprland window found')
    state_id = OBSERVATION_STATE.next_state_id()
    return {
        'backend': 'hyprland-native',
        'state_id': state_id,
        'address': win.get('address'),
        'pid': win.get('pid'),
        'class': win.get('class'),
        'at': win.get('at'),
        'size': win.get('size'),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='jarvis computer', description='Native Hyprland/AT-SPI control')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('observe', help='Observe active Hyprland window and mint a single-use state ID')
    p_ui = sub.add_parser('ui', help='List AT-SPI controls for an exact window address')
    p_ui.add_argument('address', help='Compositor window address (0x...)')
    p_sc = sub.add_parser('shortcuts', help='Preview or install collision-free Hyprland Lua shortcuts')
    p_sc.add_argument('--file', type=Path, default=Path('display_server/hypr/minimal.lua'))
    p_sc.add_argument('--apply', action='store_true', help='Write non-conflicting bindings and check configerrors')
    args = parser.parse_args(argv)
    try:
        if args.command == 'observe':
            print(json.dumps(native_observe()))
            return 0
        if args.command == 'ui':
            res = cap_access.execute(None, 'window.ui', args.address, {})
            print(res.output if res.ok else json.dumps({'error': res.output}))
            return 0 if res.ok else 1
        if args.command == 'shortcuts':
            out = apply_shortcuts(args.file) if args.apply else preview_shortcuts(args.file)
            print(json.dumps(out))
            return 0
        return 1
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
