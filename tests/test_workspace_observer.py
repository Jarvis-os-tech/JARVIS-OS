import json
import multiprocessing
import os
import select
import socket
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from kernel import workspace_observer as observer

WINDOW = b'{"address":"0x1","pid":12,"class":"foot","workspace":{"id":1}}'


def test_pause_never_samples_contents():
    with patch.object(observer, 'bounded') as run:
        result = observer.snapshot(True)
    run.assert_not_called()
    assert result['paused']
    assert 'text' not in result['selection']


@pytest.mark.parametrize('answer,status', [(None, 'lock_unknown'), (b'true', 'locked'), (b'garbage', 'lock_unknown')])
def test_unknown_lock_fails_closed(answer, status):
    with patch.object(observer, 'bounded', return_value=answer) as run:
        result = observer.snapshot()
    assert result['locked']
    assert result['status'] == status
    assert run.call_count == 1
    assert 'text' not in result['terminal']


def test_focus_change_discards_selection():
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, b'private selection', None, b'{}', b'false',
    ]), patch.object(observer, 'process', return_value=(1, 'window-start')):
        result = observer.snapshot()
    assert result['status'] == 'unavailable'
    assert 'text' not in result['selection']


def test_lock_change_discards_selection():
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, b'private selection', None, WINDOW, b'true',
    ]), patch.object(observer, 'process', return_value=(1, 'window-start')):
        result = observer.snapshot()
    assert result['locked']
    assert 'text' not in result['selection']


def test_tmux_success_and_active_shell_metadata():
    commands = {50: {'identity': 'start', 'pane_id': '%3', 'command': 'make',
                         'lifecycle': 'completed', 'exit_status': 2}}
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, b'selected', b'20\t%3\n', b'build failed', b'20\t%3\n', WINDOW, b'false',
    ]), patch.object(observer, 'descendant', return_value=True), \
            patch.object(observer, 'process', return_value=(12, 'start')), \
            patch.object(observer.os, 'readlink', return_value='/work/project'):
        result = observer.snapshot(commands=commands)
    assert result['selection']['text'] == 'selected'
    assert result['terminal'] == {'status': 'available', 'pane_id': '%3', 'text': 'build failed',
                                      'command': 'make', 'exit_status': 2, 'command_status': 'completed',
                                      'shell_pid': 50, 'shell_identity': 'start', 'cwd': '/work/project', 'recent_commands': []}
    assert result['workspace'] == 1
    assert result['active_window'] == dict(address='0x1', pid=12, identity='start', **{'class': 'foot'})


def test_non_utf8_working_directory_preserves_shell_observation():
    commands = {50: {'identity': 'start', 'pane_id': '', 'command': 'make',
                     'lifecycle': 'completed', 'exit_status': 0}}
    with patch.object(observer, 'bounded', side_effect=[b'false', WINDOW, None, None, WINDOW, b'false']), \
            patch.object(observer, 'descendant', return_value=True), \
            patch.object(observer, 'process', return_value=(12, 'start')), \
            patch.object(observer.os, 'readlink', return_value=os.fsdecode(b'/work/\xff')):
        result = observer.snapshot(commands=commands)
    assert result['terminal']['cwd'] is None
    assert result['terminal']['command'] == 'make'


def test_nested_shells_keep_only_verified_pane_output():
    shells = {pid: {'identity': 'start', 'pane_id': '%3', 'command': 'private',
                    'lifecycle': 'completed', 'exit_status': 1, 'recent_commands': [{'command': 'private'}]}
              for pid in (30, 31)}
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, None, b'20\t%3\n', b'build failed', b'20\t%3\n', WINDOW, b'false',
    ]), patch.object(observer, 'descendant', return_value=True), \
            patch.object(observer, 'process', return_value=(12, 'start')):
        result = observer.snapshot(commands=shells)
    assert result['terminal'] == {'status': 'available', 'pane_id': '%3', 'text': 'build failed'}


