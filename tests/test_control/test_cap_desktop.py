import json
from unittest.mock import Mock

from control.cap_desktop import CAPABILITIES, READ_ONLY, execute
from control.tools import Result


def executor(*outputs):
    obj = Mock()
    obj._shell.side_effect = [Result(True, value) for value in outputs]
    return obj


def test_capability_exports_match_safe_scope():

    assert {'desktop.monitors', 'desktop.workspaces', 'display.mode', 'input.devices', 'notification.send', 'omarchy.theme', 'omarchy.dnd'} <= CAPABILITIES
    assert {'desktop.monitors', 'desktop.workspaces', 'input.devices', 'omarchy.themes'} <= READ_ONLY
    assert 'notification.history' not in READ_ONLY


def test_monitor_query_is_read_only_and_validated():
    ex = executor('[{"name":"DP-1","width":1920}]')
    result = execute(ex, 'desktop.monitors', 'local', {})
    assert result.ok and json.loads(result.output)[0]['name'] == 'DP-1'
    ex._shell.assert_called_once_with(['hyprctl', '-j', 'monitors'], timeout=6, limit=16000)


def test_display_mode_must_be_one_of_monitor_reported_modes():
    ex = executor('[{"name":"DP-1","width":1920,"height":1080,"scale":1,"availableModes":["1920x1080@60"]}]')
    result = execute(ex, 'display.mode', 'DP-1', {'mode':'3840x2160@60'})
    assert not result.ok and 'not listed' in result.output
    ex._shell.assert_called_once()


def test_theme_changes_are_allowlisted_and_verified():
    ex = executor('Tokyo Night\nCatppuccin', 'Catppuccin', 'theme set', 'Tokyo Night')
    result = execute(ex, 'omarchy.theme', 'Tokyo Night', {})
    assert result.ok and json.loads(result.output)['verified'] is True
    assert ex._shell.call_args_list[2].args[0] == ['omarchy', 'theme', 'set', 'Tokyo Night']

def test_dnd_state_uses_notifications_ipc():
    ex = executor('on')
    result = execute(ex, 'notification.dnd', 'local', {'state': 'on'})
    assert result.ok
    ex._shell.assert_called_once_with(['omarchy-shell', 'notifications', 'setDnd', 'true'], timeout=6, limit=16000)


def test_notification_rejects_newline_injection_before_execution():
    ex = executor()
    result = execute(ex, 'notification.send', 'local', {'summary':'hello\n--exec=sh', 'urgency':'normal'})
    assert not result.ok
    ex._shell.assert_not_called()
def test_theme_change_with_stale_readback_is_not_reported_verified():
    ex = executor('Tokyo Night\nCatppuccin', 'Catppuccin', 'theme set', 'Catppuccin')
    result = execute(ex, 'omarchy.theme', 'Tokyo Night', {})
    assert not result.ok and 'not verified' in result.output


def test_display_power_uses_targeted_dpms():
    ex = executor('[{"name":"DP-1","width":1920,"height":1080}]', '')
    result = execute(ex, 'display.power', 'DP-1', {'state': 'off'})
    assert result.ok
    assert ex._shell.call_args_list[-1].args[0] == ['hyprctl', 'dispatch', 'dpms', 'off', 'DP-1']


def test_disabling_last_active_monitor_is_refused():
    ex = executor('[{"name":"DP-1","disabled":false}]')
    result = execute(ex, 'display.enabled', 'DP-1', {'state': 'off'})
    assert not result.ok and 'last active monitor' in result.output
    assert ex._shell.call_count == 1


def test_dock_changes_visibility_not_position():
    ex = executor('')
    result = execute(ex, 'omarchy.dock', 'hidden', {})
    assert result.ok
    ex._shell.assert_called_once_with(['omarchy', 'dock', 'visibility', 'hidden'], timeout=6, limit=16000)


def test_notification_history_uses_interactive_shell_ipc():
    ex = executor('ok')
    result = execute(ex, 'notification.history', 'local', {})
    assert result.ok
    ex._shell.assert_called_once_with(['omarchy-shell', 'notifications', 'showHistory'], timeout=6, limit=16000)


def test_workspace_titles_and_binding_commands_are_redacted():
    ex = executor('[{"id":1,"lastwindowtitle":"private"}]', '[{"key":"A","arg":"secret command","dispatcher":"exec","description":"safe"}]')
    workspaces = execute(ex, 'desktop.workspaces', 'local', {})
    bindings = execute(ex, 'desktop.bindings', 'local', {})
    assert json.loads(workspaces.output) == [{'id': 1}]
    assert json.loads(bindings.output) == [{'key': 'A', 'description': 'safe'}]


def test_menu_uses_supported_summon_and_close_commands():
    for target, action in [('on', 'summon'), ('off', 'close')]:
        ex = executor('')
        result = execute(ex, 'omarchy.menu', target, {})
        assert result.ok
        ex._shell.assert_called_once_with(['omarchy', 'menu', action], timeout=6, limit=16000)


def test_theme_requires_exact_line_match():
    ex = executor('Tokyo Night\nCatppuccin', 'Catppuccin')
    result = execute(ex, 'omarchy.theme', 'Tokyo', {})
    assert not result.ok and 'not listed' in result.output
    assert ex._shell.call_count == 2
