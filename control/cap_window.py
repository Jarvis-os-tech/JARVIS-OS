"""Address-scoped Hyprland window controls and existing UI-tool adapters."""
from __future__ import annotations

import json
import re

from .tools import Result

CAPABILITIES = frozenset({
    'window.activate', 'window.caret', 'window.click', 'window.click_text', 'window.close_app',
    'window.control_focus', 'window.controls', 'window.cycle', 'window.delete', 'window.drag',
    'window.group', 'window.join_group', 'window.key', 'window.maximize', 'window.monitor',
    'window.move', 'window.pointer', 'window.position', 'window.replace_sentence', 'window.resize',
    'window.restart', 'window.scroll', 'window.select_item', 'window.select_text', 'window.snap',
    'window.ui', 'window.value', 'window.vision', 'window.wait_event',
})
READ_ONLY = frozenset({'window.controls', 'window.ui', 'window.vision'})
_ADDR = re.compile(r'0x[0-9a-fA-F]{1,16}')
DEPENDENCIES = {
    'window.drag': ('hyprctl', 'grim', 'ydotool'),
    'window.scroll': ('hyprctl', 'grim', 'ydotool'),
    'window.restart': ('hyprctl', 'gio'),
    'window.vision': ('hyprctl', 'grim', 'tesseract'),
}


def _window(executor, address):
    if not isinstance(address, str) or not _ADDR.fullmatch(address): raise ValueError('Window target must be an exact compositor address')
    result = executor._tool_hypr_query('clients')
    if not result.ok: raise ValueError(result.output or 'Could not inspect compositor windows')
    rows = json.loads(result.output)
    if not isinstance(rows, list): raise TypeError('Compositor returned invalid windows')
    match = next((row for row in rows if isinstance(row, dict) and str(row.get('address', '')).lower() == address.lower()), None)
    if match is None: raise ValueError('Target window is no longer open')
    return match


def _dispatch(executor, expression):
    result = executor._tool_hypr_dispatch(expression)
    if not result.ok: raise ValueError(result.output or 'Hyprland rejected window operation')


def _active(executor):
    result = executor._tool_hypr_query('activewindow')
    if not result.ok:
        raise ValueError('No focused window')
    active = json.loads(result.output)
    if not _ADDR.fullmatch(str(active.get('address', ''))):
        raise ValueError('The focused window has no stable address')
    return active


def _geometry(executor, window, action, params):
    address = window['address']
    selector = f'window = "address:{address}"'
    if action == 'snap':
        monitor = next((m for m in executor._query_json('monitors') if m['id'] == window['monitor']), None)
        if not monitor:
            raise ValueError('Cannot resolve the active monitor')
        width, height = monitor['width'], monitor['height']
        if monitor.get('transform', 0) % 2:
            width, height = height, width
        left, top, right, bottom = monitor.get('reserved', [0, 0, 0, 0])
        width = (round(width / monitor['scale']) - left - right) // 2
        height = round(height / monitor['scale']) - top - bottom
        x = monitor['x'] + left + (width if params['side'] == 'right' else 0)
        y = monitor['y'] + top
        if window.get('floating') is False:
            _dispatch(executor, f'hl.dsp.window.float({{ action = "enable", {selector} }})')
            window = _window(executor, address)
        params = {'x': x, 'y': y, 'width': width, 'height': height}
    if window.get('floating') is not True:
        raise ValueError('Positioning requires a floating window')
    if action in ('resize', 'snap'):
        w, h = params['width'], params['height']
        _dispatch(executor, f'hl.dsp.window.resize({{ x = {w}, y = {h}, relative = false, {selector} }})')
        if _window(executor, address).get('size') != [w, h]:
            raise ValueError('Requested window size not verified')
    if action in ('position', 'snap'):
        x, y = params['x'], params['y']
        _dispatch(executor, f'hl.dsp.window.move({{ x = {x}, y = {y}, relative = false, {selector} }})')
        if _window(executor, address).get('at') != [x, y]:
            raise ValueError('Requested position not verified')
    return Result(True, f'Window {action} verified')


