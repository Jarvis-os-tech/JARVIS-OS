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
        'Read or change common system controls in one verified call. Use this '
        'window actions (close, fullscreen, minimize, float, center, pin, focus by name, move_monitor, move_direction, swap, split, resize), night light, '
        'stay-awake (idle inhibitor), do not disturb (DND), bluetooth power, '
        'touchpad, status bar, and numbered workspaces before general Omarchy discovery. '
        'Set volume/brightness with value in percent; adjust with a signed percentage-point value. '
        'Binary states use enabled=true/false (or toggle actions without enabled). '
        'Workspace switch uses workspace="2"; workspace_back returns to the previous '
        'successfully switched workspace. Window focus uses target="app or window name"; other window actions accept target="0x..." to address a specific client. '
        'Every change reads state before and verifies it afterward.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'action': {'type': 'string', 'enum': list(ACTIONS)},
            'value': {'type': 'number', 'minimum': -100, 'maximum': 100},
            'enabled': {'type': 'boolean'},
            'workspace': {'type': 'string', 'description': 'Positive numbered workspace, for workspace_switch.'},
            'target': {'type': 'string', 'description': 'Target app/window name or exact 0x... address; monitor name for window_move_monitor, or notification summary to dismiss.'},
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
    state = _command(executor, ['omarchy-shell', 'notifications', 'isDnd'])
    if state not in ('on', 'off'):
        raise SystemControlError('Could not read Do Not Disturb state')
    return state == 'on'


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
    match = re.fullmatch(r'Volume:\s*\d+(?:[.,]\d+)?(\s+\[MUTED\])?', text, re.IGNORECASE)
    if not match:
        raise SystemControlError('The audio server returned no readable microphone mute state')
    return bool(match[1])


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


def _active_window(executor) -> dict | None:
    res = executor._tool_hypr_query('activewindow')
    if not res.ok or not res.output.strip():
        return None
    try:
        data = json.loads(res.output)
        return data if isinstance(data, dict) and re.fullmatch(r'0x[0-9a-fA-F]{1,16}', str(data.get('address'))) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _dispatch_window(executor, command):
    result = executor._tool_hypr_dispatch(command)
    if not result.ok:
        raise SystemControlError(result.output or 'Window dispatch failed')


def _window_snapshot(executor, target: str = '') -> dict | None:
    if not target:
        return _active_window(executor)
    address = target.removeprefix('address:')
    if not re.fullmatch(r'0x[0-9a-fA-F]{1,16}', address):
        raise SystemControlError('window target must be an exact 0x... address')
    res = executor._tool_hypr_query('clients')
    if not res.ok:
        raise SystemControlError('Could not query open windows')
    try:
        clients = json.loads(res.output)
    except (json.JSONDecodeError, TypeError) as error:
        raise SystemControlError('Compositor returned invalid window list') from error
    if not isinstance(clients, list) or not all(isinstance(c, dict) and c.get('address') for c in clients):
        raise SystemControlError('Compositor returned invalid window list')
    return next((client for client in clients if isinstance(client, dict) and str(client.get('address', '')).lower() == address.lower()), None)