@pytest.mark.parametrize('change', ['lock', 'focus'])
@pytest.mark.parametrize('capture', [True, False])
def test_desktop_change_during_final_pane_lookup(tmp_path, monkeypatch, change, capture):
    probes = 0

    def run(argv, *args):
        nonlocal probes
        if argv[:2] == ['tmux', 'list-clients']:
            probes += 1
            return b'20\t%3\n'
        if argv[0] == 'omarchy-shell':
            return b'true' if probes >= 2 and change == 'lock' else b'false'
        if argv[0] == 'hyprctl':
            return WINDOW.replace(b'0x1', b'0x2') if probes >= 2 and change == 'focus' else WINDOW
        return b'private'

    monkeypatch.setattr(observer, 'awareness_root', lambda: tmp_path)
    monkeypatch.setattr(observer, 'bounded', run)
    monkeypatch.setattr(observer, 'descendant', lambda *args: True)
    monkeypatch.setattr(observer, 'process', lambda pid: (1, 'start'))
    if capture:
        result = observer.snapshot()
        assert result['status'] == ('locked' if change == 'lock' else 'unavailable')
        assert 'private' not in json.dumps(result)
    else:
        data = observer.empty('available')
        data['active_window'] = {'address': '0x1', 'pid': 12, 'identity': 'start'}
        data['terminal'] = {'status': 'available', 'pane_id': '%3', 'text': 'private'}
        monkeypatch.setattr(observer, 'read_snapshot', lambda source: {'data': data})
        assert observer.current_workspace() == {}


@pytest.mark.parametrize('clients', [b'20\t%3\n21\t%4\n', None])
def test_multiple_attached_clients_cannot_identify_the_active_pane(clients):
    shells = {pid: {'identity': 'start', 'pane_id': '', 'command': 'private',
                    'lifecycle': 'completed', 'exit_status': 0} for pid in (30, 31)}
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, None, clients, WINDOW, b'false',
    ]), patch.object(observer, 'descendant', return_value=True), \
            patch.object(observer, 'process', return_value=(12, 'start')):
        result = observer.snapshot(commands=shells)
        if clients:
            assert result['status'] == 'unavailable'
    assert result['terminal'] == {'status': 'unavailable'}


def test_pane_change_discards_output():
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, None, b'20\t%3\n', b'private', b'20\t%4\n',
    ]), patch.object(observer, 'descendant', return_value=True), \
            patch.object(observer, 'process', return_value=(12, 'start')):
        result = observer.snapshot()
    assert result['status'] == 'unavailable'
    assert 'private' not in json.dumps(result)


def test_non_tmux_metadata_does_not_claim_output():
    commands = {50: {'identity': 'start', 'pane_id': '', 'command': 'false',
                         'lifecycle': 'completed', 'exit_status': 1}}
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, None, None, WINDOW, b'false',
    ]), patch.object(observer, 'descendant', return_value=True), \
            patch.object(observer, 'process', return_value=(12, 'start')), \
            patch.object(observer.os, 'readlink', return_value='/work/normal-terminal'):
        result = observer.snapshot(commands=commands)
    assert result['terminal']['status'] == 'metadata_only'
    assert result['status'] == 'available'
    assert result['terminal']['shell_pid'] == 50
    assert result['terminal']['cwd'] == '/work/normal-terminal'
    assert result['terminal']['output_status'] == 'unavailable'
    assert result['terminal']['exit_status'] == 1
    assert 'text' not in result['terminal']


def test_command_events_bind_peer_shell_and_pane():
    commands = {}
    start = {'shell_pid': 50, 'pane_id': '%3', 'lifecycle': 'start', 'command': 'make'}
    with patch.object(observer, 'process', side_effect=lambda pid: (50, 'peer') if pid == 51 else (12, 'shell')), \
            patch.object(observer, 'bounded', return_value=b'50'), \
            patch.object(observer, 'descendant', return_value=True):
        assert observer.accept_event(start, 51, commands)
        assert observer.accept_event(dict(start, lifecycle='completed', exit_status=7), 51, commands)
        assert commands[50]['exit_status'] == 7
        assert not observer.accept_event(dict(start, lifecycle='completed', exit_status=0), 51, commands)
        assert commands[50]['exit_status'] == 7
        assert not observer.accept_event(dict(start, command='make secret'), 51, commands)
        assert not observer.accept_event(dict(start, shell_pid=70), 51, commands)
        assert not observer.accept_event(dict(start, lifecycle='completed', exit_status=999), 51, commands)
    with patch.object(observer, 'process', return_value=(50, 'peer')), \
            patch.object(observer, 'bounded', return_value=b'60'), \
            patch.object(observer, 'descendant', return_value=False):
        assert not observer.accept_event(start, 51, commands)


