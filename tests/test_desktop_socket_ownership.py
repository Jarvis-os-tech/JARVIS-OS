import asyncio
import json
import os
import socket
import struct
from unittest.mock import Mock, patch

import pytest

from kernel.ipc import JarvisIPCServer
from voice import ipc


def test_widget_publisher_preserves_live_socket_and_replacement(tmp_path):
    from widgets.publisher import _publisher_socket

    path = tmp_path / 'widgets.sock'
    with _publisher_socket(path):
        with pytest.raises(RuntimeError, match='already running'), _publisher_socket(path):
            pytest.fail('second publisher replaced the first')
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(path))
        path.unlink()
        path.write_text('replacement')
    with pytest.raises(PermissionError), _publisher_socket(path):
        pytest.fail('publisher replaced an ordinary file')
    assert path.read_text() == 'replacement'


def test_widget_publisher_recovers_dead_socket(tmp_path):
    from widgets.publisher import _publisher_socket

    path = tmp_path / 'widgets.sock'
    with socket.socket(socket.AF_UNIX) as stale:
        stale.bind(str(path))
    with _publisher_socket(path):
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(path))
    assert not path.exists()


@pytest.mark.asyncio
async def test_core_second_server_preserves_running_socket(tmp_path):
    path = tmp_path / 'kernel.sock'
    first = JarvisIPCServer(path, status_provider=lambda: {'connected': True})
    second = JarvisIPCServer(path)
    await first.start()
    try:
        with pytest.raises(RuntimeError, match='already running'):
            await second.start()
        await second.close()
        reader, writer = await asyncio.open_unix_connection(str(path))
        writer.write(b'{"command":"status"}\n')
        await writer.drain()
        assert json.loads(await reader.readline())['connected']
        writer.close()
        await writer.wait_closed()
    finally:
        await first.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['core', 'voice', 'speak'])
async def test_foreign_peer_is_closed_before_sending_a_command(tmp_path, monkeypatch, kind):
    primary = tmp_path / 'control.sock'
    speak = tmp_path / 'speak.sock'
    monkeypatch.setattr(ipc, 'SPEAK_SOCKET_PATH', speak)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    server = JarvisIPCServer(primary) if kind == 'core' else ipc.ControlServer(primary)
    await server.start()
    try:
        # Keep the real kernel credentials; change only the expected UID.
        other_uid = os.getuid() ^ 1
        monkeypatch.setattr(os, 'getuid', lambda: other_uid)
        reader, writer = await asyncio.open_unix_connection(str(speak if kind == 'speak' else primary))
        try:
            assert await asyncio.wait_for(reader.read(1), 1) == b''
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.close()


@pytest.mark.asyncio
async def test_core_preserves_regular_control_path(tmp_path):
    path = tmp_path / 'kernel.sock'
    path.write_text('keep')
    server = JarvisIPCServer(path)
    with pytest.raises(PermissionError):
        await server.start()
    await server.close()
    assert path.read_text() == 'keep'


@pytest.mark.asyncio
async def test_voice_non_owner_preserves_speak_socket(tmp_path, monkeypatch):
    speak = tmp_path / 'speak.sock'
    monkeypatch.setattr(ipc, 'SPEAK_SOCKET_PATH', speak)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    first = ipc.ControlServer(tmp_path / 'first.sock', status_provider=lambda: {'owner': 'first'})
    second = ipc.ControlServer(tmp_path / 'second.sock')
    await first.start()
    try:
        await second.start()
        await second.close()
        reader, writer = await asyncio.open_unix_connection(str(speak))
        writer.write(b'status --json\n')
        await writer.drain()
        assert json.loads(await reader.readline())['owner'] == 'first'
        writer.close()
        await writer.wait_closed()
    finally:
        await first.close()


@pytest.mark.asyncio
async def test_voice_preserves_existing_legacy_path(tmp_path, monkeypatch):
    primary = tmp_path / 'voice.sock'
    legacy = tmp_path / 'jarvis.sock'
    legacy.write_text('keep')
    monkeypatch.setattr(ipc, 'SOCKET_PATH', primary)
    monkeypatch.setattr(ipc, 'SPEAK_SOCKET_PATH', tmp_path / 'speak.sock')
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    server = ipc.ControlServer(primary)
    await server.start()
    await server.close()
    assert legacy.read_text() == 'keep'


@pytest.mark.asyncio
async def test_concurrent_core_start_keeps_one_owner(tmp_path):
    path = tmp_path / 'kernel.sock'
    servers = [JarvisIPCServer(path), JarvisIPCServer(path)]
    try:
        results = await asyncio.gather(*(server.start() for server in servers), return_exceptions=True)
        assert sum(result is None for result in results) == 1
        loser = servers[next(i for i, result in enumerate(results) if isinstance(result, Exception))]
        await loser.close()
        reader, writer = await asyncio.open_unix_connection(str(path))
        writer.write(b'{"command":"status"}\n')
        await writer.drain()
        assert json.loads(await reader.readline())['status'] == 'ok'
        writer.close()
        await writer.wait_closed()
    finally:
        for server in servers:
            await server.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['core', 'voice', 'speak'])
