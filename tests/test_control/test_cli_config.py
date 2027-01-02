"""Control CLI uses JARVIS settings and rejects invalid calls before dispatch."""
from unittest.mock import Mock

import pytest

from control import __main__ as cli
from control.tools import Result
from tests.budget_fixtures import budget_scope


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    path = directory / 'config.toml'
    path.write_text('tasks_enabled = false\nvision_enabled = false\n')
    return path


def test_disabled_camera_and_tasks_are_not_dispatched(config_file, monkeypatch, capsys):
    executor = Mock()
    monkeypatch.setattr(cli, 'Executor', executor)
    for tool in ('camera_view', 'task_submit'):
        assert cli.main(['call', tool, '{}']) == 1
    executor.assert_not_called()
    assert 'Tool is not enabled' in capsys.readouterr().err


def test_capabilities_run_rejects_restricted_or_missing_before_dispatch(config_file, monkeypatch, capsys):
    executor = Mock()
    monkeypatch.setattr(cli, 'Executor', executor)
    assert cli.main(['capabilities', 'run', 'file.trash_list']) == 1
    assert 'restricted' in capsys.readouterr().err
    monkeypatch.setattr('control.capability_registry._tool_executable_exists', lambda tool: False)
    assert cli.main(['capabilities', 'run', 'window.center', '--target', '0x123']) == 1
    assert 'Missing capability dependencies' in capsys.readouterr().err
    executor.assert_not_called()


def test_non_object_arguments_are_rejected(config_file, monkeypatch, capsys):
    executor = Mock()
    monkeypatch.setattr(cli, 'Executor', executor)
    assert cli.main(['call', 'system_query', '[]']) == 1
    executor.assert_not_called()
    assert 'JSON object' in capsys.readouterr().err


def test_control_settings_and_dry_run_reach_executor(config_file, monkeypatch):
    config_file.write_text('''tasks_enabled = false
vision_enabled = false
[control.tasks]
max_active = 2
''')
    executor = Mock()
    executor.return_value.call.return_value = Result(True, 'synthetic result')
    monkeypatch.setattr(cli, 'Executor', executor)
    assert cli.main(['call', 'launch_app', '{"app":"firefox"}', '--dry-run']) == 0
    config = executor.call_args.args[0]
    assert config.dry_run
    assert config.tasks_max_active == 2
    assert not config.tasks_enabled
    executor.return_value.call.assert_called_once_with('launch_app', {'app': 'firefox'})


def test_vision_command_uses_shared_settings(config_file, monkeypatch, capsys):
    import json
    config_file.write_text('''vision_enabled = true
[control.vision]
model = "synthetic-camera-model"
''')
    client = Mock()
    client.return_value.call.return_value = {'ok': True, 'active': False}
    monkeypatch.setattr('control.vision.VisionClient', client)
    assert cli.main(['vision', 'inspect', 'this', 'connector', '--region', '0', '0', '500', '500']) == 0
    assert client.call_args.args[0].vision_model == 'synthetic-camera-model'
    client.return_value.call.assert_called_once_with('inspect', 'this connector', [0, 0, 500, 500])
    assert json.loads(capsys.readouterr().out)['ok']


def test_task_submit_is_blocked_when_disabled(config_file, monkeypatch, tmp_path):
    submit = Mock()
    monkeypatch.setattr('control.cli.cmd_task', submit)
    assert cli.main(['task', 'submit', str(tmp_path / 'spec.json')]) == 1
    submit.assert_not_called()


def test_task_resume_and_typed_request_use_shared_config(config_file, monkeypatch):
    config_file.write_text('''tasks_enabled = true
[control.tasks]
provider = "responses"
model = "synthetic-worker-model"
nim_model = "synthetic/worker"
''')
    task = Mock(return_value=0)
    say = Mock(return_value=0)
    monkeypatch.setattr('control.cli.cmd_task', task)
    monkeypatch.setattr('control.cli.cmd_say', say)
    assert cli.main(['task', '--dry-run', 'resume', 'synthetic', '--guidance', 'continue checks']) == 0
    args, config = task.call_args.args
    assert args.guidance == 'continue checks' and config.dry_run
    assert config.tasks_model == 'synthetic-worker-model'
    assert config.tasks_provider == 'responses'
    assert config.tasks_nim_model == 'synthetic/worker'
    assert cli.main(['say', '--dry-run', 'open', 'a', 'terminal']) == 0
    args, config = say.call_args.args
    assert args.text == ['open', 'a', 'terminal'] and config.dry_run


