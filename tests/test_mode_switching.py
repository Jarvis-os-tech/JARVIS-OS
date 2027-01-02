import os
import subprocess
from unittest.mock import patch

import pytest

import scripts.jarvis_mode as jm


@pytest.fixture
def mode_paths(tmp_path, monkeypatch):
    for name, path in {
        'TEST_ROOT': tmp_path / 'JARVIS OS',
        'PRODUCTION_ROOT': tmp_path / 'runtime/current',
        'DROPIN': tmp_path / 'voice.d/mode.conf',
        'SHARE_VOICE': tmp_path / 'share/jarvis-voice',
        'BIN_DIR': tmp_path / 'bin',
        'LOCK_FILE': tmp_path / 'mode.lock',
    }.items():
        monkeypatch.setattr(jm, name, path)
    for root in (jm.TEST_ROOT, jm.PRODUCTION_ROOT):
        (root / 'bin').mkdir(parents=True)
        for command in ('jarvis-voice', 'jarvis', 'jarvis-memory'):
            (root / 'bin' / command).touch()
        (root / 'voice_layer').mkdir()
    for python in (jm.TEST_ROOT / '.venv/bin/python', jm.PRODUCTION_ROOT.parent / 'venv/bin/python'):
        python.parent.mkdir(parents=True)
        python.touch()
    return tmp_path


