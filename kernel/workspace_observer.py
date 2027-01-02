"""Bounded local workspace observations; command IPC never carries command arguments."""
import argparse
import fcntl
import json
import os
import re
import selectors
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from kernel.awareness import (
    awareness_root,
    read_snapshot,
    source_health,
    write_snapshot,
)
from kernel.desktop_session import recover_desktop_environment


def bounded(argv, limit=4096, timeout=1):
    env = dict(os.environ)
    if argv[0] == 'omarchy-shell':
        env.setdefault('OMARCHY_PATH', '/usr/share/omarchy')
    env.update(recover_desktop_environment(env))
    try:
        with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, env=env) as child:
            try:
                with selectors.DefaultSelector() as poll:
                    poll.register(child.stdout, selectors.EVENT_READ)
                    data = bytearray()
                    deadline = time.monotonic() + timeout
                    while len(data) <= limit:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not poll.select(remaining):
                            return None
                        chunk = os.read(child.stdout.fileno(), min(1024, limit + 1 - len(data)))
                        if not chunk:
                            return bytes(data) if child.wait(timeout=.1) == 0 else None
                        data.extend(chunk)
                    return bytes(data[:limit])
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait()
    except (OSError, subprocess.SubprocessError):
        return None


def process(pid):
    try:
        path = Path(f'/proc/{pid}')
        if path.stat().st_uid != os.getuid():
            return None
        fields = (path / 'stat').read_text().rsplit(')', 1)[1].split()
        return int(fields[1]), fields[19]
    except (OSError, ValueError, IndexError):
        return None


def descendant(ancestor, pid):
    for _ in range(32):
        if pid == ancestor:
            return True
        info = process(pid)
        if not info or info[0] <= 1 or info[0] == pid:
            break
        pid = info[0]
    return False


def empty(status='unavailable'):
    return {'status': status, 'paused': status == 'paused',
            'locked': status in {'locked', 'lock_unknown'},
            'selection': {'status': 'unavailable', 'characters': 0},
            'terminal': {'status': 'unavailable'}}


def active_window():
    raw = bounded(['hyprctl', '-j', 'activewindow'], 16384)
    try:
        data = json.loads(raw) if raw else None
        if isinstance(data, dict) and isinstance(data.get('address'), str) and type(data.get('pid')) is int:
            return data
    except (ValueError, TypeError, RecursionError):
        pass
    return None


def _attached_pane(window_pid):
    clients = bounded(['tmux', 'list-clients', '-F', '#{client_pid}\t#{pane_id}'])
    if clients and len(clients) >= 4096:
        raise ValueError('truncated tmux client list')
    if not clients:
        return None
    pane = None
    for line in clients.decode('utf-8', 'replace').splitlines():
        parts = line.split('\t')
        if (len(parts) == 2 and parts[0].isdigit() and re.fullmatch(r'%[0-9]+', parts[1])
                and descendant(window_pid, int(parts[0]))):
            if pane is not None and pane != parts[1]:
                raise ValueError('ambiguous tmux clients')
            pane = parts[1]
    return pane


def context_current(data):
    """Revalidate captured identities and lock state before sharing local data."""
    window = data.get('active_window', {})
    terminal = data.get('terminal', {})
    if not isinstance(window, dict) or not isinstance(terminal, dict):
        return False
    pid = window.get('pid')
    if type(pid) is not int or not isinstance(window.get('identity'), str):
        return False
    try:
        if paused_marker(awareness_root() / 'paused'):
            return False
        lock = bounded(['omarchy-shell', 'lock', 'isLocked'], 32)
        if lock is None or lock.strip() != b'false':
            return False
        active = active_window()
        identity = process(pid)
        if (not active or (active['address'], active['pid']) != (window.get('address'), pid)
                or not identity or identity[1] != window['identity']):
            return False
        pane = terminal.get('pane_id')
        if terminal.get('status') == 'available' and not pane:
            return False
        if pane and _attached_pane(pid) != pane:
            return False
        shell_pid = terminal.get('shell_pid')
        if terminal.get('status') == 'metadata_only' and shell_pid is None:
            return False
        if shell_pid is not None:
            if type(shell_pid) is not int:
                return False
            shell = process(shell_pid)
            if not shell or shell[1] != terminal.get('shell_identity'):
                return False
            if not terminal.get('pane_id') and not descendant(pid, shell_pid):
                return False
        if (pane or shell_pid is not None) and _attached_pane(pid) != pane:
            return False
        lock = bounded(['omarchy-shell', 'lock', 'isLocked'], 32)
        after = active_window()
        return (lock is not None and lock.strip() == b'false'
                and after is not None and (after['address'], after['pid']) == (window.get('address'), pid)
                and process(pid) == identity
                and (shell_pid is None or process(shell_pid) == shell)
                and not paused_marker(awareness_root() / 'paused'))
    except (OSError, ValueError):
        return False


