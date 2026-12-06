import os
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock, patch
import pytest

def test_cli_help():
    module = 'voice' if (Path(__file__).resolve().parents[1] / 'voice').exists() else 'voice_layer'
    result = subprocess.run(
        [sys.executable, '-m', module, '--help'],
        capture_output=True, text=True, timeout=10)
    assert result.returncode == 0
    assert 'jarvis' in result.stdout.lower() or 'voice' in result.stdout.lower()

def test_cli_check_no_network():
    """--check validates dependencies without opening audio or network."""
    module = 'voice' if (Path(__file__).resolve().parents[1] / 'voice').exists() else 'voice_layer'
    result = subprocess.run(
        [sys.executable, '-m', module, '--check'],
        capture_output=True, text=True, timeout=10)
    # audio commands pw-record etc. are present on linux or might fail
    assert result.returncode in (0, 1)

def test_cli_status_not_running(tmp_path, monkeypatch):
    """When socket does not exist, status exits with code 1."""
    fake_sock = tmp_path / 'nonexistent.sock'
    monkeypatch.setattr('voice.config.SOCKET_PATH', fake_sock)
    
    from voice.__main__ import main
    monkeypatch.setattr(sys, 'argv', ['jarvis-voice', 'status'])
    rc = main()
    assert rc == 1

def test_cli_status_json_socket(tmp_path, monkeypatch, capsys):
    """Status reads a complete JSON reply larger than one socket chunk."""
    import socket
    import threading
    sock_path = tmp_path / 'control.sock'
    monkeypatch.setattr('voice.config.SOCKET_PATH', sock_path)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_path))
    server.settimeout(3.0)
    server.listen(1)

    def handle():
        try:
            conn, _ = server.accept()
            conn.settimeout(2.0)
            data = conn.recv(1024)
            if data == b'status --json\n':
                conn.sendall((json.dumps({"state": "idle", "items": ["x" * 6000]}) + "\n").encode())
            elif data == b'listen toggle\n':
                conn.sendall(b'{"muted": true}\n')
            conn.close()
        except socket.timeout:
            pass
        finally:
            server.close()

    t = threading.Thread(target=handle)
    t.start()

    from voice.__main__ import main
    monkeypatch.setattr(sys, 'argv', ['jarvis-voice', 'status', '--json'])
    rc = main()
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["items"] == ["x" * 6000]
    t.join()


def test_cli_systemd_commands(monkeypatch):
    """Test that restart, disable, and enable call systemctl with correct args."""
    calls = []
    monkeypatch.setattr('subprocess.call', lambda cmd: calls.append(cmd) or 0)

    from voice.__main__ import main
    monkeypatch.setattr(sys, 'argv', ['jarvis-voice', 'restart'])
    assert main() == 0
    assert calls[-1] == ['systemctl', '--user', 'restart', 'jarvis-voice.service']

    monkeypatch.setattr(sys, 'argv', ['jarvis-voice', 'disable'])
    assert main() == 0
    assert calls[-1] == ['systemctl', '--user', 'disable', '--now', 'jarvis-voice.service']

    monkeypatch.setattr(sys, 'argv', ['jarvis-voice', 'enable'])
    assert main() == 0
    assert calls[-1] == ['systemctl', '--user', 'enable', '--now', 'jarvis-voice.service']


def test_run_honors_configured_model_unless_overridden(monkeypatch):
    from voice.__main__ import main

    monkeypatch.delenv('GEMINI_LIVE_MODEL', raising=False)
    with patch('voice.daemon.main', return_value=0) as run:
        assert main(['run']) == 0
        assert run.call_args.args[0].model is None
        assert main(['run', '--model', 'explicit-model']) == 0
        assert run.call_args.args[0].model == 'explicit-model'


def test_cli_standby_command(tmp_path, monkeypatch):
    import socket
    import threading
    sock_path = tmp_path / 'control.sock'
    monkeypatch.setattr('voice.config.SOCKET_PATH', sock_path)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_path))
    server.settimeout(3.0)
    server.listen(1)

    def handle():
        try:
            conn, _ = server.accept()
            conn.settimeout(2.0)
            data = conn.recv(1024)
            if data == b'standby\n':
                conn.sendall(b'{"standby": true, "status": "standby_requested"}\n')
            conn.close()
        except socket.timeout:
            pass
        finally:
            server.close()

    t = threading.Thread(target=handle)
    t.start()

    from voice.__main__ import main
    rc = main(['standby'])
    assert rc == 0
    t.join()


def test_cli_send_command(tmp_path, monkeypatch):
    import socket
    import threading
    sock_path = tmp_path / 'control.sock'
    monkeypatch.setattr('voice.config.SOCKET_PATH', sock_path)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_path))
    server.settimeout(3.0)
    server.listen(1)

    received = []
    def handle():
        try:
            conn, _ = server.accept()
            conn.settimeout(2.0)
            data = conn.recv(1024)
            received.append(data)
            conn.sendall(b'{"status": "sent", "text": "hello jarvis"}\n')
            conn.close()
        except socket.timeout:
            pass
        finally:
            server.close()

    t = threading.Thread(target=handle)
    t.start()

    from voice.__main__ import main
    rc = main(['send', 'hello', 'jarvis'])
    assert rc == 0
    t.join()
    assert b'send hello jarvis\n' in received


def test_cli_wake_command(tmp_path, monkeypatch):
    import socket
    import threading
    sock_path = tmp_path / 'control.sock'
    monkeypatch.setattr('voice.config.SOCKET_PATH', sock_path)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(sock_path))
    server.settimeout(3.0)
    server.listen(1)

    received = []
    def handle():
        try:
            conn, _ = server.accept()
            conn.settimeout(2.0)
            data = conn.recv(1024)
            received.append(data)
            conn.sendall(b'{"standby": false, "status": "awake"}\n')
            conn.close()
        except socket.timeout:
            pass
        finally:
            server.close()

    t = threading.Thread(target=handle)
    t.start()

    from voice.__main__ import main
    rc = main(['wake'])
    assert rc == 0
    t.join()
    assert b'wake\n' in received


def test_invalid_listen_action_is_rejected_before_connecting():
    from voice.__main__ import main
    with pytest.raises(SystemExit) as result:
        main(['listen', 'invalid-action'])
    assert result.value.code == 2


def test_check_detects_missing_python_dependency(monkeypatch):
    from voice.__main__ import main
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/' + name)
    monkeypatch.setattr('importlib.util.find_spec', lambda name: None if name == 'onnxruntime' else object())
    assert main(['--check']) == 1
