"""Unit tests for Hyprland Lua shortcut collision helper and native computer CLI."""
from pathlib import Path
from unittest.mock import patch

from control import hypr_shortcuts


def test_preview_detects_lua_and_live_collisions(tmp_path: Path):
    lua = tmp_path / 'minimal.lua'
    lua.write_text('hl.bind("SUPER + Escape", hl.dsp.exec_cmd("cancel"))\n', encoding='utf-8')
    plan = hypr_shortcuts.preview_shortcuts(
        lua,
        candidates=[
            ('SUPER + Escape', 'jarvis-voice emergency-stop'),
            ('ALT + SUPER + J', 'jarvis-voice listen toggle'),
            ('SUPER + ALT + K', 'jarvis-voice standby toggle'),
        ],
        existing_live={'ALT+SUPER+J'},
    )
    assert [c['chord'] for c in plan['conflicts']] == ['SUPER + Escape', 'ALT + SUPER + J']
    assert [f['chord'] for f in plan['free']] == ['SUPER + ALT + K']


def test_apply_shortcuts_writes_only_free_and_checks_errors(tmp_path: Path):
    lua = tmp_path / 'minimal.lua'
    lua.write_text('hl.bind("SUPER + Escape", hl.dsp.exec_cmd("cancel"))\n', encoding='utf-8')
    result = hypr_shortcuts.apply_shortcuts(
        lua,
        candidates=[
            ('SUPER + Escape', 'jarvis-voice emergency-stop'),
            ('SUPER + ALT + J', 'jarvis-voice listen toggle'),
        ],
        existing_live=set(),
        error_checker=lambda: 'no errors',
    )
    assert result['applied'] == 1
    assert result['config_errors'] == 'no errors'
    content = lua.read_text(encoding='utf-8')
    assert 'SUPER + ALT + J' in content
    assert 'emergency-stop' not in content


def test_native_observe_mints_single_use_state_id_without_noca():
    from control.execution_policy import OBSERVATION_STATE, STOP_CONTROLLER
    STOP_CONTROLLER.clear_stop()
    fake_win = {'address': '0xabc', 'pid': 42, 'class': 'foot', 'at': [0, 0], 'size': [800, 600]}
    with patch.object(hypr_shortcuts.wayland_pointer, 'query', return_value=fake_win):
        obs = hypr_shortcuts.native_observe()
    assert obs['backend'] == 'hyprland-native'
    assert obs['address'] == '0xabc'
    assert OBSERVATION_STATE.consume_state_id(str(obs['state_id'])) is True
    assert OBSERVATION_STATE.consume_state_id(str(obs['state_id'])) is False
