"""Shell callers must discover installed Omarchy without changing session settings."""
import os
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from skills import system_control
from skills.skills import DesktopSkills, SkillError
from widgets import backend
from widgets.environment import omarchy_environment


def installation(root):
    (root / 'shell').mkdir(parents=True)
    (root / 'shell/shell.qml').touch()
    (root / 'bin').mkdir()
    command = root / 'bin/omarchy-shell'
    command.touch()
    command.chmod(0o755)
    return command


@pytest.mark.parametrize('inherited', [None, '', '/missing/omarchy'])
def test_missing_omarchy_root_is_discovered_from_installed_command(tmp_path, monkeypatch, inherited):
    root = tmp_path / 'installed'
    command = installation(root)
    env = {'PATH': str(command.parent), 'WAYLAND_DISPLAY': 'wayland-7'}
    if inherited is not None:
        env['OMARCHY_PATH'] = inherited
    result = omarchy_environment(env)
    assert result['OMARCHY_PATH'] == str(root)
    assert result['WAYLAND_DISPLAY'] == 'wayland-7'
    assert env.get('OMARCHY_PATH') == inherited


def test_valid_inherited_omarchy_root_is_preserved(tmp_path):
    root = tmp_path / 'session'
    installation(root)
    linked = tmp_path / 'session-link'
    linked.symlink_to(root, target_is_directory=True)
    env = {'OMARCHY_PATH': str(linked), 'PATH': ''}
    with patch('widgets.environment.shutil.which', side_effect=AssertionError('valid configuration')):
        assert omarchy_environment(env) == env


def test_symlinked_launcher_discovers_its_installation(tmp_path):
    root = tmp_path / 'installed'
    command = installation(root)
    links = tmp_path / 'commands'
    links.mkdir()
    (links / command.name).symlink_to(command)
    assert omarchy_environment({'PATH': str(links)})['OMARCHY_PATH'] == str(root)


def test_absent_installation_does_not_fabricate_a_root():
    with patch('widgets.environment.shutil.which', return_value=None), \
            patch.object(Path, 'is_file', return_value=False):
        assert 'OMARCHY_PATH' not in omarchy_environment({'PATH': ''})


def test_user_installation_is_validated_when_command_is_not_on_path(tmp_path):
    root = tmp_path / '.local/share/omarchy'
    installation(root)
    with patch.object(Path, 'home', return_value=tmp_path), \
            patch('widgets.environment.shutil.which', return_value=None), \
            patch.object(Path, 'is_file', autospec=True,
                         side_effect=lambda path: path in {root / 'shell/shell.qml', root / 'bin/omarchy-shell'}):
        assert omarchy_environment({'PATH': ''})['OMARCHY_PATH'] == str(root)


@pytest.mark.parametrize('caller', ['widget', 'system'])
def test_shared_environment_reaches_desktop_subprocesses(tmp_path, monkeypatch, caller):
    root = tmp_path / 'installed'
    command = installation(root)
    monkeypatch.setenv('PATH', str(command.parent))
    monkeypatch.delenv('OMARCHY_PATH', raising=False)
    if caller == 'system':
        assert system_control._desktop_env()['OMARCHY_PATH'] == str(root)
    else:
        with patch.object(backend.subprocess, 'run',
                             return_value=subprocess.CompletedProcess([], 0, '{"ok":true}', '')) as run:
            assert backend.shell_call('desktop', {'action': 'windows'}) == {'ok': True}
            assert run.call_args.kwargs['env']['OMARCHY_PATH'] == str(root)
            assert run.call_args.args[0] == [str(command), 'jarvis-canvas', 'desktop', '{"action":"windows"}']
            assert 0 < run.call_args.kwargs["timeout"] <= 5
    assert 'OMARCHY_PATH' not in os.environ


@pytest.mark.parametrize("method,payload,args", [
    ("taskEvents", {"events": []}, ["taskEvents", '{"events":[]}']),
    ("manage", {"id": "choice", "action": "move", "x": 0.25, "y": 0.5}, ["move", "choice", "0.25", "0.5"]),
    ("uiStatus", None, ["status"]),
    *((action, None, ["control", action]) for action in (
        "open", "close", "input", "closeInput", "showTasks", "showSystem", "showAudio", "showDevices", "showMedia")),
])
def test_ui_requests_match_canvas_ipc(tmp_path, monkeypatch, method, payload, args):
    command = installation(tmp_path)
    monkeypatch.setenv("PATH", str(command.parent))
    with patch.object(backend.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, '{"ok":true,"mounted":true}', "")) as run:
        assert backend.shell_call(method, payload)["mounted"]
    assert run.call_args.args[0] == [str(command), "jarvis-canvas", *args]


@pytest.mark.parametrize("code,reply", [(1, '{"ok":true}'), (0, "invalid"), (0, '{"ok":false}')])
def test_ui_rejects_unsuccessful_or_malformed_receipts(tmp_path, monkeypatch, code, reply):
    command = installation(tmp_path)
    monkeypatch.setenv("PATH", str(command.parent))
    with patch.object(backend.subprocess, "run", return_value=subprocess.CompletedProcess([], code, reply, "")), \
            pytest.raises(RuntimeError):
        backend.shell_call("open")


@pytest.mark.asyncio
@pytest.mark.parametrize('modifiers', ['ctrl', ['ctrl'], 'super+shift', ['super', 'shift']])
async def test_key_adapter_keeps_modifier_tokens_and_normalizes_key_aliases(modifiers):
    owner = DesktopSkills.__new__(DesktopSkills)
    with patch.object(system_control.shutil, 'which', return_value='/usr/bin/wtype'), \
            patch('skills.ground_truth.ensure_dispatch_focus', new_callable=AsyncMock,
                  return_value=(True, '')) , \
            patch.object(system_control, '_run_command', new_callable=AsyncMock,
                         return_value=(0, '', '')) as run:
        result = await owner._adapter_press_key('enter', modifiers)
    expected = ['ctrl'] if modifiers in ('ctrl', ['ctrl']) else ['logo', 'shift']
    argv = ['/usr/bin/wtype']
    for mod in expected:
        argv += ['-M', mod]
    argv += ['-k', 'Return']
    for mod in reversed(expected):
        argv += ['-m', mod]
    run.assert_awaited_once_with(*argv)
    assert result['modifiers'] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize('modifiers', [['c', 't', 'r', 'l'], ['unknown'], ['ctrl', 3], 3])
async def test_invalid_modifiers_are_rejected_before_focus_or_dispatch(modifiers):
    owner = DesktopSkills.__new__(DesktopSkills)
    with patch.object(system_control.shutil, 'which', return_value='/usr/bin/wtype'), \
            patch.object(system_control, '_focus_window_target', new_callable=AsyncMock) as focus, \
            patch.object(system_control, '_run_command', new_callable=AsyncMock) as run:
        with pytest.raises(SkillError):
            await owner._adapter_press_key('Return', modifiers, target_window='browser')
        focus.assert_not_awaited()
        run.assert_not_awaited()
