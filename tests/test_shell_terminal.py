import json
import os
import select
import signal
import sys
import time
from pathlib import Path

import pytest

from control import shell_terminal as terminal

ROOT = Path(__file__).resolve().parents[1]
WINDOW = {'address': '0x1', 'class': 'foot'}


class Shell:
    def __init__(self, pid, fd, window):
        self.pid = pid
        self.fd = fd
        self.window = {**window, 'pid': pid}

    def send(self, data):
        os.write(self.fd, data.encode())

    def until(self, text, timeout=2):
        data = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self.fd], [], [], .05)
            if ready:
                try:
                    data.extend(os.read(self.fd, 4096))
                except OSError:
                    break
                if text.encode() in data:
                    return data.decode(errors='replace')
        raise AssertionError(f'PTY did not show {text!r}: {data.decode(errors="replace")}')

    def close(self):
        try:
            os.kill(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.close(self.fd)
        os.waitpid(self.pid, 0)


@pytest.fixture
def shell(tmp_path, monkeypatch):
    runtime = tmp_path / 'runtime'
    runtime.mkdir(mode=0o700)
    active_path = tmp_path / 'active.json'
    bindir = tmp_path / 'bin'
    bindir.mkdir()
    hyprctl = bindir / 'hyprctl'
    hyprctl.write_text(f'#!/bin/sh\ncat "{active_path}"\n')
    lock = bindir / 'omarchy-shell'
    lock.write_text('#!/bin/sh\nprintf false\n')
    hyprctl.chmod(0o700); lock.chmod(0o700)
    state = tmp_path / 'state'
    state.mkdir(mode=0o700)
    env = os.environ.copy()
    env.update(XDG_RUNTIME_DIR=str(runtime), XDG_STATE_HOME=str(state), JARVIS_TERMINAL_ROOT=str(ROOT),
               JARVIS_TERMINAL_PYTHON=sys.executable, PATH=f'{bindir}:{env["PATH"]}')
    pid, fd = os.forkpty()
    if pid == 0:
        os.environ.clear(); os.environ.update(env)
        os.execv('/bin/bash', ['/bin/bash', '--noprofile', '--norc', '-i'])
    current = {**WINDOW, 'pid': pid}
    active_path.write_text(json.dumps(current))
    active_path.chmod(0o600)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(runtime))
    monkeypatch.setenv('XDG_STATE_HOME', str(state))
    from kernel import workspace_observer as observer
    real_bounded = observer.bounded
    def probe(argv, *args, **kwargs):
        if argv[0] == 'omarchy-shell':
            return b'false'
        if argv[:2] == ['hyprctl', '-j']:
            return active_path.read_bytes()
        return real_bounded(argv, *args, **kwargs)
    monkeypatch.setattr(observer, 'bounded', probe)
    instance = Shell(pid, fd, current)
    try:
        # A literal prompt in the echoed setup command isn't a readiness signal.
        instance.send(f"source '{ROOT / 'scripts/jarvis-terminal.bash'}'; PS1='PROMPT_'READY'> '; echo SHELL_READY\n")
        instance.until('PROMPT_READY> ')
        registered = terminal.sessions()
        assert registered and terminal._terminal_ok(registered[0])
        yield instance, active_path
    finally:
        instance.close()


def read_after_prompt_returns(target):
    # The receipt is published just before Bash takes foreground ownership back.
    deadline = time.monotonic() + 2
    output = terminal.read(target)
    while output['status'] == 'unknown' and time.monotonic() < deadline:
        time.sleep(.03)
        output = terminal.read(target)
    return output


def test_foreground_program_cannot_receive_a_shell_request(shell):
    session, _ = shell
    session.send("bash -c 'printf \"CHILD_%s\" READY; read -r input'\n")
    session.until('CHILD_READY')
    assert terminal.run('printf SHOULD_NOT_RUN', session.window)['status'] == 'not_run'
    session.send('\n')
    session.until('PROMPT_READY> ')
    assert terminal.select(session.window).startswith('shell:')


def test_real_bash_pty_preserves_typed_draft_and_captures_both_streams(shell):
    session, _ = shell
    session.send("printf 'DRAFT_%s' REMAINS")
    result = terminal.run("printf 'OUT_MARK\\n'; printf 'ERR_MARK\\n' >&2; exit 7", session.window)
    deadline = time.monotonic() + 3
    while result['status'] == 'pending' and time.monotonic() < deadline:
        time.sleep(.03)
        result = terminal.read(result['target'], include_output=False)
    assert result['status'] == 'failed', result
    output = read_after_prompt_returns(result['target'])
    assert 'OUT_MARK' in output['data']['text']
    assert 'ERR_MARK' in output['data']['text']
    assert output['data']['exit_code'] == 7
    session.send('\n')
    assert 'DRAFT_REMAINS' in session.until('DRAFT_REMAINS')


@pytest.mark.parametrize('wait', [0, .05])
def test_pending_receipt_reads_real_long_command_without_scrollback(shell, wait):
    session, _ = shell
    result = terminal.run("sleep .25; printf LONG_RESULT", session.window, wait=wait)
    assert result['status'] == 'pending'
    assert result['data']['text'] == ''
    deadline = time.monotonic() + 2
    metadata = terminal.read(result['target'], include_output=False)
    while metadata['status'] == 'pending' and time.monotonic() < deadline:
        time.sleep(.03)
        metadata = terminal.read(result['target'], include_output=False)
    assert metadata['status'] == 'completed'
    assert metadata['data'] == {'text': '', 'exit_code': 0}
    output = read_after_prompt_returns(result['target'])
    assert output['data']['text'].endswith('LONG_RESULT')
    assert 'SHELL_READY' not in output['data']['text']


def test_refuses_unfocused_window_and_expired_staged_request(shell):
    session, active_path = shell
    active_path.write_text(json.dumps({**session.window, 'address': '0x2'}))
    assert terminal.run('printf SHOULD_NOT_RUN', session.window)['status'] == 'not_run'
    active_path.write_text(json.dumps(session.window))
    from control import shell_terminal
    shell_terminal.REQUEST_TTL = 0
    try:
        result = terminal.run('printf EXPIRED_MUST_NOT_RUN', session.window, wait=.05)
        assert result['status'] == 'pending'
        deadline = time.monotonic() + 2
        metadata = terminal.read(result['target'], include_output=False)
        while metadata['status'] == 'pending' and time.monotonic() < deadline:
            time.sleep(.03)
            metadata = terminal.read(result['target'], include_output=False)
        assert metadata['status'] == 'unknown'
    finally:
        shell_terminal.REQUEST_TTL = 1.25


def test_runtime_rejects_symlinked_shell_state(tmp_path, monkeypatch):
    runtime = tmp_path / 'runtime'; runtime.mkdir(mode=0o700)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(runtime))
    root = terminal._runtime()
    (root / 'shell-44.json').symlink_to(tmp_path / 'victim')
    with pytest.raises(PermissionError):
        terminal.sessions()