def current_workspace() -> dict:
    """Don't release a capture replaced or expired during the live identity checks."""
    snapshot = read_snapshot('workspace')
    data = snapshot.get('data', {})
    if (data.get('status') != 'available' or data.get('paused') is not False
            or data.get('locked') is not False or not context_current(data)):
        return {}
    return snapshot if read_snapshot('workspace') == snapshot else {}


def snapshot(paused=False, commands=None):
    if paused:
        return empty('paused')
    lock = bounded(['omarchy-shell', 'lock', 'isLocked'], 32)
    if lock is None or lock.strip() != b'false':
        return empty('locked' if lock and lock.strip() == b'true' else 'lock_unknown')
    window = active_window()
    if not window or not window['address']:
        return empty()
    identity = process(window['pid'])
    if not identity:
        return empty()
    data = empty('available')
    workspace = window.get('workspace')
    data.update(active_window={'class': str(window.get('class', ''))[:128],
                              'address': window['address'][:128],
                              'pid': window['pid'], 'identity': identity[1]},
                workspace=workspace.get('id') if isinstance(workspace, dict) else None)
    text = bounded(['wl-paste', '--primary', '--no-newline', '--type', 'text/plain'])
    if text is not None:
        text = text.decode('utf-8', 'ignore')
        data['selection'] = {'status': 'available', 'text': text, 'characters': len(text)}
    try:
        pane = _attached_pane(window['pid'])
    except ValueError:
        return empty()
    terminal = data['terminal']
    if pane:
        terminal['pane_id'] = pane
        output = bounded(['tmux', 'capture-pane', '-p', '-t', pane])
        if output is not None:
            terminal.update(status='available', text=output.decode('utf-8', 'ignore'))
    shell_pid = None
    for pid, event in (commands or {}).items():
        info = process(pid)
        if not info or info[1] != event['identity']:
            continue
        if (pane and event['pane_id'] == pane) or (not pane and not event['pane_id'] and descendant(window['pid'], pid)):
            if shell_pid is not None:
                # Shell ownership is ambiguous, but the pane output is independent.
                shell_pid = None
                break
            shell_pid = pid
    if shell_pid is not None:
        event = commands[shell_pid]
        try:
            cwd = os.readlink(f'/proc/{shell_pid}/cwd').encode('utf-8')[:4096].decode('utf-8', 'ignore')
        except (OSError, UnicodeError):
            cwd = None
        terminal.update(command=event['command'], exit_status=event['exit_status'],
                        command_status=event['lifecycle'], shell_pid=shell_pid, shell_identity=event['identity'], cwd=cwd,
                        recent_commands=list(event.get('recent_commands', [])))
        if terminal['status'] != 'available':
            terminal.update(status='metadata_only', output_status='unavailable',
                            output_reason='Raw terminal output requires an attached tmux pane; shell metadata is available.')
    try:
        if pane and _attached_pane(window['pid']) != pane:
            return empty()
    except ValueError:
        return empty()
    after = active_window()
    lock_after = bounded(['omarchy-shell', 'lock', 'isLocked'], 32)
    if lock_after is None or lock_after.strip() != b'false':
        return empty('locked' if lock_after and lock_after.strip() == b'true' else 'lock_unknown')
    if (not after or (after['address'], after['pid']) != (window['address'], window['pid'])
            or process(window['pid']) != identity):
        return empty()
    return data


