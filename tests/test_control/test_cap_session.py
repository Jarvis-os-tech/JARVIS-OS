import json
from unittest.mock import patch

from control.cap_session import CAPABILITIES, READ_ONLY, execute


def test_session_state_uses_local_seat_and_lock_hint():
    sessions = [{'session':'12','seat':'seat0','type':'wayland','locked_hint':True}]
    with patch('control.cap_session._sessions', return_value=sessions), patch.dict('os.environ', {'XDG_SESSION_ID':'12','WAYLAND_DISPLAY':'wayland-1'}):
        result = execute(None, 'session.state', 'local', {})
    assert json.loads(result.output)['locked'] is True
    assert json.loads(result.output)['wayland_display'] == 'wayland-1'


def test_switch_rejects_unlocked_or_nonlocal_sessions():
    with patch('control.cap_session._sessions', return_value=[{'session':'22','seat':'seat1','type':'wayland','locked_hint':True}]), patch('control.cap_session.run') as run:
        result = execute(None, 'session.switch', '22', {})
    assert not result.ok
    run.assert_not_called()


def test_exports_exclude_lock_and_only_mark_observations_read_only():
    assert 'session.lock' not in CAPABILITIES
    assert {'session.list','session.state'} <= READ_ONLY