def test_non_tmux_lifecycle_history_is_bounded_and_window_specific():
    commands = {}
    with patch.object(observer, 'process', side_effect=lambda pid: (50, 'peer') if pid == 51 else (12, 'shell')):
        assert observer.accept_event({'shell_pid': 50, 'pane_id': '', 'lifecycle': 'ready'}, 51, commands)
        for index in range(14):
            assert observer.accept_event({'shell_pid': 50, 'pane_id': '', 'lifecycle': 'start', 'command': f'command{index}'}, 51, commands)
            assert observer.accept_event({'shell_pid': 50, 'pane_id': '', 'lifecycle': 'completed', 'exit_status': index}, 51, commands)
    assert len(commands[50]['recent_commands']) == 10
    assert commands[50]['recent_commands'][0]['command'] == 'command4'
    assert commands[50]['recent_commands'][-1]['exit_status'] == 13
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, None, None, WINDOW, b'false',
    ]), patch.object(observer, 'descendant', return_value=False), \
            patch.object(observer, 'process', return_value=(12, 'shell')):
        result = observer.snapshot(commands=commands)
    assert 'command' not in result['terminal']
    assert 'cwd' not in result['terminal']


def test_normal_terminal_uses_real_process_ancestry_and_current_directory():
    pid = os.getpid()
    identity = observer.process(pid)[1]
    window = json.dumps(dict(address='0xabc', pid=os.getppid(), workspace={'id': 2}, **{'class': 'foot'})).encode()
    commands = {pid: {'identity': identity, 'pane_id': '', 'command': 'pwd', 'lifecycle': 'completed',
                          'exit_status': 0, 'recent_commands': [{'command': 'pwd', 'exit_status': 0}]}}
    with patch.object(observer, 'bounded', side_effect=[b'false', window, None, None, window, b'false']):
        result = observer.snapshot(commands=commands)
    assert result['terminal']['status'] == 'metadata_only'
    assert result['terminal']['cwd'] == os.getcwd()
    assert result['terminal']['shell_pid'] == pid
    assert result['terminal']['command'] == 'pwd'
    assert result['terminal']['recent_commands'] == [{'command': 'pwd', 'exit_status': 0}]
    assert 'text' not in result['terminal']


def test_process_reuse_during_capture_discards_content():
    with patch.object(observer, 'bounded', side_effect=[
        b'false', WINDOW, b'private selection', None, WINDOW, b'false',
    ]), patch.object(observer, 'process', side_effect=[(1, 'old-start'), (1, 'new-start')]):
        result = observer.snapshot()
    assert result['status'] == 'unavailable'
    assert 'text' not in result['selection']


def test_legacy_capture_without_process_identity_cannot_be_shared():
    with patch.object(observer, 'bounded') as run:
        assert not observer.context_current({'active_window': {'address': '0x1', 'pid': 12}})
    run.assert_not_called()


def test_subprocess_is_bounded_and_reaped():
    assert observer.bounded([sys.executable, '-c', 'import os; os.write(1,b\"x\"*1000000)'], 4096) == b'x' * 4096
    started = time.monotonic()
    assert observer.bounded([sys.executable, '-c', 'import time; time.sleep(10)'], timeout=.05) is None
    assert time.monotonic() - started < 1


def test_private_socket_rejects_world_accessible_and_symlink(tmp_path):
    path = tmp_path / 'socket'
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        path.chmod(0o666)
        with pytest.raises(PermissionError):
            observer.safe_socket(path)
        path.chmod(0o600)
        observer.safe_socket(path)
        link = tmp_path / 'link'
        link.symlink_to(path)
        with pytest.raises(PermissionError):
            observer.safe_socket(link)


def test_control_remains_responsive_during_sampling(tmp_path, monkeypatch):
    def slow_sample(*args):
        time.sleep(.6)
        data = observer.empty('available')
        data['selection'] = {'status': 'available', 'text': 'private', 'characters': 7}
        return data
    monkeypatch.setattr(observer, 'awareness_root', lambda: tmp_path)
    monkeypatch.setattr(observer, 'snapshot', slow_sample)
    monkeypatch.setattr(observer, 'write_snapshot',
                        lambda source, data: (tmp_path / 'saved').write_text(json.dumps(data)))
    child = multiprocessing.get_context('fork').Process(target=observer.serve)
    child.start()
    try:
        deadline = time.monotonic() + 2
        while not (tmp_path / 'workspace.sock').exists() and time.monotonic() < deadline:
            time.sleep(.01)
        started = time.monotonic()
        assert observer.request({'action': 'pause'})['paused']
        assert time.monotonic() - started < .2
        assert 'private' not in (tmp_path / 'saved').read_text()
        time.sleep(.7)
        assert observer.request({'action': 'status'})['paused']
        assert 'private' not in (tmp_path / 'saved').read_text()
        assert not observer.request({'action': 'resume'})['paused']
        assert not observer.request({'action': 'status'})['paused']
        with socket.socket(socket.AF_UNIX) as invalid:
            invalid.settimeout(.2)
            invalid.connect(str(tmp_path / 'workspace.sock'))
            invalid.sendall(b'[]\n')
            assert invalid.recv(1024) == b''
        assert not observer.request({'action': 'status'})['paused']
    finally:
        child.terminate()
        child.join(2)
    assert 'private' not in (tmp_path / 'saved').read_text()