def accept_event(request, peer_pid, commands):
    pid, pane = request.get('shell_pid'), request.get('pane_id', '')
    if type(pid) is not int or pid <= 1 or not isinstance(pane, str) or (pane and not re.fullmatch(r'%[0-9]+', pane)):
        return False
    peer, shell = process(peer_pid), process(pid)
    if not peer or peer[0] != pid or not shell:
        return False
    if pane:
        pane_pid = bounded(['tmux', 'display-message', '-p', '-t', pane, '#{pane_pid}'], 32, .05)
        if not pane_pid or not pane_pid.strip().isdigit() or not descendant(int(pane_pid), pid):
            return False
    lifecycle = request.get('lifecycle')
    if lifecycle == 'ready':
        if pid not in commands or commands[pid]['identity'] != shell[1]:
            commands[pid] = {"command": None, "exit_status": None, "lifecycle": "ready",
                             "identity": shell[1], "pane_id": pane, "recent_commands": []}
        while len(commands) > 32:
            commands.pop(next(iter(commands)))
        return True
    if lifecycle == 'start':
        command = request.get('command')
        if not isinstance(command, str) or not re.fullmatch(r'[A-Za-z0-9_.+-]{1,64}', command):
            return False
        previous = commands.pop(pid, None)
        recent = list(previous.get('recent_commands', [])) if previous and previous['identity'] == shell[1] else []
        recent.append({"command": command, "lifecycle": "start", "exit_status": None, "observed_at": time.time()})
        commands[pid] = {"command": command, "exit_status": None, "lifecycle": "start",
                         "identity": shell[1], "pane_id": pane, "recent_commands": recent[-10:]}
        while len(commands) > 32:
            commands.pop(next(iter(commands)))
        return True
    status = request.get('exit_status')
    if lifecycle == 'completed' and type(status) is int and 0 <= status <= 255:
        event = commands.get(pid)
        if (event and event['identity'] == shell[1] and event['pane_id'] == pane
                and event['lifecycle'] == 'start'):
            event.update(lifecycle='completed', exit_status=status)
            recent = list(event.get('recent_commands', []))
            if recent:
                recent[-1] = dict(recent[-1], lifecycle='completed', exit_status=status)
                event['recent_commands'] = recent
            return True
    return False


def safe_socket(path):
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError('unsafe observer socket')


def paused_marker(path, create=False):
    if create:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
        raise PermissionError('unsafe pause marker')
    return True