def test_installed_release_uses_real_workspace(monkeypatch, tmp_path):
    monkeypatch.delenv('JARVIS_INSTALL_HOME', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('JARVIS_TEST_ROOT', raising=False)
    assert jm.get_test_root() == tmp_path / 'JARVIS-OS'


def test_workspace_override_is_resolved(monkeypatch, tmp_path):
    monkeypatch.setenv('JARVIS_TEST_ROOT', str(tmp_path / 'workspace/../custom'))
    assert jm.get_test_root() == tmp_path / 'custom'


def test_production_root_respects_data_home(monkeypatch, tmp_path):
    monkeypatch.delenv('JARVIS_INSTALL_HOME', raising=False)
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    assert jm.get_production_root() == tmp_path / 'jarvis-runtime/current'


def test_production_root_handles_empty_xdg_data_home(monkeypatch, tmp_path):
    monkeypatch.delenv('JARVIS_INSTALL_HOME', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_DATA_HOME', '')
    assert jm.get_production_root() == tmp_path / '.local/share/jarvis-runtime/current'


@pytest.mark.parametrize('mode', ['status', 'test'])
def test_cli_returns_zero_on_success(mode_paths, mode, capsys):
    with patch.object(jm, '_service_state', return_value={'ActiveState': 'inactive'}):
        assert jm.main([mode, '--no-restart']) == 0
    assert capsys.readouterr().out


def test_switch_roundtrip(mode_paths):
    with patch.object(jm, 'restart_services'), patch.object(jm, 'verify_mode', return_value=True) as verify:
        assert jm.switch_mode('test')['status'] == 'success'
        assert f'WorkingDirectory={jm.TEST_ROOT}\n' in jm.DROPIN.read_text()
        assert f'Environment="PYTHONPATH={jm.TEST_ROOT}"' in jm.DROPIN.read_text()
        assert jm.SHARE_VOICE.resolve() == jm.TEST_ROOT
        verify.assert_called_with(jm.TEST_ROOT)
        assert jm.switch_mode('prod')['status'] == 'success'
        assert not jm.DROPIN.exists()
        assert jm.SHARE_VOICE.resolve() == jm.PRODUCTION_ROOT
        verify.assert_called_with(jm.PRODUCTION_ROOT)


def test_failed_switch_restores_files_and_links(mode_paths):
    jm.DROPIN.parent.mkdir()
    jm.DROPIN.write_text('old voice')
    jm._update_symlinks(jm.PRODUCTION_ROOT)
    with patch.object(jm, 'restart_services'), patch.object(jm, 'verify_mode', return_value=False), pytest.raises(RuntimeError, match='original configuration restored'):
        jm.switch_mode('test')
    assert jm.DROPIN.read_text() == 'old voice'
    assert (jm.BIN_DIR / 'jarvis-memory').resolve() == jm.PRODUCTION_ROOT / 'bin/jarvis-memory'


def test_restart_timeout_is_not_success(mode_paths):
    with patch.object(jm, 'restart_services', side_effect=[subprocess.TimeoutExpired('restart', 30), True]), pytest.raises(RuntimeError, match='original configuration restored'):
        jm.switch_mode('test')
    assert not jm.DROPIN.exists()
    assert not jm.SHARE_VOICE.is_symlink()


def test_live_status_overrides_requested_configuration(mode_paths):
    jm.DROPIN.parent.mkdir()
    jm.DROPIN.write_text('test configured')
    with patch.object(jm, '_service_state', return_value={'ActiveState': 'active', 'MainPID': str(os.getpid())}), \
         patch.object(jm, '_running_at', side_effect=[False, True]):
        assert jm.current_mode()['mode'] == 'production'


def test_running_at_rejects_wrong_process_cwd(mode_paths):
    state = {'ActiveState': 'active', 'MainPID': str(os.getpid()), 'WorkingDirectory': str(jm.TEST_ROOT)}
    assert not jm._running_at(state, jm.TEST_ROOT)


def test_schedule_runs_outside_voice_service(mode_paths):
    with patch.object(jm.subprocess, 'run') as run:
        assert jm.schedule_mode_switch('dev')['target_mode'] == 'test'
    command = run.call_args.args[0]
    assert command[:3] == ['systemd-run', '--user', '--collect']
    assert '--delay' in command


def test_incomplete_target_fails_before_writing(mode_paths):
    (jm.TEST_ROOT / '.venv/bin/python').unlink()
    with pytest.raises(RuntimeError, match='incomplete'):
        jm.switch_mode('test')
    assert not jm.DROPIN.exists()


def test_regular_file_is_preserved(mode_paths):
    jm.BIN_DIR.mkdir()
    (jm.BIN_DIR / 'jarvis').write_text('do not delete')
    with pytest.raises(RuntimeError, match='regular path'):
        jm.switch_mode('test')
    assert (jm.BIN_DIR / 'jarvis').read_text() == 'do not delete'


def test_voice_control_tool_schedules_switch(mode_paths):
    from control.config import Config
    from control.tools import Executor
    with patch.object(jm, 'schedule_mode_switch', return_value={'message': 'Switch scheduled'}) as schedule:
        result = Executor(Config()).call('switch_jarvis_mode', {'mode': 'test'})
    assert result.ok
    schedule.assert_called_once_with('test')


def test_mode_sync_uses_starting_phase_by_default(mode_paths):
    assert jm.MODES['production'][0] == 'starting-phase'
    assert jm.MODES['test'][0] == 'starting-phase'
    (jm.TEST_ROOT / '.git').mkdir()
    with patch.object(jm.subprocess, 'run',
                      return_value=subprocess.CompletedProcess([], 0, stdout='up to date', stderr='')) as run:
        result = jm.sync_branch(jm.TEST_ROOT, jm.MODES['test'][0])
    assert result['branch'] == 'starting-phase'
    assert run.call_args.args[0][-2:] == ['origin', 'starting-phase']


def test_explicit_restart_clears_start_limit():
    with patch.object(jm.subprocess, 'run') as run:
        jm.restart_services()
    commands = [call.args[0] for call in run.call_args_list]
    assert commands[1] == ['systemctl', '--user', 'reset-failed', *jm.SERVICES]
    assert commands[2] == ['systemctl', '--user', 'restart', *jm.SERVICES]


def test_switch_production_accepts_release_dot_venv(mode_paths):
    (jm.PRODUCTION_ROOT.parent / 'venv/bin/python').unlink()
    rel_py = jm.PRODUCTION_ROOT / '.venv/bin/python'
    rel_py.parent.mkdir(parents=True, exist_ok=True)
    rel_py.touch()
    result = jm.switch_mode('production', restart=False)
    assert result['status'] == 'configured'
    assert result['mode'] == 'production'
    assert jm.SHARE_VOICE.resolve() == jm.PRODUCTION_ROOT