def test_doctor_checks_jarvis_settings_without_disclosing_credentials(config_file, tmp_path, monkeypatch, capsys):
    import json

    from control import diagnostics
    fake_home = tmp_path / 'home'
    fake_repo = tmp_path / 'repo'
    fake_home.mkdir()
    fake_repo.mkdir()
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('XDG_STATE_HOME', str(fake_home / '.local/state'))
    monkeypatch.setenv('XDG_DATA_HOME', str(fake_home / '.local/share'))
    monkeypatch.setenv('JARVIS_TEST_ROOT', str(fake_repo))
    config_file.write_text('''api_key_env = "SYNTHETIC_VOICE_KEY"
tasks_enabled = false
vision_enabled = false
''')
    monkeypatch.setenv('SYNTHETIC_VOICE_KEY', 'synthetic-secret-not-for-output')
    monkeypatch.setattr(diagnostics.shutil, 'which', lambda command: '/synthetic/' + command)
    monkeypatch.setattr(diagnostics.importlib.util, 'find_spec', lambda name: object())
    assert cli.main(['doctor', '--check-only', '--json']) == 0
    output = capsys.readouterr().out
    assert 'synthetic-secret-not-for-output' not in output
    report = json.loads(output)
    assert report['checks']['voice credential']['detail'] == 'SYNTHETIC_VOICE_KEY'
    assert not report['tasks_enabled'] and not report['vision_enabled']


def test_doctor_uses_nim_key_without_disclosing_it(config_file, tmp_path, monkeypatch, capsys):
    import json

    from control import diagnostics

    fake_home = tmp_path / 'home'
    fake_repo = tmp_path / 'repo'
    fake_home.mkdir()
    fake_repo.mkdir()
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('XDG_STATE_HOME', str(fake_home / '.local/state'))
    monkeypatch.setenv('XDG_DATA_HOME', str(fake_home / '.local/share'))
    monkeypatch.setenv('JARVIS_TEST_ROOT', str(fake_repo))
    config_file.write_text('''api_key_env = "SYNTHETIC_VOICE_KEY"
tasks_enabled = true
vision_enabled = false
[control.tasks]
provider = "nim"
''')
    monkeypatch.setenv('SYNTHETIC_VOICE_KEY', 'synthetic-voice-key')
    monkeypatch.setenv('NVIDIA_NIM_API_KEY', 'synthetic-nim-secret')
    monkeypatch.setattr(diagnostics.shutil, 'which', lambda command: '/synthetic/' + command)
    monkeypatch.setattr(diagnostics.importlib.util, 'find_spec', lambda name: object())

    cli.main(['doctor', '--check-only', '--json'])
    output = capsys.readouterr().out
    assert 'synthetic-nim-secret' not in output
    report = json.loads(output)
    assert report['checks']['task credential'] == {'ok': True, 'detail': 'NVIDIA_NIM_API_KEY'}
    assert not report['checks']['task model']['ok']


def test_browser_command_cleans_up_prepared_pid_on_success_and_error(config_file, monkeypatch, capsys):
    import os
    import shutil
    import signal
    from unittest.mock import AsyncMock

    from skills import browser_decision, gui_control

    monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/cua-driver' if name == 'cua-driver' else None)
    kills = []
    monkeypatch.setattr(os, 'kill', lambda pid, sig: kills.append((pid, sig)))

    class FakeGui:
        def __init__(self, exe):
            self.browser_open_isolated = AsyncMock(return_value={'prepared_pid': 43210, 'window_id': 99})
            self.browser_bind = AsyncMock(return_value={'target_id': 't1', 'tabs': [{'tab_id': 'tab1'}]})
            self.browser_navigate = AsyncMock(return_value={'status': 'navigated'})

    class FakeLoop:
        def __init__(self, gui):
            pass

        async def run(self, *a):
            return {'status': 'done'}

    monkeypatch.setattr(gui_control, 'GuiControl', FakeGui)
    monkeypatch.setattr(browser_decision, 'BrowserDecisionLoop', FakeLoop)

    assert cli.main(['browser', 'read page', '--url', 'https://example.com']) == 0
    assert kills == [(43210, signal.SIGTERM)]
    capsys.readouterr()

    # Error after browser_open_isolated still cleans up, and ProcessLookupError is ignored
    kills.clear()

    class FailingGui(FakeGui):
        def __init__(self, exe):
            super().__init__(exe)
            self.browser_bind = AsyncMock(side_effect=gui_control.GuiControlError('bind failed'))

    def kill_gone(pid, sig):
        kills.append((pid, sig))
        raise ProcessLookupError('no such process')

    monkeypatch.setattr(gui_control, 'GuiControl', FailingGui)
    monkeypatch.setattr(os, 'kill', kill_gone)

    assert cli.main(['browser', 'read page', '--url', 'https://example.com']) == 1
    assert kills == [(43210, signal.SIGTERM)]
    assert 'bind failed' in capsys.readouterr().err


def test_control_cli_build_parser_returns_parser_with_log_and_framework():
    from control import cli as control_cli

    parser = control_cli.build_parser()
    assert parser is not None
    log_args = parser.parse_args(['log', '-n', '5'])
    assert log_args.command == 'log'
    assert log_args.lines == 5
    fw_args = parser.parse_args(['framework', 'list'])
    assert fw_args.command == 'framework'
    assert fw_args.framework_action == 'list'


