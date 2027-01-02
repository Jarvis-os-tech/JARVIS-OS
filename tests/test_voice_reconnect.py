import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_opening_handshake_timeout_is_bounded_and_does_not_yield_session(monkeypatch):
    from voice import daemon

    @asynccontextmanager
    async def connect(**kwargs):
        await asyncio.sleep(1)
        yield object()

    monkeypatch.setattr(daemon, 'CONNECT_TIMEOUT_SECONDS', 0.01)
    client = SimpleNamespace(live=SimpleNamespace(connect=connect))
    with pytest.raises(TimeoutError):
        async with daemon.connect_session(client):
            pytest.fail('session became available despite handshake timeout')


def test_reconnect_failure_state_does_not_replay_user_content_or_secrets(tmp_path, monkeypatch):
    from voice import config
    from voice.ipc import ControlServer

    state_file = tmp_path / 'state.json'
    monkeypatch.setattr(config, 'STATE_FILE', state_file)
    server = ControlServer(socket_path=tmp_path / 'voice.sock')
    server.broadcast_state({
        'muted': True,
        'standby': True,
        'local_wake': False,
        'mode': 'conversation',
        'mute_provenance': 'explicit',
        'dictation': {'last_text': 'private phrase'},
        'error': 'provider key=secret-value',
        'desktop_context': 'private window title',
    })

    server.broadcast_state({'vision_mode':'camera'})
    state = json.loads(state_file.read_text())
    assert set(state) == {
        'muted', 'standby', 'local_wake', 'mode', 'mute_provenance', 'status_written_at',
    }
    assert state['muted'] is True
    assert state['standby'] is True
    assert state['mute_provenance'] == 'explicit'
    assert isinstance(state['status_written_at'], (int, float))
    persisted = state_file.read_text()
    assert 'private phrase' not in persisted
    assert 'secret-value' not in persisted


def test_startup_restores_standby_as_muted_without_unmuting(tmp_path, monkeypatch):
    from voice import config, daemon

    state_file = tmp_path / 'state.json'
    state_file.write_text(json.dumps({
        'muted': False, 'standby': True, 'local_wake': True,
        'mode': 'conversation', 'mute_provenance': 'explicit',
    }))
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    monkeypatch.setattr(config, 'STATE_FILE', state_file)

    settings = config.Config(autostart_listening=True)
    assert daemon._startup_muted(settings)
    assert daemon._startup_mute_provenance(settings) == 'explicit'
    assert daemon._startup_state()['standby'] is True


@pytest.mark.parametrize('raw', [b'null', b'["muted"]', b'\xff', b'{"muted":false,"voice_mode":[]}'])
def test_invalid_state_keeps_microphone_muted_and_next_update_repairs_file(tmp_path, monkeypatch, raw):
    from voice import config, daemon, ipc

    path = tmp_path / 'state.json'
    path.write_bytes(raw)
    monkeypatch.setattr(config, 'STATE_FILE', path)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    assert daemon._startup_muted(config.Config(autostart_listening=True))
    ipc.ControlServer().broadcast_state({'muted': True, 'state': 'muted'})
    assert json.loads(path.read_text())['muted'] is True
