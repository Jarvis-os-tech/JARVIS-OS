"""Bounded Hyprland and Omarchy desktop controls."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .tools import Result

CAPABILITIES = frozenset({
    'desktop.bind', 'desktop.bindings', 'desktop.errors', 'desktop.monitors', 'desktop.reload', 'desktop.rule', 'desktop.workspaces',
    'display.enabled', 'display.extend', 'display.hdr', 'display.mirror', 'display.mode', 'display.position',
    'display.power', 'display.primary', 'display.rotation', 'display.scale', 'display.temperature',
    'input.devices', 'input.kb_layout', 'input.scroll_factor', 'input.sensitivity',
    'notification.dismiss', 'notification.dismiss_all', 'notification.history', 'notification.send', 'notification.dnd',
    'omarchy.bar', 'omarchy.dock', 'omarchy.layout', 'omarchy.menu', 'omarchy.wallpaper',
    'omarchy.dnd', 'omarchy.theme', 'omarchy.themes',
})
READ_ONLY = frozenset({'desktop.bindings', 'desktop.errors', 'desktop.monitors', 'desktop.workspaces', 'input.devices', 'omarchy.themes'})


def _run(executor, argv):
    result = executor._shell(argv, timeout=6, limit=16000)
    if not result.ok: raise ValueError(result.output or f'{argv[0]} failed')
    return result.output.strip()


def _monitors(executor):
    data = json.loads(_run(executor, ['hyprctl', '-j', 'monitors']))
    if not isinstance(data, list) or not all(isinstance(m, dict) and isinstance(m.get('name'), str) for m in data):
        raise ValueError('Hyprland returned invalid monitor data')
    return data


def _monitor(executor, name):
    mon = next((m for m in _monitors(executor) if m['name'] == name), None)
    if mon is None: raise ValueError(f'Monitor {name!r} is not connected')
    return mon


def _system(executor, action, **kwargs):
    result = executor._tool_system_control(action, **kwargs)
    return result if isinstance(result, Result) else Result(False, 'Desktop control returned invalid result')


def _monitor_settings(mon):
    return f'{mon.get("width", 0)}x{mon.get("height", 0)}@{mon.get("refreshRate", 60):g},{mon.get("x", 0)}x{mon.get("y", 0)},{mon.get("scale", 1)},{mon.get("transform", 0)}'


def _shell_ipc(executor, target, method, *args):
    return _run(executor, ['omarchy-shell', target, method, *args])


def execute(executor, capability: str, target: str, params: dict) -> Result:
    try:
        if capability not in CAPABILITIES or not isinstance(target, str) or not isinstance(params, dict):
            raise ValueError('Invalid desktop capability arguments')
        p = params
        if capability in READ_ONLY:
            if capability == 'desktop.monitors': return Result(True, json.dumps(_monitors(executor)))
            commands = {
                'desktop.bindings': ['hyprctl', '-j', 'binds'], 'desktop.errors': ['hyprctl', 'configerrors'],
                'desktop.workspaces': ['hyprctl', '-j', 'workspaces'], 'input.devices': ['hyprctl', '-j', 'devices'],
                'omarchy.themes': ['omarchy', 'theme', 'list'],
            }
            output = _run(executor, commands[capability])
            if capability == 'desktop.bindings':
                binds = json.loads(output, strict=False)
                if not isinstance(binds, list): raise ValueError('Hyprland returned invalid bindings')
                output = json.dumps([{k: v for k, v in b.items() if k not in ('arg', 'dispatcher')} for b in binds if isinstance(b, dict)])
            elif capability == 'desktop.errors':
                output = json.dumps({'errors': output, 'verified': output in ('', 'done', 'no errors', '[]')})
            elif capability == 'desktop.workspaces':
                workspaces = json.loads(output)
                if not isinstance(workspaces, list): raise ValueError('Hyprland returned invalid workspaces')
                output = json.dumps([{k: v for k, v in w.items() if k != 'lastwindowtitle'} for w in workspaces if isinstance(w, dict)])
            return Result(True, output)
        if capability == 'desktop.bind':
            action = p.get('action')
            command_map = {'menu': 'omarchy menu', 'terminal': 'omarchy launch terminal', 'browser': 'omarchy launch browser', 'files': 'omarchy launch file-manager'}
            if not re.fullmatch('[A-Z0-9]', target) or action not in command_map: raise ValueError('Use one uppercase key and a supported action')
            binds = json.loads(_run(executor, ['hyprctl', '-j', 'binds']))
            if any(str(b.get('key', '')).upper() == target and 'SUPER' in str(b.get('mod', '')).upper() for b in binds if isinstance(b, dict)):
                raise ValueError(f'SUPER+{target} is already bound')
            _run(executor, ['hyprctl', 'keyword', 'bind', f'SUPER,{target},exec,{command_map[action]}'])
            return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'binding': f'SUPER+{target}'}))
        if capability == 'desktop.reload':
            _run(executor, ['hyprctl', 'reload'])
            errors = _run(executor, ['hyprctl', 'configerrors'])
            if errors and errors not in ('[]', 'no errors'): raise ValueError('Hyprland config errors: ' + errors[:1000])
            return Result(True, json.dumps({'status': 'reloaded', 'verified': True, 'errors': errors}))
        if capability == 'desktop.rule':
            mode = p.get('mode')
            if not re.fullmatch('[A-Za-z0-9_.-]+', target) or mode not in ('float', 'tile', 'fullscreen', 'maximize'):
                raise ValueError('Invalid class or window mode')
            _run(executor, ['hyprctl', 'keyword', 'windowrule', f'{mode},class:{target}'])
            return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'class': target, 'mode': mode}))

        if capability.startswith('display.'):
            if capability == 'display.temperature':
                temperature = p.get('temperature')
                if type(temperature) is not int or not 2500 <= temperature <= 6500: raise ValueError('temperature must be 2500–6500')
                _run(executor, ['hyprctl', 'hyprsunset', 'temperature', str(temperature)])
                return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'temperature': temperature}))
            monitors = _monitors(executor)
            mon = next((m for m in monitors if m['name'] == target), None)
            if mon is None: raise ValueError(f'Monitor {target!r} is not connected')
            if capability == 'display.power':
                state = p.get('state')
                if state not in ('on', 'off'): raise ValueError('state must be on or off')
                _run(executor, ['hyprctl', 'dispatch', 'dpms', state, target])
                return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'monitor': target, 'state': state}))
            if capability == 'display.primary':
                _run(executor, ['xrandr', '--output', target, '--primary'])
                return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'monitor': target}))
            if capability == 'display.hdr':
                state = p.get('state')
                if state not in ('on', 'off'): raise ValueError('state must be on or off')
                settings = _monitor_settings(mon) + (',cm,hdr' if state == 'on' else ',cm,auto')
            elif capability == 'display.enabled':
                state = p.get('state')
                if state not in ('on', 'off'): raise ValueError('state must be on or off')
                if bool(mon.get('disabled')) == (state == 'off'): return Result(True, 'Requested monitor state already active (verified).')
                if state == 'off' and sum(not bool(m.get('disabled')) for m in monitors) <= 1:
                    raise ValueError('Cannot disable the last active monitor')
                settings = 'disable' if state == 'off' else f'preferred,{mon.get("x", 0)}x{mon.get("y", 0)},{mon.get("scale", 1)}'
            elif capability == 'display.mode':
                mode = p.get('mode', '')
                if not isinstance(mode, str) or not re.fullmatch(r'[1-9]\d{2,4}x[1-9]\d{2,4}@[1-9]\d{0,2}(?:\.\d{1,3})?', mode): raise ValueError('mode must be widthxheight@refresh')
                if mode not in [str(x) for x in mon.get('availableModes', [])]: raise ValueError('Mode is not listed for this monitor')
                settings = f'{mode},{mon.get("x", 0)}x{mon.get("y", 0)},{mon.get("scale", 1)},{mon.get("transform", 0)}'
            elif capability == 'display.position':
                x, y = p.get('x'), p.get('y')
                if type(x) is not int or type(y) is not int or not -32768 <= x <= 32767 or not -32768 <= y <= 32767: raise ValueError('Invalid monitor coordinates')
                settings = _monitor_settings(mon).split(',', 1)[0] + f',{x}x{y},{mon.get("scale", 1)},{mon.get("transform", 0)}'
            elif capability == 'display.scale':
                percent = p.get('percent')
                if type(percent) is not int or not 50 <= percent <= 400: raise ValueError('scale percent must be 50–400')
                settings = _monitor_settings(mon).split(',', 1)[0] + f',{mon.get("x", 0)}x{mon.get("y", 0)},{percent / 100:g},{mon.get("transform", 0)}'
            elif capability == 'display.rotation':
                degrees = p.get('degrees')
                if degrees not in ('0', '90', '180', '270'): raise ValueError('degrees must be 0, 90, 180, or 270')
                settings = _monitor_settings(mon).rsplit(',', 1)[0] + f',{ {"0": 0, "90": 1, "180": 2, "270": 3}[degrees] }'
            elif capability in ('display.extend', 'display.mirror'):
                source = p.get('source')
                if not isinstance(source, str) or source == target: raise ValueError('A different connected source monitor is required')
                source_mon = next((m for m in monitors if m['name'] == source), None)
                if source_mon is None: raise ValueError(f'Monitor {source!r} is not connected')
                if capability == 'display.extend':
                    settings = f'preferred,{source_mon.get("x", 0) + source_mon.get("width", 0)}x{source_mon.get("y", 0)},{mon.get("scale", 1)}'
                else:
                    settings = f'{source_mon.get("width", 0)}x{source_mon.get("height", 0)}@{source_mon.get("refreshRate", 60):g},{source_mon.get("x", 0)}x{source_mon.get("y", 0)},{mon.get("scale", 1)},{mon.get("transform", 0)},mirror,{source}'
            else: raise ValueError(f'Unsupported display operation: {capability}')
            _run(executor, ['hyprctl', 'keyword', 'monitor', f'{target},{settings}'])
            return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'monitor': target, 'settings': settings}))
        if capability == 'input.kb_layout':
            value = p.get('layout', '')
            if not isinstance(value, str) or not re.fullmatch(r'[a-z]{2,3}(?:,[a-z]{2,3}){0,3}', value): raise ValueError('Invalid keyboard layout list')
            _run(executor, ['hyprctl', 'keyword', 'input:kb_layout', value])
            return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'layout': value}))
        if capability in ('input.sensitivity', 'input.scroll_factor'):
            value = p.get('percent'); low, high = (10, 500) if capability == 'input.scroll_factor' else (-100, 100)
            if type(value) is not int or not low <= value <= high: raise ValueError(f'percent must be {low}–{high}')
            option = 'input:touchpad:scroll_factor' if capability == 'input.scroll_factor' else 'input:sensitivity'
            _run(executor, ['hyprctl', 'keyword', option, f'{value / 100:g}'])
            return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'percent': value}))
        if capability in ('notification.dnd', 'omarchy.dnd'):
            state = p.get('state') if capability == 'notification.dnd' else target
            if state not in ('on', 'off', 'toggle'): raise ValueError('DND state must be on, off, or toggle')
            if state == 'toggle':
                return Result(True, _shell_ipc(executor, 'notifications', 'toggleDnd'))
            return Result(True, _shell_ipc(executor, 'notifications', 'setDnd', 'true' if state == 'on' else 'false'))
        if capability == 'notification.dismiss': return Result(True, _shell_ipc(executor, 'notifications', 'dismissOne'))
        if capability == 'notification.dismiss_all': return Result(True, _shell_ipc(executor, 'notifications', 'dismissAll'))
        if capability == 'notification.history': return Result(True, _shell_ipc(executor, 'notifications', 'showHistory'))
        if capability == 'notification.send':
            summary, urgency = p.get('summary'), p.get('urgency', 'normal')
            if not isinstance(summary, str) or not summary.strip() or len(summary) > 120 or any(c in summary for c in '\r\n\0') or urgency not in ('low', 'normal', 'critical'):
                raise ValueError('Invalid notification summary or urgency')
            _run(executor, ['notify-send', '--urgency', urgency, '--', summary])
            return Result(True, json.dumps({'status': 'dispatched', 'verified': False}))
        if capability == 'omarchy.theme':
            available = _run(executor, ['omarchy', 'theme', 'list']); current = _run(executor, ['omarchy', 'theme', 'current'])
            installed = {line.strip().casefold() for line in available.splitlines() if line.strip()}
            if not target or any(c in target for c in '\r\n\0') or target.casefold() not in installed: raise ValueError('Theme is not listed as installed')
            _run(executor, ['omarchy', 'theme', 'set', target]); after = _run(executor, ['omarchy', 'theme', 'current'])
            if target.casefold() not in after.casefold() or after == current: raise ValueError('Theme change was not verified by Omarchy')
            return Result(True, json.dumps({'status': 'changed', 'verified': True, 'theme': after}))
        if capability.startswith('omarchy.'):
            commands = {
                'omarchy.bar': ['bar', 'position', target],
                'omarchy.dock': ['dock', 'visibility', target],
                'omarchy.layout': ['hyprland', 'workspace', 'layout', 'default', target],
                'omarchy.menu': ['menu', 'toggle'] if target == 'toggle' else ['menu', 'summon' if target == 'on' else 'close'],
                'omarchy.wallpaper': ['theme', 'bg', 'set', target],
            }
            if capability == 'omarchy.wallpaper' and (not Path(target).is_absolute() or not Path(target).is_file()): raise ValueError('Wallpaper must be an existing local file')
            if capability == 'omarchy.menu' and target not in ('on', 'off', 'toggle'): raise ValueError('menu state must be on, off, or toggle')
            _run(executor, ['omarchy', *commands[capability]])
            return Result(True, json.dumps({'status': 'dispatched', 'verified': False, 'target': target}))
        raise ValueError(f'Unsupported capability: {capability}')
    except (OSError, ValueError, TimeoutError, json.JSONDecodeError, TypeError, KeyError) as exc:
        return Result(False, str(exc))
