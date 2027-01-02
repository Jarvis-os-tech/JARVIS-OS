#!/usr/bin/env python3
"""CLI entry point: python -m proactive_daemon"""
import argparse
import json
import subprocess
import sys


def _systemd_command(action: str) -> int:
    """Manage the jarvis-proactive systemd user service."""
    service = 'jarvis-proactive.service'
    if action == 'restart':
        print('Restarting JARVIS Proactive...')
        rc = subprocess.call(['systemctl', '--user', 'restart', service])
        if rc == 0:
            print('JARVIS Proactive is active and running.')
        return rc
    if action in ('disable', 'disanble'):
        print('Disabling JARVIS Proactive service...')
        rc = subprocess.call(['systemctl', '--user', 'disable', '--now', service])
        if rc == 0:
            print('JARVIS Proactive service disabled and stopped.')
        return rc
    if action == 'enable':
        print('Enabling JARVIS Proactive service...')
        rc = subprocess.call(['systemctl', '--user', 'enable', '--now', service])
        if rc == 0:
            print('JARVIS Proactive service enabled and active.')
        return rc
    if action == 'start':
        print('Starting JARVIS Proactive...')
        return subprocess.call(['systemctl', '--user', 'start', service])
    if action == 'stop':
        print('Stopping JARVIS Proactive...')
        return subprocess.call(['systemctl', '--user', 'stop', service])
    return 1


def _ipc_command(args):
    """Send a command to the running daemon via its control socket."""
    from kernel.ipc import user_socket
    from proactive_daemon.config import _default_socket_path

    socket_path = _default_socket_path()
    if not socket_path.exists():
        print('jarvis-proactive is not running', file=sys.stderr)
        return 1

    try:
        with user_socket(socket_path, 3) as sock:
            sock.sendall((json.dumps({"command": args.command}) + "\n").encode())
            chunks = []
            size = 0
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError('incomplete IPC reply')
                chunks.append(chunk)
                size += len(chunk)
                if size > 1_048_576:
                    raise ValueError('IPC reply exceeds 1 MiB')
                if b'\n' in chunk:
                    break
        line = b''.join(chunks).decode().split('\n', 1)[0]
        reply = json.loads(line)
        if not isinstance(reply, dict):
            raise TypeError('invalid IPC reply')
        if reply.get('error') or reply.get('status') == 'error' or reply.get('ok') is False:
            print(line, file=sys.stderr)
            return 1
        print(json.dumps(reply) if args.json else line)
        return 0
    except (OSError, TimeoutError, ValueError, UnicodeError) as error:
        print(f'IPC error: {error}', file=sys.stderr)
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='jarvis-proactive',
        description='JARVIS Proactive Daemon — event-driven proactive assistant')
    parser.add_argument('command', nargs='?', default='run',
        choices=['run', 'status', 'tick', 'shutdown', 'restart', 'disable', 'disanble', 'enable', 'start', 'stop'],
        help='Command to execute (default: run)')
    parser.add_argument('--json', action='store_true', help='Output JSON')
    args = parser.parse_args(argv)

    if args.command in ('restart', 'disable', 'disanble', 'enable', 'start', 'stop'):
        return _systemd_command(args.command)

    if args.command in ('status', 'tick', 'shutdown'):
        return _ipc_command(args)

    if args.command == 'run':
        try:
            from proactive_daemon.core import cli_main as daemon_main
            return daemon_main(args)
        except ImportError as error:
            print(f'Proactive daemon dependency unavailable: {error}', file=sys.stderr)
            return 1

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
