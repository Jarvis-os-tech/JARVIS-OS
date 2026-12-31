"""Local graphical session inspection and guarded session actions."""
from __future__ import annotations

import json
import os
import re

from .cap_native import run
from .tools import Result

CAPABILITIES = frozenset({'session.greeter', 'session.list', 'session.logout', 'session.state', 'session.switch', 'session.switch_user'})
READ_ONLY = frozenset({'session.list', 'session.state'})


def _sessions():
    data = json.loads(run(['loginctl', 'list-sessions', '--json=short', '--no-legend']))
    if isinstance(data, dict): data = data.get('sessions', [])
    if not isinstance(data, list): raise ValueError('unexpected login session response')
    sessions = []
    for row in data:
        sid = str(row.get('session', ''))
        if not re.fullmatch(r'[A-Za-z0-9]{1,64}', sid) or row.get('seat') != os.getenv('XDG_SEAT', 'seat0'):
            continue
        info = run(['loginctl', 'show-session', sid, '--no-pager'])
        fields = dict(line.split('=', 1) for line in info.splitlines() if '=' in line)
        if fields.get('Type') not in ('wayland', 'x11') or fields.get('Remote') != 'no':
            continue
        sessions.append({'session':sid, 'user':fields.get('Name'), 'uid':fields.get('User'),
                         'type':fields['Type'], 'class':fields.get('Class'), 'seat':fields.get('Seat'),
                         'active':fields.get('Active') == 'yes', 'locked_hint':fields.get('LockedHint') == 'yes'})
    return sessions


def execute(executor, capability: str, target: str, params: dict) -> Result:
    del executor, params
    try:
        if capability not in CAPABILITIES: return Result(False, 'unsupported capability')
        sessions = [s for s in _sessions() if s.get('seat') == os.getenv('XDG_SEAT', 'seat0')]
        own = os.getenv('XDG_SESSION_ID') or next((s['session'] for s in sessions
              if s.get('uid') == str(os.getuid()) and s.get('active')), '')
        if capability == 'session.list': return Result(True, json.dumps(sessions))
        if capability == 'session.state':
            current = next((s for s in sessions if str(s.get('session')) == own), None)
            if current is None:
                return Result(False, 'No matching graphical login session')
            return Result(True, json.dumps({'session':current, 'locked': bool(current and current.get('locked_hint', False)), 'wayland_display': os.environ.get('WAYLAND_DISPLAY')}))
        if capability == 'session.logout':
            if not re.fullmatch(r'[A-Za-z0-9]{1,64}', own): return Result(False, 'current session identity unavailable')
            if not any(str(s.get('session')) == own for s in sessions): return Result(False, 'current graphical session not found')
            return Result(True, json.dumps({'status':'dispatched','verified':False,'output':run(['loginctl','terminate-session',own])}))
        if not own or not any(s['session'] == own for s in sessions):
            return Result(False, 'Current graphical session identity is unavailable')
        candidates = [s for s in sessions if s['session'] != own and (
            s.get('class') == 'greeter' if capability == 'session.greeter' else
            s.get('locked_hint') and s['session' if capability == 'session.switch' else 'user'] == target)]
        if len(candidates) != 1:
            return Result(False, 'No unique locked destination or greeter on this seat')
        sid = candidates[0]['session']
        run(['loginctl', 'lock-session', own])
        if run(['loginctl', 'show-session', own, '-p', 'LockedHint', '--value']) != 'yes':
            return Result(False, 'Current session did not lock; not switching')
        run(['loginctl', 'activate', sid])
        active = run(['loginctl', 'show-session', sid, '-p', 'Active', '--value']) == 'yes'
        return Result(True, json.dumps({'verified':active, 'session':sid}))
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        return Result(False, str(exc))