def request(payload):
    path = awareness_root() / 'workspace.sock'
    safe_socket(path)
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(.15)
        client.connect(str(path))
        _, uid, _ = struct.unpack('3i', client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.getuid():
            raise PermissionError('unsafe observer peer')
        client.sendall(json.dumps(payload).encode() + b'\n')
        return json.loads(client.recv(2048))


async def control(action: str) -> dict:
    import asyncio

    if action not in {'status', 'pause', 'resume'}:
        raise ValueError('invalid control action')
    return await asyncio.to_thread(request, {'action': action})


def _acquire_observer_lock(root: Path) -> int | None:
    lock_path = root / 'workspace.lock'
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError('unsafe observer lock file')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise


def serve():
    from concurrent.futures import ThreadPoolExecutor

    def stop(_signum, _frame):
        raise KeyboardInterrupt
    is_main = threading.current_thread() is threading.main_thread()
    previous_sigterm = None
    root = awareness_root()
    lock_fd = _acquire_observer_lock(root)
    if lock_fd is None:
        raise RuntimeError('observer already running')
    path, marker = root / 'workspace.sock', root / 'paused'
    try:
        if is_main:
            previous_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, stop)
        if path.exists() or path.is_symlink():
            try:
                safe_socket(path)
            except FileNotFoundError:
                pass
            else:
                with socket.socket(socket.AF_UNIX) as probe:
                    probe.settimeout(.1)
                    try:
                        probe.connect(str(path))
                    except ConnectionRefusedError:
                        path.unlink(missing_ok=True)
                    else:
                        raise RuntimeError('observer already running')
        paused, generation, commands = paused_marker(marker), 0, {}
        data, future, due = empty('paused' if paused else 'unavailable'), None, 0
        sample_generation: int | None = None
        write_snapshot('workspace', data)
        with ThreadPoolExecutor(max_workers=1) as worker, socket.socket(socket.AF_UNIX) as server:
            server.bind(str(path))
            os.chmod(path, 0o600)
            server.listen(16)
            server.settimeout(.025)
            try:
                while True:
                    now = time.monotonic()
                    if paused and now >= due:
                        write_snapshot('workspace', data)
                        due = now + 4
                    if future and future.done():
                        if generation == sample_generation and not paused:
                            try:
                                data = future.result()
                            except (OSError, ValueError):
                                data = empty()
                            if data['status'] != 'available':
                                commands.clear()
                            write_snapshot('workspace', data)
                        future = None
                        due = now + 2
                    if not paused and future is None and now >= due:
                        sample_generation = generation
                        # Never leave previous contents readable while a new lock/focus check runs.
                        data = empty('lock_unknown' if data['locked'] else 'unavailable')
                        write_snapshot('workspace', data)
                        future = worker.submit(snapshot, False, {pid: dict(event) for pid, event in commands.items()})
                    try:
                        client, _ = server.accept()
                    except TimeoutError:
                        continue
                    with client:
                        client.settimeout(.025)
                        peer_pid, uid, _ = struct.unpack('3i', client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                        if uid != os.getuid():
                            continue
                        try:
                            raw = bytearray()
                            while len(raw) <= 1024 and not raw.endswith(b'\n'):
                                part = client.recv(min(256, 1025 - len(raw)))
                                if not part:
                                    break
                                raw.extend(part)
                            if len(raw) > 1024:
                                continue
                            payload = json.loads(raw)
                            if not isinstance(payload, dict):
                                continue
                            action = payload.get('action')
                            accepted = False
                            if action == 'pause':
                                paused_marker(marker, create=True)
                                paused = True
                                generation += 1
                                commands.clear()
                                data = empty('paused')
                                write_snapshot('workspace', data)
                            elif action == 'resume':
                                if paused_marker(marker):
                                    marker.unlink()
                                paused = False
                                generation += 1
                                due = 0
                                data = empty()
                                write_snapshot('workspace', data)
                            elif action == 'event' and not paused and not data['locked']:
                                accepted = accept_event(payload, peer_pid, commands)
                            reply = {'status': data['status'], 'paused': paused, 'locked': data['locked'],
                                     'command_hook': 'available' if commands else 'unavailable'}
                            if action == 'event':
                                reply['accepted'] = accepted
                            client.sendall(json.dumps(reply).encode())
                        except (ValueError, OSError):
                            pass
            finally:
                path.unlink(missing_ok=True)
                write_snapshot('workspace', empty('paused' if paused else 'unavailable'))
    finally:
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['run', 'pause', 'resume', 'status', 'event'])
    parser.add_argument('lifecycle', nargs='?', choices=['ready', 'start', 'completed'])
    parser.add_argument('value', nargs='?')
    parser.add_argument('--shell-pid', type=int)
    parser.add_argument('--pane-id', default='')
    args = parser.parse_args()
    if args.action == 'run':
        try:
            serve()
        except KeyboardInterrupt:
            pass
        except RuntimeError as error:
            if 'already running' in str(error):
                print(f'workspace observer: {error}', file=sys.stderr, flush=True)
                return
            raise
        return
    payload = {'action': args.action}
    if args.action == 'event':
        payload.update(lifecycle=args.lifecycle, shell_pid=args.shell_pid, pane_id=args.pane_id)
        if args.lifecycle == 'start':
            payload['command'] = args.value
        elif args.lifecycle == 'completed':
            payload['exit_status'] = int(args.value)
    try:
        result = request(payload)
    except (OSError, ValueError):
        if args.action != 'status':
            raise SystemExit(1)
        result = {'status': 'unavailable'}
    if args.action == 'status':
        result['sources'] = source_health()
        if result['status'] == 'unavailable':
            result['sources']['workspace']['available'] = False
    print(json.dumps(result))


if __name__ == '__main__':
    main()