async def test_shutdown_preserves_replaced_socket_path(tmp_path, monkeypatch, kind):
    primary = tmp_path / 'control.sock'
    speak = tmp_path / 'speak.sock'
    monkeypatch.setattr(ipc, 'SPEAK_SOCKET_PATH', speak)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    server = JarvisIPCServer(primary) if kind == 'core' else ipc.ControlServer(primary)
    path = speak if kind == 'speak' else primary
    await server.start()
    path.unlink()
    path.write_text('replacement')
    await server.close()
    assert path.read_text() == 'replacement'


@pytest.mark.parametrize('same_uid', [True, False])
def test_session_authenticates_accepted_socket_before_dispatch(tmp_path, monkeypatch, same_uid):
    from control import session

    monkeypatch.setattr(session, 'RUNTIME_DIR', tmp_path)
    monkeypatch.setattr(session, 'SOCKET_PATH', tmp_path / 'control.sock')
    handler = Mock(return_value='ack')
    server = session.ControlServer(handler)
    peer, client = socket.socketpair()
    with peer, client:
        client.settimeout(1)
        client.sendall(b'confirm')
        if not same_uid:
            other_uid = os.getuid() ^ 1
            monkeypatch.setattr(os, 'getuid', lambda: other_uid)
        with patch.object(socket.socket, 'accept', side_effect=[(peer, None), OSError()]):
            server._serve()
        if same_uid:
            handler.assert_called_once_with('confirm')
            assert client.recv(3) == b'ack'
        else:
            handler.assert_not_called()
        assert peer.fileno() == -1


def test_desktop_clients_never_send_to_a_foreign_peer(tmp_path, monkeypatch):
    from control import privileged, session
    from control.bridge import service as bridge
    from foundation import status
    from kernel.system_monitor import JarvisVoiceSpeaker
    from voice import config
    from voice.__main__ import main

    path = tmp_path / 'jarvis' / 'control.sock'
    path.parent.mkdir()
    path.touch()
    monkeypatch.setattr(session, 'SOCKET_PATH', path)
    monkeypatch.setattr(config, 'SOCKET_PATH', path)
    monkeypatch.setattr(status, 'RUNTIME', tmp_path)
    monkeypatch.setattr(bridge, 'SPEAK_SOCKET_PATH', path)
    monkeypatch.setattr(privileged, 'SPEAK_SOCK', path)
    monkeypatch.setattr(privileged, 'CONTROL_SOCK', path)
    speaker = JarvisVoiceSpeaker(path)
    with patch('kernel.ipc.socket.socket') as factory:
        peer = factory.return_value.__enter__.return_value
        peer.getsockopt.return_value = struct.pack('iII', os.getpid(), os.getuid() ^ 1, os.getgid())
        peer.recv.return_value = b'{"status":"ok","connected":true}\n'
        assert not session.daemon_running()
        with pytest.raises(PermissionError):
            session.send_control('confirm')
        assert main(['send', 'private message']) == 1
        assert status._voice_reply() is None
        assert not speaker.is_available()
        assert not speaker.speak_alert('private alert')
        assert privileged.get_voice_listening_muted() is None
        assert not privileged.set_voice_listening_paused(True)
        privileged.speak_explanation('private reason')
        bridge.speak_alert('private alert')
        peer.sendall.assert_not_called()
        peer.recv.assert_not_called()
        peer.makefile.assert_not_called()
    assert path.exists()


@pytest.mark.asyncio
async def test_async_clients_close_foreign_connections_without_sending(tmp_path, monkeypatch):
    from department_agents.cli_agent import service
    from scripts import ctl
    from voice import os_speaker

    path = tmp_path / 'peer.sock'
    monkeypatch.setattr(service, 'socket_path', lambda: path)
    monkeypatch.setattr(os_speaker, 'SPEAK_SOCKET', path)
    monkeypatch.setattr(os_speaker, 'CONTROL_SOCKET', tmp_path / 'absent.sock')
    received = asyncio.Queue()

    async def capture(reader, writer):
        try:
            received.put_nowait(await reader.readline())
        finally:
            writer.close()

    server = await asyncio.start_unix_server(capture, str(path))
    async with server:
        other_uid = os.getuid() ^ 1
        monkeypatch.setattr(os, 'getuid', lambda: other_uid)
        with pytest.raises(ValueError, match='identity'):
            await service.request('plan', {'request': 'private task'})
        assert await asyncio.wait_for(received.get(), 1) == b''
        with pytest.raises(ConnectionError):
            await ctl.send_command(path, {'command': 'interrupt'})
        assert await asyncio.wait_for(received.get(), 1) == b''
        assert await ctl.subscribe_stream(path, 1) == 1
        assert await asyncio.wait_for(received.get(), 1) == b''
        assert not await os_speaker.SpeechClient().speak('private alert')
        assert await asyncio.wait_for(received.get(), 1) == b''
