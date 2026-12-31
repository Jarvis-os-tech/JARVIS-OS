"""Direct, opt-in command execution in an already focused interactive Bash terminal."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import pty
import secrets
import select as _select
import signal
import stat
import struct
import termios
import time
from pathlib import Path

MAX_OUTPUT = 16 * 1024
REQUEST_TTL = 1.25


def _runtime():
    from kernel import awareness
    awareness.awareness_root()
    base = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}'))
    root = base / 'jarvis' / 'terminal'
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path in (base, base / 'jarvis', root):
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError('unsafe terminal runtime directory')
    return root


def _safe_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
        raise PermissionError('unsafe terminal state file')
    return True


def _load(path):
    if not _safe_file(path):
        return None
    return json.loads(path.read_text())

def _save(path, value):
    _safe_file(path)
    temp = path.with_name(f'.{path.name}.{secrets.token_hex(8)}')
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, separators=(',', ':'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _result(status, message, target='', text='', exit_code=None):
    return {'status': status, 'completed': status in {'completed', 'failed'}, 'message': message,
            'target': target, 'data': {'text': text, 'exit_code': exit_code}}


def _observe(window, shell, window_identity=None):
    from kernel import awareness, workspace_observer as observer
    if observer.paused_marker(awareness.awareness_root() / 'paused'):
        return False
    lock = observer.bounded(['omarchy-shell', 'lock', 'isLocked'], 32)
    active = observer.active_window()
    identity = observer.process(shell['pid'])
    window_id = observer.process(window['pid']) if type(window.get('pid')) is int else None
    if (lock is None or lock.strip() != b'false' or not active or not identity or not window_id
            or (active.get('address'), active.get('pid')) != (window.get('address'), window.get('pid'))
            or active.get('class') != window.get('class') or identity[1] != shell['identity']
            or (window_identity is not None and window_id[1] != window_identity)
            or not observer.descendant(window['pid'], shell['pid'])):
        return False
    return True


def _terminal_ok(shell, foreground_pid=None):
    try:
        fields = Path(f"/proc/{shell['pid']}/stat").read_text().rsplit(')', 1)[1].split()
        tty = os.stat(shell['tty'])
        foreground = int(fields[5]) if foreground_pid is None else os.getpgid(foreground_pid)
        return (int(fields[4]) == (os.major(tty.st_rdev) << 8 | os.minor(tty.st_rdev))
                and int(fields[5]) == foreground)
    except (OSError, KeyError, ValueError, IndexError, ProcessLookupError):
        return False


def register():
    root = _runtime()
    pid = os.getppid()
    from kernel import workspace_observer as observer
    identity = observer.process(pid)
    tty = os.ttyname(0)
    if not identity or not os.isatty(0):
        raise RuntimeError('interactive shell registration unavailable')
    shell = {'pid': pid, 'identity': identity[1], 'tty': tty}
    _save(root / f'shell-{pid}.json', shell)
    return shell


def _epoch():
    from kernel import awareness
    try:
        return (awareness.awareness_root() / 'paused').stat().st_mtime_ns
    except FileNotFoundError:
        return 0


def _session_target(shell, window, window_identity, epoch):
    return f"shell:{shell['pid']}:{shell['identity']}:{window['address']}:{window_identity}:{epoch}"


def _parse_session(target):
    try:
        kind, pid, identity, address, window_identity, epoch = target.split(':', 5)
        if kind != 'shell' or not pid.isdigit() or not identity or not address or not window_identity:
            return None
        return int(pid), identity, address, window_identity, int(epoch)
    except (AttributeError, ValueError):
        return None


def _eligible(window):
    from kernel import workspace_observer as observer
    candidates = []
    for shell in sessions():
        state = _load(_runtime() / f"shell-{shell['pid']}.json")
        if not state or state.get('busy'):
            continue
        info = observer.process(window['pid']) if type(window.get('pid')) is int else None
        window_identity = info[1] if info else None
        if window_identity and _observe(window, shell, window_identity) and _terminal_ok(shell):
            candidates.append((shell, window_identity))
    if len(candidates) != 1:
        raise ValueError('No unique focused integrated shell is available.')
    return candidates[0]


def sessions():
    root = _runtime()
    from kernel import workspace_observer as observer
    found = []
    for path in root.glob('shell-*.json'):
        shell = _load(path)
        identity = observer.process(shell.get('pid', -1)) if shell else None
        if identity and identity[1] == shell.get('identity'):
            found.append(shell)
    return found


def select(window: dict) -> str:
    if not isinstance(window, dict):
        raise ValueError('Invalid terminal window.')
    shell, window_identity = _eligible(window)
    epoch = _epoch()
    if epoch:
        raise ValueError('Terminal guard changed during selection.')
    return _session_target(shell, window, window_identity, epoch)


def _receipt(shell, window, window_identity, epoch, token):
    return f'{_session_target(shell, window, window_identity, epoch)}:{token}'


def _receipt_parts(target):
    if not isinstance(target, str):
        return None
    base, _, token = target.rpartition(':')
    parts = _parse_session(base)
    return (*parts, token) if parts and len(token) == 32 else None


def _guard(shell, window, window_identity, epoch, foreground_pid=None):
    return _epoch() == epoch and _terminal_ok(shell, foreground_pid) and _observe(window, shell, window_identity)


def run(command: str, window: dict, target: str = '', wait: float = 1.0, guardian_epoch=None) -> dict:
    if not isinstance(command, str) or not command.strip() or not isinstance(window, dict):
        return _result('not_run', 'Invalid shell request.')
    try:
        shell, window_identity = _eligible(window)
    except (OSError, ValueError, KeyError, TypeError):
        return _result('not_run', 'No unique focused integrated shell is available.')
    from control import lifecycle
    parent = lifecycle.current()
    stopped, generation = lifecycle.store().policy()
    if guardian_epoch is None:
        guardian_epoch = parent.guardian_epoch if parent and parent.guardian_epoch is not None else generation
    if stopped or guardian_epoch != generation:
        return _result('not_run', 'The shell request was stopped or its authorization expired.', target)
    epoch = _epoch()
    session_target = _session_target(shell, window, window_identity, epoch)
    if target and (target != session_target or not _guard(shell, window, window_identity, epoch)):
        return _result('not_run', 'The focused shell or guard changed after approval.', target)
    root = _runtime()
    state_path = root / f"shell-{shell['pid']}.json"
    state = _load(state_path)
    token = secrets.token_hex(16)
    request = {'token': token, 'command': command, 'deadline': time.monotonic() + REQUEST_TTL,
               'epoch': epoch, 'guardian_epoch': guardian_epoch,
               'window': {k: window.get(k) for k in ('address', 'pid', 'class')},
               'window_identity': window_identity}
    request_path = root / f'request-{shell["pid"]}.json'
    _save(state_path, {**state, 'busy': token})
    _save(request_path, request)
    try:
        os.kill(shell['pid'], signal.SIGWINCH)
    except ProcessLookupError:
        request_path.unlink(missing_ok=True)
        _save(state_path, {**state, 'busy': ''})
        return _result('not_run', 'The integrated shell exited.', session_target)
    receipt = _receipt(shell, window, window_identity, epoch, token)
    deadline = time.monotonic() + min(max(float(wait), 0), 1.0)
    while time.monotonic() < deadline:
        state = _load(state_path) or {}
        if state.get('result', {}).get('token') == token:
            result = state['result']
            if _guard(shell, request['window'], window_identity, epoch):
                return _result('completed' if result['exit_code'] == 0 else 'failed', 'Command finished.',
                               receipt, result['text'], result['exit_code'])
        time.sleep(.02)
    current = _load(state_path) or {}
    if current.get('result', {}).get('token') == token:
        result = current['result']
        return _result('completed' if result['exit_code'] == 0 else 'failed',
                       'Command finished; terminal focus changed.', receipt, '', result['exit_code'])
    return _result('pending', 'Command is running in the focused terminal.', receipt)




def read(target: str = '', *, include_output: bool = True) -> dict:
    if not target:
        from kernel import workspace_observer as observer
        window = observer.active_window()
        if not window:
            return _result('unknown', 'No focused terminal is available.')
        try:
            shell, window_identity = _eligible(window)
        except (OSError, ValueError, KeyError, TypeError):
            return _result('unknown', 'No focused integrated shell is available.')
        state = _load(_runtime() / f"shell-{shell['pid']}.json") or {}
        result = state.get('result') or {}
        token = result.get('token')
        if not token or result.get('window') != {k: window.get(k) for k in ('address', 'pid', 'class')}:
            return _result('unknown', 'No result for the focused terminal.')
        target = _receipt(shell, window, window_identity, result['epoch'], token)
    parts = _receipt_parts(target)
    if not parts:
        return _result('unknown', 'Unknown shell receipt.', target)
    pid, identity, address, window_identity, epoch, token = parts
    root = _runtime()
    state = _load(root / f'shell-{pid}.json')
    if state and state.get('identity') != identity:
        return _result('unknown', 'Shell receipt expired or was replaced.', target)
    if state and state.get('busy') == token:
        return _result('pending', 'Command is still running.', target)
    result = (state or {}).get('result')
    if state and state.get('busy'):
        return _result('unknown', 'Shell receipt expired or was replaced.', target)
    if not result or result.get('token') != token:
        return _result('unknown', 'Shell receipt expired or was replaced.', target)
    if result.get('exit_code') is None:
        return _result('pending', 'Command is still running.', target)
    if not include_output:
        return _result('completed' if result['exit_code'] == 0 else 'failed',
                       'Command finished.', target, '', result['exit_code'])
    shell = {'pid': pid, 'identity': identity, 'tty': state.get('tty', '')}
    window = result['window']
    if not _guard(shell, window, result['window_identity'], result['epoch']):
        return _result('unknown', 'Terminal is not focused or is locked; output withheld.', target, '', result['exit_code'])
    return _result('completed' if result['exit_code'] == 0 else 'failed', 'Command finished.',
                   target, result['text'], result['exit_code'])


def _proxy(command):
    from control.security import child_env
    env = child_env()
    master, slave = pty.openpty()
    size = fcntl.ioctl(0, termios.TIOCGWINSZ, b'\0' * 8) if os.isatty(0) else struct.pack('HHHH', 24, 80, 0, 0)
    fcntl.ioctl(slave, termios.TIOCSWINSZ, size)
    pid = os.fork()
    if pid == 0:
        os.close(master)
        os.setsid()
        fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
        os.dup2(slave, 0); os.dup2(slave, 1); os.dup2(slave, 2)
        if slave > 2: os.close(slave)
        os.execvpe('/bin/bash', ['/bin/bash', '-c', command], env)
    os.close(slave)
    captured = bytearray()
    code = 1
    try:
        while True:
            ready, _, _ = _select.select([master, 0] if os.isatty(0) else [master], [], [], .05)
            if 0 in ready:
                data = os.read(0, 4096)
                if data:
                    os.write(master, data)
            if master in ready:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    data = b''
                if not data:
                    waited, status = os.waitpid(pid, 0)
                    if waited:
                        code = os.waitstatus_to_exitcode(status)
                    break
                if len(captured) < MAX_OUTPUT:
                    captured.extend(data[:MAX_OUTPUT - len(captured)])
                try:
                    os.write(1, data)
                except OSError:
                    break
            waited, status = os.waitpid(pid, os.WNOHANG)
            if waited:
                code = os.waitstatus_to_exitcode(status)
                break
    finally:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass
        os.close(master)
    return code, bytes(captured).decode('utf-8', 'replace')


def serve():
    pid = os.getppid()
    root = _runtime()
    state_path = root / f'shell-{pid}.json'
    state = _load(state_path)
    request_path = root / f'request-{pid}.json'
    request = _load(request_path)
    if not state or not request or state.get('busy') != request.get('token'):
        return
    request_path.unlink(missing_ok=True)
    try:
        from control import lifecycle
        stopped, generation = lifecycle.store().policy()
        if stopped or request.get('guardian_epoch') != generation:
            _save(state_path, {**state, 'busy': ''})
            return
        from kernel import workspace_observer as observer
        live = observer.process(pid)
        guard = _guard(state, request.get('window', {}), request.get('window_identity'), request.get('epoch', -1),
                       foreground_pid=os.getpid())
        valid = (live is not None and live[1] == state.get('identity')
                 and time.monotonic() <= request.get('deadline', 0) and guard)
        if not valid:
            _save(state_path, {**state, 'busy': ''})
            return
        code, text = _proxy(request['command'])
        from control.security import redact_text
        result = {'token': request['token'], 'text': redact_text(text)[:MAX_OUTPUT], 'exit_code': code,
                  'window': request['window'], 'window_identity': request['window_identity'], 'epoch': request['epoch']}
        _save(state_path, {**state, 'busy': '', 'result': result})
    except Exception as exc:  # The signal trap must always release its one-shot shell lock.
        _save(state_path, {**state, 'busy': '', 'rejected': type(exc).__name__})


def disable():
    _runtime()  # Validate storage before removing this shell's registration.
    from kernel import workspace_observer as observer
    shell = os.getppid()
    path = _runtime() / f'shell-{shell}.json'
    state = _load(path)
    if state and observer.process(shell) and observer.process(shell)[1] == state.get('identity'):
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('register', 'serve', 'disable'))
    args = parser.parse_args()
    try:
        if args.action == 'register':
            register()
        elif args.action == 'serve':
            serve()
        else:
            disable()
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError):
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
