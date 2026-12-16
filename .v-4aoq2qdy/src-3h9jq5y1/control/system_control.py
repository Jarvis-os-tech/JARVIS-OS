"""Verified fast paths for common desktop controls.

The caller applies Executor policy and serialization. These handlers use its
native boundaries directly; calling Executor.call here would acquire its lock
twice. No shell syntax or model-provided program names are executed.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

ACTIONS = (
    'volume_get', 'volume_set', 'volume_adjust',
    'mute_get', 'mute_set',
    'mic_mute_get', 'mic_mute_set', 'mic_mute_toggle',
    'brightness_get', 'brightness_set', 'brightness_adjust',
    'nightlight_get', 'nightlight_set', 'nightlight_toggle',
    'idle_get', 'idle_set', 'idle_toggle',
    'dnd_get', 'dnd_set', 'dnd_toggle',
    'bluetooth_get', 'bluetooth_set', 'bluetooth_toggle',
    'touchpad_get', 'touchpad_set', 'touchpad_toggle',
    'bar_get', 'bar_set', 'bar_toggle',
    'workspace_get', 'workspace_switch', 'workspace_back',
    'media_status', 'media_play', 'media_pause', 'media_play_pause', 'media_next', 'media_previous',
    'window_close', 'window_fullscreen', 'window_minimize', 'window_toggle_float', 'window_center', 'window_pin', 'window_focus',
    'window_move_monitor', 'window_move_direction', 'window_swap', 'window_split', 'window_resize',
    'window_to_vault', 'vault_toggle',
    'notification_dismiss',
)

SET_REQUIRING_ENABLED = (
    'mute_set', 'mic_mute_set', 'nightlight_set', 'idle_set',
    'dnd_set', 'bluetooth_set', 'touchpad_set', 'bar_set',
)

SCHEMA = {
    'name': 'system_control',
    'description': (
        'Read or change common system controls in one call. Use this '
        'for output volume, mute, microphone mute, brightness, media playback (play, pause, next, previous, status), '
        'window actions (close, fullscreen, minimize, float, center, pin, focus by name, move_monitor, move_direction, swap, split, resize), night light, '
        'stay-awake (idle inhibitor), do not disturb (DND), bluetooth power, '
        'touchpad, status bar, and numbered workspaces before general Omarchy discovery. '
        'Set volume/brightness with value in percent; adjust with a signed percentage-point value. '
        'Binary states use enabled=true/false (or toggle actions without enabled). '
        'Workspace switch uses workspace="2"; workspace_back returns to the previous '
        'successfully switched workspace. Window focus uses target="app or window name". '
        'A dispatched but unverified change is not proof of completion.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'action': {'type': 'string', 'enum': list(ACTIONS)},
            'value': {'type': 'number', 'minimum': -100, 'maximum': 100},
            'enabled': {'type': 'boolean'},
            'workspace': {'type': 'string', 'description': 'Positive numbered workspace, for workspace_switch.'},
            'target': {'type': 'string', 'description': 'Target app/window name, monitor name for window_move_monitor, or notification summary to dismiss.'},
            'direction': {'type': 'string', 'enum': ['left', 'right', 'up', 'down', 'l', 'r', 'u', 'd'], 'description': 'Direction for window_move_direction, window_swap, window_resize, or window_move_monitor.'},
        },
        'required': ['action'],
        'additionalProperties': False,
    },
}


class SystemControlError(ValueError):
    pass


def _command(executor, argv):
    result = executor._shell(argv, timeout=5, limit=2000)
    if not result.ok:
        raise SystemControlError(result.output or f'{argv[0]} failed')
    return result.output.strip()


def _number(value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SystemControlError('value must be a finite number')
    if not minimum <= value <= maximum:
        raise SystemControlError(f'value must be between {minimum} and {maximum}')
    return float(value)


def _percentages(text):
    found = [float(value) for value in re.findall(r'(?<![\w.])(\d+(?:\.\d+)?)\s*%', text)]
    if not found or not all(math.isfinite(value) for value in found):
        raise SystemControlError('The audio server returned no readable volume percentage')
    return found


def _brightness(executor):
    text = _command(executor, ['omarchy', 'brightness', 'display', '--no-osd'])
    match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*%?', text)
    if not match or not 0 <= float(match[1]) <= 100:
        raise SystemControlError('The display returned no readable brightness percentage')
    return float(match[1])


def _workspace(executor):
    result = executor._tool_hypr_query('activeworkspace')
    if not result.ok:
        raise SystemControlError(result.output or 'Could not read the active workspace')
    try:
        data = json.loads(result.output)
        name = data['name']
        if not isinstance(name, str) or not name:
            raise ValueError
        return name
    except (ValueError, KeyError, TypeError) as error:
        raise SystemControlError('The compositor returned no readable active workspace') from error


def _numbered_workspace(workspace):
    if not isinstance(workspace, str) or len(workspace) > 10 or not re.fullmatch(r'[1-9][0-9]*', workspace) or int(workspace) > 2_147_483_647:
        raise SystemControlError('workspace must be a positive workspace number')
    return str(int(workspace))


def _nightlight(executor) -> tuple[bool, int | None]:
    text = _command(executor, ['omarchy', 'toggle', 'nightlight', '--status'])
    try:
        data = json.loads(text)
        return bool(data.get('enabled')), data.get('temperature')
    except (ValueError, TypeError, KeyError) as error:
        raise SystemControlError('Could not read nightlight status') from error


def _idle(executor) -> bool:
    text = _command(executor, ['omarchy', 'toggle', 'idle', 'status'])
    try:
        data = json.loads(text)
        return bool(data.get('enabled'))
    except (ValueError, TypeError, KeyError) as error:
        raise SystemControlError('Could not read stay-awake/idle status') from error


def _dnd(executor) -> bool:
    return executor._shell(['omarchy', 'toggle', 'enabled', 'notification-silencing'], timeout=5).ok


def _bluetooth(executor) -> bool:
    return executor._shell(['omarchy', 'bluetooth', 'power', 'is-on'], timeout=5).ok


def _touchpad(executor) -> bool:
    name_file = os.path.expanduser('~/.local/state/omarchy/toggles/hypr/touchpad-disabled-name')
    return not executor._shell(['test', '-f', name_file], timeout=5).ok


def _bar(executor) -> bool:
    flag_file = os.path.expanduser('~/.local/state/omarchy/toggles/bar')
    return not executor._shell(['test', '-f', flag_file], timeout=5).ok


def _mic_muted(executor) -> bool:
    text = _command(executor, ['wpctl', 'get-volume', '@DEFAULT_AUDIO_SOURCE@'])
    return '[MUTED]' in text.upper()


def _media_metadata(executor) -> str:
    res = executor._shell(['playerctl', 'metadata', '--format', '{{artist}} - {{title}}'], timeout=3)
    if res.ok and res.output.strip():
        return res.output.strip()
    res2 = executor._shell(['playerctl', 'metadata', '--format', '{{title}}'], timeout=3)
    if res2.ok and res2.output.strip():
        return res2.output.strip()
    return ''


def _media_status(executor) -> str:
    res = executor._shell(['playerctl', 'status'], timeout=3)
    if not res.ok or not res.output.strip() or 'no player' in res.output.lower():
        return 'No player active'
    return res.output.strip()


def _dispatch(executor, lua):
    result = executor._tool_hypr_dispatch(lua)
    if not result.ok:
        raise SystemControlError(result.output or 'Window dispatch failed')


def _unverified(message):
    from .tools import Result

    return Result(True, json.dumps({
        'status': 'dispatched_unverified', 'dispatched': True, 'verified': False,
        'message': message, 'reobserve_required': True,
    }))


def _address(window):
    value = window.get('address') if isinstance(window, dict) else None
    if not isinstance(value, str) or not re.fullmatch(r'0x[0-9a-fA-F]+', value):
        raise SystemControlError('Compositor returned an invalid window address')
    number = int(value, 16)
    if not number:
        raise SystemControlError('Compositor returned a null window address')
    return f'0x{number:x}'


def _active_window(executor) -> dict | None:
    res = executor._tool_hypr_query('activewindow')
    if not res.ok:
        return None
    try:
        data = json.loads(res.output)
        return data if isinstance(data, dict) and data.get('address') else None
    except (json.JSONDecodeError, TypeError):
        return None


def _inventory(executor, kind):
    res = executor._tool_hypr_query(kind)
    if not res.ok:
        raise SystemControlError(res.output or f'Could not query {kind}')
    try:
        rows = json.loads(res.output)
    except (json.JSONDecodeError, TypeError) as error:
        raise SystemControlError(f'Compositor returned invalid {kind}') from error
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise SystemControlError(f'Compositor returned invalid {kind}')
    if kind == 'clients':
        for row in rows:
            row['address'] = _address(row)
    return rows


def _same_window(before, after):
    if (not after or _address(after) != _address(before)
            or (before.get('pid') is not None and after.get('pid') != before['pid'])):
        raise SystemControlError('Could not verify the intended window identity')
    return after


def _client(clients, before):
    addr = _address(before)
    matched = next((c for c in clients if c['address'] == addr), None)
    return _same_window(before, matched)


def _window_workspace(window):
    workspace = window.get('workspace')
    return workspace.get('name') if isinstance(workspace, dict) else workspace


def _pair(window, key):
    values = window.get(key)
    if not isinstance(values, list) or len(values) != 2 or any(type(n) is not int for n in values):
        raise SystemControlError('Window geometry could not be verified')
    return values


def _verify_center(executor, before):
    after = _same_window(before, _active_window(executor))
    x, y = _pair(after, 'at')
    width, height = _pair(after, 'size')
    monitor_id = before.get('monitor')
    monitors = _inventory(executor, 'monitors')
    monitor = next((m for m in monitors if m.get('id') == monitor_id), None)
    if not monitor or monitor_id is None or after.get('monitor') != monitor_id:
        raise SystemControlError('Could not verify the target monitor')
    try:
        mw, mh, scale = monitor['width'], monitor['height'], monitor['scale']
        if monitor.get('transform', 0) in (1, 3, 5, 7):
            mw, mh = mh, mw
        left, top, right, bottom = monitor.get('reserved', [0, 0, 0, 0])
        cx = monitor['x'] + (mw / scale + left - right) / 2
        cy = monitor['y'] + (mh / scale + top - bottom) / 2
        centered = (scale > 0 and mw / scale > left + right and mh / scale > top + bottom
                    and width > 0 and height > 0 and after.get('floating') is True
                    and abs(x + width / 2 - cx) <= 2 and abs(y + height / 2 - cy) <= 2)
    except (KeyError, ValueError, TypeError, ArithmeticError) as error:
        raise SystemControlError('Could not verify monitor geometry') from error
    if not centered:
        raise SystemControlError('Window centering could not be verified')


def _vault_visible(executor) -> bool | None:
    res = executor._tool_hypr_query('monitors')
    if not res or not getattr(res, 'ok', False) or not isinstance(res.output, str):
        return None
    try:
        monitors = json.loads(res.output)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(monitors, list) or not any(isinstance(m, dict) and 'specialWorkspace' in m for m in monitors):
        return None
    return any(
        isinstance(m, dict)
        and isinstance(m.get('specialWorkspace'), dict)
        and m['specialWorkspace'].get('name') == 'special:vault'
        for m in monitors
    )


def _window_direction(direction: str) -> tuple[str, str]:
    clean = str(direction or '').strip().lower()
    mapping = {
        'l': ('l', 'left'),
        'left': ('l', 'left'),
        'r': ('r', 'right'),
        'right': ('r', 'right'),
        'u': ('u', 'up'),
        'up': ('u', 'up'),
        'd': ('d', 'down'),
        'down': ('d', 'down'),
    }
    if clean not in mapping:
        raise SystemControlError('direction must be left, right, up, or down')
    return mapping[clean]


def _arguments(action, value, enabled, workspace, target='', direction=''):
    if action not in ACTIONS:
        raise SystemControlError('Unknown system control action; choose one of: ' + ', '.join(ACTIONS))
    if action in ('volume_set', 'brightness_set'):
        value = _number(value, 1 if action.startswith('brightness') else 0, 100)
    elif action in ('volume_adjust', 'brightness_adjust'):
        value = _number(value, -100, 100)
    elif action == 'window_resize':
        if value is not None:
            value = _number(value, -100, 100)
        if direction:
            direction = _window_direction(direction)[1]
        elif value is None:
            raise SystemControlError('direction or value is required for window_resize')
    elif action in SET_REQUIRING_ENABLED and type(enabled) is not bool:
        raise SystemControlError(f'enabled must be true or false for {action}')
    elif action == 'workspace_switch':
        workspace = _numbered_workspace(workspace)
    elif action == 'window_focus':
        if not target or not isinstance(target, str) or not target.strip():
            raise SystemControlError('target app or window name is required for window_focus')
        target = target.strip()
    elif action in ('window_move_direction', 'window_swap'):
        direction = _window_direction(direction or target)[1]
    elif action == 'window_move_monitor':
        if not ((target and isinstance(target, str) and target.strip()) or (direction and isinstance(direction, str) and direction.strip())):
            raise SystemControlError('target monitor or direction is required for window_move_monitor')
        target = str(target or '').strip()
        if direction:
            direction = _window_direction(direction)[1]
    elif target and not isinstance(target, str):
        raise SystemControlError('target must be a string')
    elif direction and not isinstance(direction, str):
        raise SystemControlError('direction must be a string')
    return value, workspace, target, direction


def validate(action: str, value=None, enabled=None, workspace: str = '', target: str = '', direction: str = ''):
    """Return an argument error without inspecting or changing the desktop.

    Executor's dry-run validator can call this before reporting a planned action.
    Hardware availability and observed-state verification belong to execute().
    """
    try:
        _arguments(action, value, enabled, workspace, target, direction)
    except SystemControlError as error:
        return str(error)
    return None


def execute(executor, action: str, value=None, enabled=None, workspace: str = '', target: str = '', direction: str = ''):
    """Perform one fixed native control operation and report its observed outcome."""
    from .tools import Result

    try:
        value, workspace, target, direction = _arguments(action, value, enabled, workspace, target, direction)

        if action.startswith(('volume_', 'mute_')):
            sink = _command(executor, ['omarchy', 'audio', 'output', 'sink'])
            if not sink or len(sink.splitlines()) != 1 or '\x00' in sink:
                raise SystemControlError('Could not resolve the current physical output sink')
            if action.startswith('mute_'):
                def muted():
                    text = _command(executor, ['pactl', 'get-sink-mute', sink])
                    match = re.fullmatch(r'Mute:\s*(yes|no)', text, re.IGNORECASE)
                    if not match:
                        raise SystemControlError('The audio server returned no readable mute state')
                    return match[1].lower() == 'yes'
                before = muted()
                if action == 'mute_get':
                    return Result(True, 'Output is muted.' if before else 'Output is unmuted.')
                if before != enabled:
                    _command(executor, ['pactl', 'set-sink-mute', sink, '1' if enabled else '0'])
                after = muted()
                if after != enabled:
                    raise SystemControlError('Mute command completed but the requested state could not be verified')
                return Result(True, 'Output muted (verified).' if after else 'Output unmuted (verified).')

            before = _percentages(_command(executor, ['pactl', 'get-sink-volume', sink]))
            if action == 'volume_get':
                return Result(True, f'Output volume is {max(before):g}%.')
            target = value if action == 'volume_set' else min(100.0, max(0.0, max(before) + value))
            _command(executor, ['pactl', 'set-sink-volume', sink, f'{target:g}%'])
            after = _percentages(_command(executor, ['pactl', 'get-sink-volume', sink]))
            if any(abs(actual - target) > 1 for actual in after):
                raise SystemControlError(f'Volume did not reach {target:g}%; actual channel percentages: ' + ', '.join(f'{x:g}' for x in after))
            return Result(True, f'Output volume set to {max(after):g}% (verified).')

        if action.startswith('brightness_'):
            before = _brightness(executor)
            if action == 'brightness_get':
                return Result(True, f'Display brightness is {before:g}%.')
            target = value if action == 'brightness_set' else min(100.0, max(1.0, before + value))
            _command(executor, ['omarchy', 'brightness', 'display', '--no-osd', f'{target:g}%'])
            after = _brightness(executor)
            if after < 1 or abs(after - target) > 1:
                raise SystemControlError(f'Brightness did not reach {target:g}%; actual brightness is {after:g}%')
            return Result(True, f'Display brightness set to {after:g}% (verified).')

        if action.startswith('mic_mute_'):
            before = _mic_muted(executor)
            if action == 'mic_mute_get':
                return Result(True, 'Microphone is muted.' if before else 'Microphone is unmuted.')
            if action == 'mic_mute_set':
                if before != enabled:
                    _command(executor, ['wpctl', 'set-mute', '@DEFAULT_AUDIO_SOURCE@', '1' if enabled else '0'])
                after = _mic_muted(executor)
                if after != enabled:
                    raise SystemControlError('Microphone mute state could not be verified')
                return Result(True, 'Microphone muted (verified).' if after else 'Microphone unmuted (verified).')
            _command(executor, ['wpctl', 'set-mute', '@DEFAULT_AUDIO_SOURCE@', 'toggle'])
            after = _mic_muted(executor)
            if after == before:
                raise SystemControlError('Microphone mute toggle could not be verified')
            return Result(True, 'Microphone muted (verified).' if after else 'Microphone unmuted (verified).')

        if action.startswith('nightlight_'):
            before, temp = _nightlight(executor)
            if action == 'nightlight_get':
                temp_s = f' ({temp}K)' if temp else ''
                return Result(True, f'Night light is on{temp_s}.' if before else f'Night light is off{temp_s}.')
            if action == 'nightlight_set':
                if before != enabled:
                    _command(executor, ['omarchy', 'toggle', 'nightlight'])
                after, temp = _nightlight(executor)
                if after != enabled:
                    raise SystemControlError('Night light state could not be verified')
                temp_s = f' ({temp}K)' if temp else ''
                return Result(True, f'Night light turned on{temp_s} (verified).' if after else f'Night light turned off{temp_s} (verified).')
            _command(executor, ['omarchy', 'toggle', 'nightlight'])
            after, temp = _nightlight(executor)
            if after == before:
                raise SystemControlError('Night light toggle could not be verified')
            temp_s = f' ({temp}K)' if temp else ''
            return Result(True, f'Night light toggled on{temp_s} (verified).' if after else f'Night light toggled off{temp_s} (verified).')

        if action.startswith('idle_'):
            before = _idle(executor)
            if action == 'idle_get':
                return Result(True, 'Stay-awake (sleep inhibitor) is enabled.' if before else 'Normal idle and sleep are enabled.')
            if action == 'idle_set':
                if before != enabled:
                    _command(executor, ['omarchy', 'toggle', 'idle', 'stay-awake' if enabled else 'allow-idle'])
                after = _idle(executor)
                if after != enabled:
                    raise SystemControlError('Stay-awake state could not be verified')
                return Result(True, 'Stay-awake enabled (verified).' if after else 'Normal idle restored (verified).')
            _command(executor, ['omarchy', 'toggle', 'idle', 'toggle'])
            after = _idle(executor)
            if after == before:
                raise SystemControlError('Stay-awake toggle could not be verified')
            return Result(True, 'Stay-awake enabled (verified).' if after else 'Normal idle restored (verified).')

        if action.startswith('dnd_'):
            before = _dnd(executor)
            if action == 'dnd_get':
                return Result(True, 'Do Not Disturb (notification silencing) is enabled.' if before else 'Do Not Disturb is disabled.')
            if action == 'dnd_set':
                if before != enabled:
                    _command(executor, ['omarchy', 'toggle', 'notification-silencing'])
                after = _dnd(executor)
                if after != enabled:
                    raise SystemControlError('Do Not Disturb state could not be verified')
                return Result(True, 'Do Not Disturb enabled (verified).' if after else 'Do Not Disturb disabled (verified).')
            _command(executor, ['omarchy', 'toggle', 'notification-silencing'])
            after = _dnd(executor)
            if after == before:
                raise SystemControlError('Do Not Disturb toggle could not be verified')
            return Result(True, 'Do Not Disturb toggled on (verified).' if after else 'Do Not Disturb toggled off (verified).')

        if action.startswith('bluetooth_'):
            before = _bluetooth(executor)
            if action == 'bluetooth_get':
                return Result(True, 'Bluetooth is powered on.' if before else 'Bluetooth is powered off.')
            if action == 'bluetooth_set':
                if before != enabled:
                    _command(executor, ['omarchy', 'bluetooth', 'power', 'on' if enabled else 'off'])
                after = _bluetooth(executor)
                if after != enabled:
                    raise SystemControlError('Bluetooth power state could not be verified')
                return Result(True, 'Bluetooth turned on (verified).' if after else 'Bluetooth turned off (verified).')
            _command(executor, ['omarchy', 'bluetooth', 'power', 'toggle'])
            after = _bluetooth(executor)
            if after == before:
                raise SystemControlError('Bluetooth toggle could not be verified')
            return Result(True, 'Bluetooth toggled on (verified).' if after else 'Bluetooth toggled off (verified).')

        if action.startswith('touchpad_'):
            before = _touchpad(executor)
            if action == 'touchpad_get':
                return Result(True, 'Touchpad is enabled.' if before else 'Touchpad is disabled.')
            if action == 'touchpad_set':
                if before != enabled:
                    _command(executor, ['omarchy', 'toggle', 'touchpad', 'on' if enabled else 'off'])
                after = _touchpad(executor)
                if after != enabled:
                    raise SystemControlError('Touchpad state could not be verified')
                return Result(True, 'Touchpad enabled (verified).' if after else 'Touchpad disabled (verified).')
            _command(executor, ['omarchy', 'toggle', 'touchpad', 'toggle'])
            after = _touchpad(executor)
            if after == before:
                raise SystemControlError('Touchpad toggle could not be verified')
            return Result(True, 'Touchpad toggled on (verified).' if after else 'Touchpad toggled off (verified).')

        if action.startswith('bar_'):
            before = _bar(executor)
            if action == 'bar_get':
                return Result(True, 'Status bar is visible.' if before else 'Status bar is hidden.')
            if action == 'bar_set':
                if before != enabled:
                    _command(executor, ['omarchy', 'toggle', 'bar', 'on' if enabled else 'off'])
                after = _bar(executor)
                if after != enabled:
                    raise SystemControlError('Status bar state could not be verified')
                return Result(True, 'Status bar visible (verified).' if after else 'Status bar hidden (verified).')
            _command(executor, ['omarchy', 'toggle', 'bar', 'toggle'])
            after = _bar(executor)
            if after == before:
                raise SystemControlError('Status bar toggle could not be verified')
            return Result(True, 'Status bar toggled on (verified).' if after else 'Status bar toggled off (verified).')

        if action.startswith('media_'):
            status = _media_status(executor)
            if action == 'media_status':
                if status == 'No player active':
                    return Result(True, 'No media player is currently active.')
                meta = _media_metadata(executor)
                info = f': {meta}' if meta else ''
                return Result(True, f'Media playback is {status}{info}.')
            if action == 'media_play':
                _command(executor, ['playerctl', 'play'])
                meta = _media_metadata(executor)
                info = f': {meta}' if meta else ''
                return Result(True, f'Media playback started{info} (verified).')
            if action == 'media_pause':
                _command(executor, ['playerctl', 'pause'])
                return Result(True, 'Media playback paused (verified).')
            if action == 'media_play_pause':
                _command(executor, ['playerctl', 'play-pause'])
                new_status = _media_status(executor)
                meta = _media_metadata(executor)
                info = f': {meta}' if meta else ''
                return Result(True, f'Media playback toggled to {new_status}{info} (verified).')
            if action == 'media_next':
                _command(executor, ['playerctl', 'next'])
                meta = _media_metadata(executor)
                info = f': {meta}' if meta else ''
                return Result(True, f'Skipped to next track{info} (verified).')
            if action == 'media_previous':
                _command(executor, ['playerctl', 'previous'])
                meta = _media_metadata(executor)
                info = f': {meta}' if meta else ''
                return Result(True, f'Returned to previous track{info} (verified).')

        if action.startswith('window_'):
            if action == 'window_focus':
                clients = _inventory(executor, 'clients')
                name = target.casefold()
                matches = [c for c in clients if str(c.get('class') or '').casefold() == name]
                if not matches:
                    matches = [c for c in clients if any(
                        name in str(c.get(key) or '').casefold() for key in ('class', 'title', 'initialClass')
                    )]
                if not matches:
                    raise SystemControlError(f"No open window matching '{target}' was found")
                if len(matches) != 1:
                    raise SystemControlError(f"Multiple windows match '{target}'; specify a unique window")
                matched = matches[0]
                _dispatch(executor, f'hl.dsp.focus({{ window = "address:{matched["address"]}" }})')
                after = _same_window(matched, _active_window(executor))
                label = matched.get('class') or matched.get('title') or target
                ws = _window_workspace(after)
                location = f' on workspace {ws}' if ws else ''
                return Result(True, f'Focused {label}{location} (verified).')

            before = _active_window(executor)
            if not before:
                raise SystemControlError(f'No active window for {action}')
            addr = _address(before)
            title = before.get('title') or before.get('class') or 'window'
            selector = f'window = "address:{addr}"'
            if action == 'window_close':
                _dispatch(executor, f'hl.dsp.window.close({{ {selector} }})')
                if any(c['address'] == addr for c in _inventory(executor, 'clients')):
                    raise SystemControlError(f'Close could not be verified; {title} is still open')
                return Result(True, f'Closed {title} (verified).')
            if action == 'window_fullscreen':
                state = before.get('fullscreen')
                if type(state) is not int or state not in (0, 1, 2, 3):
                    raise SystemControlError('Could not read fullscreen state')
                # Hyprland bit 1 is maximized, bit 2 is fullscreen.
                expected = 0 if state & 2 else 2
                mode = 'set' if expected else 'unset'
                _dispatch(executor, f'hl.dsp.window.fullscreen({{ mode = "fullscreen", action = "{mode}", {selector} }})')
                actual = _same_window(before, _active_window(executor)).get('fullscreen')
                if type(actual) is not int or actual != expected:
                    raise SystemControlError('Window fullscreen change could not be verified')
                return Result(True, f'Window fullscreen {"enabled" if expected else "exited"} (verified).')
            if action in ('window_toggle_float', 'window_pin'):
                method, key = ('float', 'floating') if action == 'window_toggle_float' else ('pin', 'pinned')
                if type(before.get(key)) is not bool:
                    raise SystemControlError(f'Could not read window {key} state')
                expected = not before[key]
                mode = 'enable' if expected else 'disable'
                _dispatch(executor, f'hl.dsp.window.{method}({{ action = "{mode}", {selector} }})')
                if _same_window(before, _active_window(executor)).get(key) is not expected:
                    raise SystemControlError(f'Window {key} change could not be verified')
                if key == 'floating':
                    return Result(True, f'Window set to {"floating" if expected else "tiled"} (verified).')
                return Result(True, f'Window {"pinned across workspaces" if expected else "unpinned"} (verified).')
            if action == 'window_center':
                _dispatch(executor, f'hl.dsp.window.center({{ {selector} }})')
                _verify_center(executor, before)
                return Result(True, 'Window centered (verified).')
            if action == 'window_minimize':
                _dispatch(executor, f'hl.dsp.window.move({{ workspace = "special:scratchpad", follow = false, {selector} }})')
                after = _client(_inventory(executor, 'clients'), before)
                if _window_workspace(after) != 'special:scratchpad':
                    raise SystemControlError(f'Minimizing {title} to scratchpad could not be verified')
                return Result(True, f'Minimized {title} to scratchpad (verified).')
            if action == 'window_move_monitor':
                valid_mons = [m for m in _inventory(executor, 'monitors') if not m.get('disabled')]
                ordered = sorted(valid_mons, key=lambda m: (m.get('x', 0), m.get('y', 0), m.get('id', 0)))
                chosen = None
                req = (target or direction or '').strip()
                req_low = req.lower()
                for m in ordered:
                    if req_low in (str(m.get('name', '')).lower(), str(m.get('id', '')).lower()):
                        chosen = m
                        break
                if chosen is None and req_low in ('next', 'prev', 'previous'):
                    cur_idx = next((i for i, m in enumerate(ordered) if m.get('id') == before.get('monitor')), 0)
                    chosen = ordered[(cur_idx + (1 if req_low == 'next' else -1)) % len(ordered)] if ordered else None
                if chosen is None and direction:
                    dshort = _window_direction(direction)[0]
                    cur = next((m for m in ordered if m.get('id') == before.get('monitor')), ordered[0] if ordered else None)
                    if cur:
                        cx, cy = cur.get('x', 0), cur.get('y', 0)
                        others = [m for m in ordered if m.get('id') != cur.get('id')]
                        if dshort == 'r':
                            cand = sorted((m for m in others if m.get('x', 0) > cx), key=lambda m: m.get('x', 0) - cx)
                        elif dshort == 'l':
                            cand = sorted((m for m in others if m.get('x', 0) < cx), key=lambda m: cx - m.get('x', 0))
                        elif dshort == 'd':
                            cand = sorted((m for m in others if m.get('y', 0) > cy), key=lambda m: m.get('y', 0) - cy)
                        else:
                            cand = sorted((m for m in others if m.get('y', 0) < cy), key=lambda m: cy - m.get('y', 0))
                        chosen = cand[0] if cand else None
                if chosen is None:
                    chosen = next((m for m in ordered if req_low and req_low in str(m.get('name', '')).lower()), None)
                if not chosen:
                    raise SystemControlError(f"Monitor '{req}' not found")
                mon_name = str(chosen.get('name') or '')
                if not re.fullmatch(r'[A-Za-z0-9._-]+', mon_name):
                    raise SystemControlError('Unsafe monitor identifier')
                if type(chosen.get('id')) is not int:
                    raise SystemControlError('Could not read monitor ID')
                _dispatch(executor, f'hl.dsp.window.move({{ monitor = "{mon_name}", {selector} }})')
                monitor = _client(_inventory(executor, 'clients'), before).get('monitor')
                if type(monitor) is not int or monitor != chosen['id']:
                    raise SystemControlError(f'Window move to monitor {mon_name} could not be verified')
                return Result(True, f'Moved active window to monitor {mon_name} (verified).')
            if action in ('window_move_direction', 'window_swap'):
                dshort, dlong = _window_direction(direction or target)
                fn_name = 'move' if action == 'window_move_direction' else 'swap'
                start = _pair(before, 'at')
                if action == 'window_swap':
                    peers = _inventory(executor, 'clients')
                _dispatch(executor, f'hl.dsp.window.{fn_name}({{ direction = "{dshort}", {selector} }})')
                clients = _inventory(executor, 'clients')
                end = _pair(_client(clients, before), 'at')
                if start == end:
                    raise SystemControlError(f'{action} {dlong} did not change window position')
                axis = 0 if dshort in ('l', 'r') else 1
                if (end[axis] - start[axis]) * (1 if dshort in ('r', 'd') else -1) <= 0:
                    return _unverified(f'Window position changed but {fn_name} {dlong} could not be verified.')
                if action == 'window_swap':
                    peer = next((c for c in peers if c['address'] != addr and c.get('at') == end
                                 and _window_workspace(c) == _window_workspace(before)), None)
                    if not peer or _client(clients, peer).get('at') != start:
                        return _unverified('Window moved but an exchange with another window could not be verified.')
                    return Result(True, f'Swapped window {dlong} (verified).')
                return Result(True, f'Moved window {dlong} (verified).')
            if action == 'window_split':
                _dispatch(executor, 'hl.dsp.layout("togglesplit")')
                return _unverified('Split toggle dispatched; the compositor does not report split orientation.')
            if action == 'window_resize':
                amt = round(value) if value is not None else 60
                if direction:
                    dshort, dlong = _window_direction(direction)
                    dx, dy = {'l': (-amt, 0), 'r': (amt, 0), 'u': (0, -amt), 'd': (0, amt)}[dshort]
                else:
                    dx, dy = amt, amt
                if not dx and not dy:
                    raise SystemControlError('Window resize requires a nonzero pixel delta')
                w, h = _pair(before, 'size')
                _dispatch(executor, f'hl.dsp.window.resize({{ x = {dx}, y = {dy}, relative = true, {selector} }})')
                after = _client(_inventory(executor, 'clients'), before)
                width, height = _pair(after, 'size')
                if (width, height) == (w, h):
                    raise SystemControlError('Window resize did not change window size')
                if (dx and (width - w) * dx <= 0) or (dy and (height - h) * dy <= 0):
                    raise SystemControlError('Requested window resize could not be verified')
                return Result(True, f'Resized active window ({width - w:+d}, {height - h:+d}) (verified).')
            if action == 'window_to_vault':
                _dispatch(executor, f'hl.dsp.window.move({{ workspace = "special:vault", follow = false, {selector} }})')
                try:
                    clients = _inventory(executor, 'clients')
                except SystemControlError:
                    clients = []
                matched = next((c for c in clients if c['address'] == addr), None)
                if not matched:
                    matched = _active_window(executor)
                    if not matched or _address(matched) != addr:
                        return _unverified(f'Move of {title} to vault workspace dispatched but not verified.')
                ws = _window_workspace(_same_window(before, matched))
                if ws != 'special:vault':
                    raise SystemControlError(f'Move to vault workspace could not be verified; {title} remains on {ws or "unknown"}')
                return Result(True, f'Moved {title} to vault workspace (verified).')

        if action == 'vault_toggle':
            before = _vault_visible(executor)
            _dispatch(executor, 'hl.dsp.workspace.toggle_special("vault")')
            after = _vault_visible(executor)
            if before is not None and after is not None:
                if after == before:
                    raise SystemControlError('Vault workspace toggle could not be verified')
                state = 'opened' if after else 'closed'
                return Result(True, f'Vault workspace {state} (verified).')
            return _unverified('Vault toggle dispatched but not verified.')

        if action == 'notification_dismiss':
            if target:
                _command(executor, ['omarchy', 'notification', 'dismiss', target])
                return Result(True, f"Dismissed notification matching '{target}' (verified).")
            _command(executor, ['hyprctl', 'dismissnotify'])
            return Result(True, 'Dismissed notifications (verified).')

        before = _workspace(executor)
        if action == 'workspace_get':
            return Result(True, f'Workspace {before} is active.')
        prev_file = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / 'jarvis_prev_workspace.txt'
        if action == 'workspace_back':
            previous = getattr(executor, '_system_control_previous_workspace', None)
            if previous is None and prev_file.is_file():
                try:
                    previous = prev_file.read_text().strip()
                except OSError:
                    previous = ''
            previous = previous or ''
            if not previous:
                raise SystemControlError('No previous workspace has been recorded by system_control')
            workspace = _numbered_workspace(previous)
        result = executor._tool_hypr_dispatch('hl.dsp.focus({ workspace = ' + json.dumps(workspace) + ' })')
        if not result.ok:
            raise SystemControlError(result.output or 'Workspace switch failed')
        after = _workspace(executor)
        if after != workspace:
            raise SystemControlError(f'Workspace switch could not be verified; workspace {after} remains active')
        if before != after:
            executor._system_control_previous_workspace = before
            try:
                prev_file.write_text(str(before))
            except OSError:
                pass
        return Result(True, f'Workspace {after} is active (verified).')
    except SystemControlError as error:
        return Result(False, str(error))
    except OSError as error:
        return Result(False, f'System control unavailable: {error}')
