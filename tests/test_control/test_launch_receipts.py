import json
from unittest.mock import Mock

import pytest

from control.config import Config
from control.outcomes import classify_result
from control.tools import Executor, Result


@pytest.fixture
def executor(tmp_path, monkeypatch):
    entry = tmp_path / 'fixture.desktop'
    entry.write_text('[Desktop Entry]\nType=Application\nName=Fixture\nStartupWMClass=FixtureUI\n')
    monkeypatch.setattr('control.discovery.desktop_paths', lambda: {'fixture': entry})
    monkeypatch.setattr('control.tools.shutil.which', lambda name: name)
    clock = Mock()
    clock.monotonic.side_effect = [0, 1, 4]
    monkeypatch.setattr('control.tools.time', clock)
    executor = Executor(Config())
    monkeypatch.setattr(executor, '_shell', Mock(return_value=Result(True, '')))
    monkeypatch.setattr(executor, '_dispatch_lua', Mock(return_value=Result(False, 'focus unavailable')))
    return executor


@pytest.mark.parametrize('clients', [
    pytest.param([{'class': 'fixture-helper', 'address': '0x12'}], id='unrelated-window'),
    pytest.param([], id='empty-desktop'),
])
def test_launch_timeout_does_not_verify_an_unrelated_window(executor, clients):
    executor._shell.side_effect = [Result(True, ''), Result(True, '[]'), Result(True, json.dumps(clients))]
    result = executor.call('launch_app', {'app': 'fixture'})
    receipt = json.loads(result.output)
    assert receipt['app'] == 'fixture'
    assert receipt['status'] == 'dispatched_unverified'
    assert 'no matching window' in receipt['message'].lower()
    assert receipt['dispatched'] is True and receipt['verified'] is False
    assert classify_result(result.as_tool_result()).status == 'unverified'
    executor._dispatch_lua.assert_not_called()


@pytest.mark.parametrize('identity', [{'class': 'Fixture'}, {'initialClass': 'fixtureui'}])
def test_launch_verifies_a_delayed_window_without_claiming_focus(executor, identity):
    window = {'address': '0x34', 'pid': 42, **identity}
    executor._shell.side_effect = [Result(True, ''), Result(True, '[]'), Result(True, json.dumps([window]))]
    result = executor.call('launch_app', {'app': 'fixture'})
    receipt = json.loads(result.output)
    assert receipt['verified'] is True and receipt['windows'][0]['address'] == '0x34'
    assert 'focused' not in receipt['message'].lower()
    assert classify_result(result.as_tool_result()).completed


@pytest.mark.parametrize('args', [{'app': 'browser', 'url': 'https://example.org'}, {'app': 'terminal'}])
def test_launch_handoff_is_not_opening_evidence(executor, args):
    result = executor.call('launch_app', args)
    receipt = json.loads(result.output)
    assert receipt['status'] == 'dispatched_unverified'
    assert not receipt['message'].lower().startswith(('opened', 'launched'))
    assert receipt['dispatched'] is True and receipt['verified'] is False
    assert classify_result(result.as_tool_result()).status == 'unverified'


@pytest.mark.parametrize('app, launcher', [
    ('https://example.org', 'xdg-open'),
    ('fixture', 'uwsm-app'),
    ('fixture --new', 'fixture'),
    ('terminal', 'omarchy'),
    ('terminal', 'foot'),
])
def test_launch_error_is_not_a_dispatch_receipt(executor, monkeypatch, app, launcher):
    executor.config.allow_shell = True
    monkeypatch.setattr('control.tools.shutil.which', lambda name: name if name == launcher else None)
    executor._shell.return_value = Result(False, 'launcher refused request')
    result = executor.call('launch_app', {'app': app})
    assert not result.ok and result.output == 'launcher refused request'
    assert classify_result(result.as_tool_result()).status == 'failed'
    executor._dispatch_lua.assert_not_called()


def test_command_launch_requires_permission_and_does_not_prove_a_window(executor):
    args = {'app': 'fixture --new'}
    assert not executor.call('launch_app', args).ok
    executor._shell.assert_not_called()

    executor.config.allow_shell = True
    result = executor.call('launch_app', args)
    assert classify_result(result.as_tool_result()).status == 'unverified'


def test_browser_uses_installed_default_without_overriding_explicit_app(executor, monkeypatch):
    from control.tools import resolve_app_name
    monkeypatch.setattr('control.discovery.subprocess.check_output', lambda *a, **kw: 'fixture.desktop\n')
    assert resolve_app_name('browser') == ('fixture', '', '')
    assert resolve_app_name('chrome') == ('google-chrome', '', '')


def test_invalid_default_browser_is_not_a_command(monkeypatch):
    from control.discovery import default_desktop_id
    monkeypatch.setattr('control.discovery.subprocess.check_output', lambda *a, **kw: 'firefox --argument.desktop')
    assert not default_desktop_id('x-scheme-handler/https')
