"""Regression checks for proactive daemon IPC protocol and lifecycle."""
import argparse
import asyncio
import json

import pytest

import kernel.ipc as kernel_ipc
import proactive_daemon.__main__ as daemon_cli
import proactive_daemon.config as daemon_config
from kernel.ipc import open_user_connection
from proactive_daemon.core import ProactiveDaemon


def test_daemon_ipc_status_tick_shutdown_and_socket_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    socket_path = tmp_path / "jarvis-proactive" / "control.sock"
    folder = tmp_path / "config/jarvis"
    folder.mkdir(parents=True)
    (folder / "proactive.toml").write_text("tick_interval_seconds = 17\nsystem_watch_interval_seconds = 8\n")

    async def exercise():
        daemon = ProactiveDaemon(daemon_config.default_state_dir())
        await daemon.initialize()
        replies = {}
        try:
            for command in ("status", "tick", "bogus", "shutdown"):
                reader, writer = await open_user_connection(socket_path)
                writer.write((json.dumps({"command": command}) + "\n").encode())
                await writer.drain()
                replies[command] = json.loads((await reader.readline()).decode())
                writer.close()
                await writer.wait_closed()
            await asyncio.sleep(0.05)
        finally:
            await daemon.close()
        return replies

    replies = asyncio.run(exercise())
    assert replies["status"]["status"] == "ok"
    assert replies["status"]["running"] is True
    assert replies["status"]["tick_interval"] == 17
    assert replies["status"]["system_watch_interval"] == 8
    assert (tmp_path / "state/jarvis/proactive").is_dir()
    assert replies["tick"]["status"] == "ok"
    assert replies["bogus"]["status"] == "error"
    assert replies["shutdown"]["status"] == "ok"
    assert not socket_path.exists()


def test_cli_sends_json_command_frame(monkeypatch, tmp_path, capsys):
    sent = []

    class FakeSocket:
        def __init__(self, reply: bytes):
            self.reply = reply

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def sendall(self, data):
            sent.append(data)

        def recv(self, size):
            return self.reply

    monkeypatch.setattr(daemon_config, "_default_socket_path", lambda: tmp_path)
    monkeypatch.setattr(
        kernel_ipc,
        "user_socket",
        lambda path, timeout: FakeSocket(b'{"status": "ok", "running": true}\n'),
    )
    args = argparse.Namespace(command="status", json=False)
    assert daemon_cli._ipc_command(args) == 0
    assert json.loads(sent[0].decode()) == {"command": "status"}
    assert '"running": true' in capsys.readouterr().out


def test_config_socket_path_uses_xdg_runtime_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert daemon_config._default_socket_path() == tmp_path / "jarvis-proactive" / "control.sock"


@pytest.mark.parametrize("setting", ["tick_interval_seconds = nan", "system_watch_interval_seconds = 0",
                                    "battery_critical_threshold = 22", "disk_recover_threshold = 3",
                                    "memory_low_threshold = true", 'socket_path = "/tmp/shared"'])
def test_bad_monitor_preferences_are_rejected(tmp_path, monkeypatch, setting):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "jarvis").mkdir()
    (tmp_path / "jarvis/proactive.toml").write_text(setting)
    with pytest.raises(ValueError):
        daemon_config.load_config()