@pytest.mark.parametrize('text,expected', [
    ('Run in terminal: printf "yes"', 'run in terminal: printf "yes"'),
    ('Run pwd in the terminal', 'run in terminal: pwd'),
    ('Please type "Hello World"', "type 'Hello World'"),
    ('Open a terminal', 'omarchy launch terminal'),
    ('Set volume to 35 percent', 'volume_set'),
    ('Switch to workspace three', 'workspace_switch'),
])
def test_exact_say_actions_do_not_need_a_cloud_round_trip(config_file, monkeypatch, capsys, text, expected):
    from control import planner
    monkeypatch.setattr(planner, '_system_prompt', lambda *_: pytest.fail('unexpected discovery'))
    monkeypatch.setattr(planner, '_chat', lambda *_: pytest.fail('unexpected model request'))
    assert cli.main(['say', '--dry-run', text]) == 0
    output = capsys.readouterr().out
    assert '[dry-run]' in output and expected in output


def test_power_requests_are_local_and_hold_for_receipt_confirmation(config_file, monkeypatch, capsys):
    from control import planner
    monkeypatch.setattr(planner, '_system_prompt', lambda *_: pytest.fail('unexpected discovery'))
    monkeypatch.setattr(planner, '_chat', lambda *_: pytest.fail('unexpected model request'))
    assert cli.main(['say', 'reboot my laptop']) == 0
    output = capsys.readouterr().out
    assert 'waiting confirm to run' in output
    assert 'restart system' in output


def test_local_terminal_requests_retain_gates_and_never_replay(config_file, monkeypatch, capsys):
    from control import planner
    send = Mock(return_value=Result(False, 'Window not available'))
    monkeypatch.setattr(cli.Executor, '_tool_run_in_terminal', send)
    monkeypatch.setattr(cli.Executor, '_foreground_terminal', lambda _: (('0x1', 42, '%1'), ''))
    monkeypatch.setattr(planner, '_chat', lambda *_: pytest.fail('unexpected retry'))
    assert cli.main(['say', 'Run in terminal: sudo whoami']) == 1
    assert 'refused' in capsys.readouterr().out
    assert cli.main(['say', '--no-confirm', 'Run in terminal: echo reboot']) == 0
    assert 'confirm to run' in capsys.readouterr().out
    send.assert_not_called()
    assert cli.main(['say', 'Run in terminal: pwd']) == 1
    assert 'Window not available' in capsys.readouterr().out
    send.assert_called_once_with(command='pwd')


@pytest.mark.parametrize('request_text', [
    'Do not run in terminal: pwd', 'Explain how to open a terminal',
    'Run a build in the terminal', 'Run in terminal: pwd\nwhoami',
    'Type "hello" and press enter', 'Open a browser and navigate to my bank',
])
def test_ambiguous_requests_still_use_planner(monkeypatch, request_text):
    from control import Config, Executor, planner
    config = Config()
    monkeypatch.setenv(config.api_key_env, 'test-only')
    monkeypatch.setattr(planner, '_system_prompt', lambda _: '')
    chat = Mock(return_value={'choices': [{'message': {'content': 'Clarification needed.'}}]})
    monkeypatch.setattr(planner, '_chat', chat)
    executor = Executor(config)
    executor.call = Mock(side_effect=AssertionError('unrequested action'))
    turn = planner.Planner(config, executor).think(request_text)
    assert turn.reply == 'Clarification needed.' and not turn.actions
    executor.call.assert_not_called()


@pytest.mark.parametrize('response', [TimeoutError(), {'choices': []}, {'choices': [{'message': {}}]}])
def test_unresponsive_provider_is_not_success_or_missing_credentials(monkeypatch, response):
    from control import Config, Executor, planner
    config = Config()
    monkeypatch.setenv(config.api_key_env, 'test-only')
    monkeypatch.setattr(planner, '_system_prompt', lambda _: '')
    if isinstance(response, Exception):
        monkeypatch.setattr(planner.httpx, 'post', Mock(side_effect=response))
    else:
        monkeypatch.setattr(planner, '_chat', Mock(return_value=response))
    with budget_scope(('openai', config.planner_model)):
        turn = planner.Planner(config, Executor(config)).think('Explain the weather')
    if isinstance(response, Exception):
        planner.httpx.post.assert_called_once()
        assert 'timed out' in turn.error
    assert turn.error and 'unavailable' in turn.reply


def test_time_query_default_and_explicit_zone(monkeypatch):
    from control.config import Config
    from control.tools import Executor
    monkeypatch.setenv('OWNER_TIMEZONE', 'Pacific/Auckland')
    executor = Executor(Config())
    assert 'Pacific/Auckland' in executor.call('system_query', {'topic': 'time'}).output
    result = executor.call('system_query', {'topic': 'time', 'time_zone': 'America/New_York'})
    assert result.ok and 'America/New_York' in result.output
    assert not executor.call('system_query', {'topic': 'time', 'time_zone': 'Mars/Space'}).ok