def test_pause_marker_rejects_symlink_and_permissions(tmp_path):
    target = tmp_path / 'target'
    target.write_text('unchanged')
    marker = tmp_path / 'paused'
    marker.symlink_to(target)
    with pytest.raises(PermissionError):
        observer.paused_marker(marker, create=True)
    assert target.read_text() == 'unchanged'
    marker.unlink()
    assert observer.paused_marker(marker, create=True)
    marker.chmod(0o666)
    with pytest.raises(PermissionError):
        observer.paused_marker(marker)


def test_interactive_shell_lifecycle_preserves_prompt_status(tmp_path):
    import pty
    hook = Path(__file__).resolve().parents[1] / 'scripts' / 'jarvis-shell-awareness.bash'
    log = tmp_path / 'events'
    master, slave = pty.openpty()
    env = dict(os.environ, JARVIS_AWARENESS_PYTHON=sys.executable, PS1='AWARENESS> ',
               TERM='dumb', HISTFILE='/dev/null')
    shell = subprocess.Popen(['bash', '--noprofile', '--norc', '-i'],
                             stdin=slave, stdout=slave, stderr=slave, env=env)
    os.close(slave)
    def prompt():
        output = bytearray()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if select.select([master], [], [], .1)[0]:
                output.extend(os.read(master, 8192))
                if output.endswith(b'AWARENESS> '):
                    return bytes(output)
        raise AssertionError(bytes(output))
    def send(line):
        os.write(master, line.encode() + b'\n')
        return prompt()
    try:
        prompt()
        send("PROMPT_COMMAND='printf \"USER_STATUS:%s\\\\n\" \"$?\"'")
        send(f'source {str(hook)!r} "$(trap -p DEBUG)"')
        send(f'_jarvis_awareness_emit() {{ printf "%s:%s\\n" "$1" "$2" >> {str(log)!r}; }}')
        output = send('false')
        assert b'USER_STATUS:1' in output
        assert log.read_text().splitlines() == ['start:false', 'completed:1']
        send('TEMP_VALUE=/private/not_a_command')
        assert log.read_text().splitlines() == ['start:false', 'completed:1']
        folder = tmp_path / 'build=debug'
        folder.mkdir()
        (folder / 'run').symlink_to('/usr/bin/true')
        send(str(folder / 'run'))
        assert log.read_text().splitlines()[-2:] == ['start:run', 'completed:0']
        output = send('printf "%s\\n" hello')
        assert b'USER_STATUS:0' in output
        assert log.read_text().splitlines()[-2:] == ['start:printf', 'completed:0']
    finally:
        shell.kill()
        shell.wait(timeout=2)
        os.close(master)


def test_existing_debug_trap_and_prompt_are_untouched():
    hook = Path(__file__).resolve().parents[1] / 'scripts' / 'jarvis-shell-awareness.bash'
    script = f'''trap ':' DEBUG
PROMPT_COMMAND=': original'
before=$(trap -p DEBUG)
source {str(hook)!r}
[[ $(trap -p DEBUG) == "$before" && $PROMPT_COMMAND == ': original' ]]
'''
    result = subprocess.run(['bash', '--noprofile', '--norc', '-ic', script],
                            check=False,
                            env=dict(os.environ, JARVIS_AWARENESS_PYTHON=sys.executable),
                            capture_output=True, timeout=2)
    assert result.returncode == 0


def test_preexec_framework_preserves_existing_callbacks():
    hook = Path(__file__).resolve().parents[1] / 'scripts' / 'jarvis-shell-awareness.bash'
    script = f'''preexec_functions=(existing_preexec)
precmd_functions=(existing_precmd)
trap ':' DEBUG
before=$(trap -p DEBUG)
source {str(hook)!r}
[[ ${{preexec_functions[0]}} == existing_preexec &&
   ${{preexec_functions[1]}} == _jarvis_awareness_start &&
   ${{precmd_functions[0]}} == _jarvis_awareness_prompt &&
   ${{precmd_functions[1]}} == existing_precmd &&
   $(trap -p DEBUG) == "$before" ]]
'''
    result = subprocess.run(['bash', '--noprofile', '--norc', '-ic', script],
                            check=False,
                            env=dict(os.environ, JARVIS_AWARENESS_PYTHON=sys.executable),
                            capture_output=True, timeout=2)
    assert result.returncode == 0