def execute(executor, capability: str, target: str, params: dict) -> Result:
    try:
        if capability not in CAPABILITIES or not isinstance(params, dict): raise ValueError('Invalid window capability arguments')
        if capability == 'window.close_app':
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', target): raise ValueError('Application target must be a class or desktop-id token')
            clients = executor._query_json('clients')
            matches = [c for c in clients if c.get('class') == target]
            if not matches:
                raise ValueError('No exact matching window class')
            for client in matches:
                current = _window(executor, client['address'])
                if current.get('pid') != client.get('pid') or current.get('class') != target:
                    raise ValueError('Window identity changed during close')
                result = executor._tool_system_control('window_close', target=client['address'])
                if not result.ok:
                    return result
            return Result(True, f'Closed {len(matches)} addressed windows (verified)')
        if capability == 'window.cycle':
            before = _active(executor)
            direction = 'true' if params['direction'] == 'next' else 'false'
            _dispatch(executor, f'hl.dsp.window.cycle_next({{ next = {direction} }})')
            if _active(executor)['address'] == before['address']:
                raise ValueError('No change in window focus')
            return Result(True, 'Window focus changed (verified)')
        if capability == 'window.snap' and not target:
            target = _active(executor)['address']
        window = _window(executor, target)
        if capability in ('window.vision', 'window.pointer', 'window.click', 'window.click_text', 'window.drag', 'window.scroll'):
            from . import cap_pointer
            return cap_pointer.execute(executor, capability, window, params)
        if capability in ('window.position', 'window.resize', 'window.snap'):
            return _geometry(executor, window, capability.split('.')[1], params)
        if capability == 'window.maximize':
            enabled = params['state'] == 'on'
            mode = 'set' if enabled else 'unset'
            if type(window.get('fullscreen')) is not int:
                raise ValueError('Cannot read the maximized state')
            if bool(window['fullscreen'] & 1) != enabled:
                _dispatch(executor, f'hl.dsp.window.fullscreen({{ mode = "maximized", action = "{mode}", window = "address:{target}" }})')
            if bool(_window(executor, target)['fullscreen'] & 1) != enabled:
                raise ValueError('Maximized state not verified')
            return Result(True, f'Maximized state {mode} (verified)')
        if capability in ('window.group', 'window.join_group'):
            if _active(executor)['address'] != target or not isinstance(window.get('grouped'), list):
                raise ValueError('Require the addressed window to be focused with a known group state')
            before = set(window['grouped'])
            if capability == 'window.group':
                enabled = params['state'] == 'on'
                if bool(before) != enabled:
                    _dispatch(executor, 'hl.dsp.group.toggle()')
                verified = bool(_window(executor, target)['grouped']) == enabled
            else:
                direction = params['direction'][0]
                _dispatch(executor, f'hl.dsp.window.move({{ into_group = "{direction}" }})')
                after = set(_window(executor, target)['grouped'])
                verified = bool(after - before - {target})
            return Result(True, json.dumps({'verified': verified}))
        if capability == 'window.restart':
            from .cap_apps import _desktop
            from .cap_apps import execute as app_action
            app = params['application']
            entry = _desktop(app)
            identity = window.get('class', '')
            if not entry or not identity or identity.casefold() not in (
                app.removesuffix('.desktop').casefold(),
                entry[1]['Desktop Entry'].get('StartupWMClass', '').casefold()):
                raise ValueError('The desktop entry does not match the selected application')
            closed = executor._tool_system_control('window_close', target=target)
            if not closed.ok:
                return closed
            return app_action(executor, 'app.launch', app, {'class': identity})
        if capability == 'window.move':
            workspace = params.get('workspace')
            if type(workspace) is not int or not 1 <= workspace <= 99: raise ValueError('workspace must be 1–99')
            _dispatch(executor, f'hl.dsp.window.move({{ workspace = "{workspace}", window = "address:{target}" }})')
            after = _window(executor, target); ws = after.get('workspace'); actual = ws.get('name') if isinstance(ws, dict) else ws
            if str(actual) != str(workspace): raise ValueError('Window workspace change could not be verified')
            return Result(True, f'Window moved to workspace {workspace} (verified).')
        if capability == 'window.monitor':
            monitor_id = params.get('monitor')
            if type(monitor_id) is not int or not 0 <= monitor_id <= 65535: raise ValueError('monitor must be a nonnegative ID')
            result = executor._tool_hypr_query('monitors')
            if not result.ok: raise ValueError(result.output or 'Could not query monitors')
            monitors = json.loads(result.output)
            mon = next((m for m in monitors if isinstance(m, dict) and m.get('id') == monitor_id), None)
            if mon is None: raise ValueError('Monitor ID is not connected')
            name = mon.get('name')
            if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+', name): raise ValueError('Invalid monitor name')
            _dispatch(executor, f'hl.dsp.window.move({{ monitor = "{name}", window = "address:{target}" }})')
            if _window(executor, target).get('monitor') != monitor_id: raise ValueError('Window monitor change could not be verified')
            return Result(True, f'Window moved to monitor {monitor_id} (verified).')
        if capability == 'window.key':
            key, modifiers = params.get('key'), params.get('modifiers', '')
            if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_]{1,32}', key) or not isinstance(modifiers, str) or not re.fullmatch(r'(?:CTRL|ALT|SHIFT|SUPER)(?:\+(?:CTRL|ALT|SHIFT|SUPER)){0,3}|', modifiers): raise ValueError('Invalid key or modifier chord')
            result = executor._tool_send_shortcut(modifiers.replace('+', ' '), key, 'address:' + target)
            return result if isinstance(result, Result) else Result(False, 'Key delivery returned invalid result')
        from . import cap_access
        return cap_access.execute(executor, capability, target, params)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
        return Result(False, str(exc))