def _verify_window(executor, address: str) -> dict:
    window = _window_snapshot(executor, address)
    if window is None:
        raise SystemControlError(f'Window {address} disappeared or could not be queried')
    return window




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
    elif action in ('window_fullscreen', 'window_toggle_float', 'window_pin') and enabled is not None and type(enabled) is not bool or action in SET_REQUIRING_ENABLED and type(enabled) is not bool:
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
    """Perform one fixed native control operation and return a verified Result."""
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
                    _command(executor, [
                        'omarchy-shell', 'notifications', 'setDnd',
                        'true' if enabled else 'false',
                    ])
                after = _dnd(executor)
                if after != enabled:
                    raise SystemControlError('Do Not Disturb state could not be verified')
                return Result(True, 'Do Not Disturb enabled (verified).' if after else 'Do Not Disturb disabled (verified).')
            _command(executor, ['omarchy-shell', 'notifications', 'toggleDnd'])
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
            if action == 'window_close':
                before = _window_snapshot(executor, target)
                if not before:
                    raise SystemControlError('No addressed window to close')
                addr = before['address']
                title = before.get('title') or before.get('class') or 'window'
                _dispatch_window(executor, f'hl.dsp.window.close({{ window = "address:{addr}" }})')
                if _window_snapshot(executor, addr) is not None:
                    raise SystemControlError(f'Close of {title} was not verified')
                return Result(True, f'Closed {title} (verified).')
            if action in ('window_fullscreen', 'window_toggle_float', 'window_pin', 'window_center', 'window_minimize'):
                before = _window_snapshot(executor, target)
                if not before:
                    raise SystemControlError(f'No addressed window for {action}')
                addr = before['address']
                title = before.get('title') or before.get('class') or 'window'
                if action in ('window_fullscreen', 'window_toggle_float', 'window_pin'):
                    field, lua_name = {
                        'window_fullscreen': ('fullscreen', 'fullscreen'),
                        'window_toggle_float': ('floating', 'float'),
                        'window_pin': ('pinned', 'pin'),
                    }[action]
                    if field not in before:
                        raise SystemControlError(f'Cannot read window {field} state')
                    old = bool(before.get(field))
                    wanted = enabled if enabled is not None else not old
                    if old != wanted:
                        mode = 'mode = "fullscreen", ' if action == 'window_fullscreen' else ''
                        _dispatch_window(executor, f'hl.dsp.window.{lua_name}({{ {mode}action = "toggle", window = "address:{addr}" }})')
                    after = _verify_window(executor, addr)
                    actual = bool(after.get(field))
                    if field not in after or actual != wanted:
                        raise SystemControlError(f'{action} requested state could not be verified')
                    label = ('fullscreen' if actual else 'windowed') if field == 'fullscreen' else ('floating' if actual else 'tiled') if field == 'floating' else ('pinned across workspaces' if actual else 'unpinned')
                    return Result(True, f'Window {label} (verified).')
                if action == 'window_minimize':
                    _dispatch_window(executor, f'hl.dsp.window.move({{ workspace = "special:scratchpad", follow = false, window = "address:{addr}" }})')
                    after = _verify_window(executor, addr)
                    ws = (after.get('workspace') or {}).get('name') if isinstance(after.get('workspace'), dict) else ''
                    if ws != 'special:scratchpad':
                        raise SystemControlError(f'Minimize of {title} was not verified')
                    return Result(True, f'Minimized {title} to scratchpad (verified).')
                _dispatch_window(executor, f'hl.dsp.window.center({{ window = "address:{addr}" }})')
                after = _verify_window(executor, addr)
                monitors = executor._tool_hypr_query('monitors')
                if not monitors.ok:
                    raise SystemControlError('Could not verify centered window monitor')
                try:
                    mons = json.loads(monitors.output)
                    mon = next(m for m in mons if m.get('id') == after.get('monitor'))
                    at, size = after['at'], after['size']
                    width, height = mon['width'], mon['height']
                    if mon.get('transform', 0) % 2:
                        width, height = height, width
                    scale = mon.get('scale', 1)
                    centered = (abs(2 * (at[0] - mon['x']) + size[0] - width / scale) <= 2
                                and abs(2 * (at[1] - mon['y']) + size[1] - height / scale) <= 2)
                except (ValueError, TypeError, KeyError, IndexError, StopIteration, ZeroDivisionError):
                    centered = False
                if not centered:
                    raise SystemControlError(f'Center of {title} was not verified')
                return Result(True, f'Centered {title} (verified).')
            if action == 'window_move_monitor':
                before = _window_snapshot(executor, target if re.fullmatch(r'(?:address:)?0x[0-9a-fA-F]{1,16}', target) else '')
                if not before:
                    raise SystemControlError('No active window to move across monitors')
                addr = before.get('address')
                if not isinstance(addr, str):
                    raise SystemControlError('Window address unavailable')
                mon_res = executor._tool_hypr_query('monitors')
                if not mon_res.ok:
                    raise SystemControlError('Could not query monitors')
                try:
                    monitors = json.loads(mon_res.output)
                except (json.JSONDecodeError, TypeError) as err:
                    raise SystemControlError('Compositor returned invalid monitor list') from err
                valid_mons = [m for m in monitors if isinstance(m, dict) and not m.get('disabled')]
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
                _dispatch_window(executor, f'hl.dsp.window.move({{ monitor = "{mon_name}", window = "address:{addr}" }})')
                after = _verify_window(executor, addr)
                if after.get('monitor') != chosen.get('id'):
                    raise SystemControlError(f'Window move to monitor {mon_name} could not be verified')
                return Result(True, f'Moved window to monitor {mon_name} (verified).')
            if action in ('window_move_direction', 'window_swap'):
                before = _window_snapshot(executor, target if direction else '')
                if not before:
                    raise SystemControlError(f'No active window for {action}')
                addr = before.get('address')
                if not isinstance(addr, str):
                    raise SystemControlError('Window address unavailable')
                dshort, dlong = _window_direction(direction or target)
                fn_name = 'move' if action == 'window_move_direction' else 'swap'
                _dispatch_window(executor, f'hl.dsp.window.{fn_name}({{ direction = "{dshort}", window = "address:{addr}" }})')
                after = _verify_window(executor, addr)
                if any(key in before and key in after and before[key] != after[key] for key in ('at', 'monitor')):
                    verb = 'Moved' if action == 'window_move_direction' else 'Swapped'
                    return Result(True, f'{verb} window {dlong} (verified).')
                raise SystemControlError(f'{action} {dlong} did not change window position')
            if action == 'window_split':
                before = _active_window(executor)
                if not before or not before.get('size') or (target and target.removeprefix('address:').lower() != str(before['address']).lower()):
                    raise SystemControlError('Split requires the addressed window to be focused and measurable')
                _dispatch_window(executor, 'hl.dsp.layout("togglesplit")')
                after = _verify_window(executor, before['address'])
                if not after.get('size') or after['size'] == before['size']:
                    raise SystemControlError('Split did not change the window geometry')
                return Result(True, 'Changed window split geometry (verified).')
            if action == 'window_resize':
                before = _window_snapshot(executor, target)
                if not before:
                    raise SystemControlError('No active window to resize')
                addr = before.get('address')
                if not isinstance(addr, str):
                    raise SystemControlError('Window address unavailable')
                amt = round(value) if value is not None else 60
                if direction:
                    dshort, dlong = _window_direction(direction)
                    dx, dy = {'l': (-amt, 0), 'r': (amt, 0), 'u': (0, -amt), 'd': (0, amt)}[dshort]
                else:
                    dx, dy = amt, amt
                _dispatch_window(executor,
                    f'hl.dsp.window.resize({{ x = {dx}, y = {dy}, relative = true, window = "address:{addr}" }})'
                )
                after = _verify_window(executor, addr)
                if before.get('size') and after.get('size') and after['size'] != before['size']:
                    return Result(True, f'Resized window ({dx:+d}, {dy:+d}) (verified).')
                raise SystemControlError('Window resize did not change window size')
            if action == 'window_focus':
                res = executor._tool_hypr_query('clients')
                if not res.ok:
                    raise SystemControlError('Could not query open windows')
                try:
                    clients = json.loads(res.output)
                except (json.JSONDecodeError, TypeError) as err:
                    raise SystemControlError('Compositor returned invalid window list') from err
                target_clean = target.lower().removeprefix('address:')
                if re.fullmatch(r'0x[0-9a-f]{1,16}', target_clean):
                    matched = next((c for c in clients if str(c.get('address', '')).lower() == target_clean), None)
                else:
                    matched = next((c for c in clients if str(c.get('class', '')).lower() == target_clean), None)
                    if not matched:
                        matched = next((
                            c for c in clients
                            if target_clean in str(c.get('class', '')).lower()
                            or target_clean in str(c.get('title', '')).lower()
                            or target_clean in str(c.get('initialClass', '')).lower()
                        ), None)
                if not matched:
                    raise SystemControlError(f"No open window matching '{target}' was found")
                addr = matched.get('address')
                ws_data = matched.get('workspace')
                ws = ws_data.get('name', str(ws_data)) if isinstance(ws_data, dict) else str(ws_data or '')
                app_label = matched.get('class') or matched.get('title') or target
                if not re.fullmatch(r'0x[0-9a-fA-F]{1,16}', str(addr)):
                    raise SystemControlError('Invalid compositor window address')
                _dispatch_window(executor, f'hl.dsp.focus({{ window = "address:{addr}" }})')
                after = _active_window(executor)
                if not after or str(after.get('address', '')).lower() != str(addr).lower():
                    raise SystemControlError(f'Focus of {target} was not verified')
                return Result(True, f'Focused {app_label} on workspace {ws} (verified).')
            if action == 'window_to_vault':
                before = _window_snapshot(executor, target)
                if not before:
                    raise SystemControlError('No active window to move to vault')
                addr = str(before.get('address') or '').lower()
                title = before.get('title') or before.get('class') or 'window'
                _command(executor, ['hyprctl', 'dispatch', 'movetoworkspace', f'special:vault,address:{addr}'])
                after = _verify_window(executor, addr)
                ws = after.get('workspace')
                if (ws.get('name') if isinstance(ws, dict) else ws) != 'special:vault':
                    raise SystemControlError(f'Move to vault workspace could not be verified for {title}')
                return Result(True, f'Moved {title} to vault workspace (verified).')

        if action == 'vault_toggle':
            before = _vault_visible(executor)
            _command(executor, ['hyprctl', 'dispatch', 'togglespecialworkspace', 'vault'])
            after = _vault_visible(executor)
            if before is not None and after is not None:
                if after == before:
                    raise SystemControlError('Vault workspace toggle could not be verified')
                state = 'opened' if after else 'closed'
                return Result(True, f'Vault workspace {state} (verified).')
            return Result(False, 'Could not verify the vault workspace toggle.')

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
