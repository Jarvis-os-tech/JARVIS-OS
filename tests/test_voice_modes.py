import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.fixture
def voice():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    return LiveVoice(Playback(sink='default'))


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['quiet', 'dnd', 'recording', 'meeting', 'gaming', 'privacy'])
async def test_voice_modes_suppress_unsolicited_speech(voice, mode):
    voice.set_voice_mode(mode)
    result = await voice.speak_announcement({'text': 'routine update', 'source': 'desktop'})
    assert result['suppressed'] is True
    assert voice._speak_announcement_queue.empty()


@pytest.mark.asyncio
async def test_dnd_allows_critical_alert_but_other_restricted_modes_do_not(voice):
    voice.set_voice_mode('dnd')
    result = await voice.speak_announcement({'text': 'Critical alert', 'priority': 'critical', 'source': 'desktop'})
    assert result['queued'] is True

    voice.set_voice_mode('quiet')
    result = await voice.speak_announcement({'text': 'Critical alert', 'priority': 'critical', 'source': 'desktop'})
    assert result['suppressed'] is True


@pytest.mark.asyncio
async def test_explicit_speech_remains_available_in_restricted_modes(voice):
    voice.set_voice_mode('meeting')
    result = await voice.speak_announcement({'text': 'Requested response', 'source': 'ipc'})
    assert result['queued'] is True

@pytest.mark.asyncio
async def test_announcement_worker_preserves_critical_and_explicit_modes(voice, monkeypatch):
    delivered = []

    async def announce(text, *, task_event=None, critical=False, explicit=False):
        delivered.append((text, critical, explicit))
        return True

    monkeypatch.setattr(voice, 'announce_background', announce)
    worker = asyncio.create_task(voice._speak_queue_worker())
    try:
        voice.set_voice_mode('dnd')
        assert (await voice.speak_announcement({
            'text': 'Critical alert', 'priority': 'critical', 'source': 'desktop',
        }))['queued']
        await asyncio.wait_for(voice._speak_announcement_queue.join(), 2)

        voice.set_voice_mode('meeting')
        assert (await voice.speak_announcement({
            'text': 'Requested response', 'source': 'ipc',
        }))['queued']
        await asyncio.wait_for(voice._speak_announcement_queue.join(), 2)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)

    assert delivered == [
        ('Critical alert', True, False),
        ('Requested response', False, True),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['meeting', 'privacy'])
async def test_explicit_reply_bypasses_proactive_admission_in_restricted_modes(voice, monkeypatch, mode):
    voice.set_voice_mode(mode)
    voice.connected = True
    voice._session = SimpleNamespace(send_client_content=AsyncMock())
    monkeypatch.setattr('voice.background.proactive_allowed', AsyncMock(return_value=False))

    assert await voice.announce_background('Requested reply', explicit=True)
    voice._session.send_client_content.assert_awaited_once()


@pytest.mark.asyncio
async def test_background_speech_is_suppressed_in_restricted_modes(voice):
    voice.set_voice_mode('quiet')
    voice._session = SimpleNamespace()
    assert await voice.announce_background('Routine update') is False


@pytest.mark.asyncio
async def test_privacy_blocks_capture_controls_until_exit(voice):
    voice.set_voice_mode('privacy')
    assert voice.set_muted(False) is True
    with pytest.raises(RuntimeError, match='Privacy'):
        await voice.set_dictation_mode(True)
    voice.set_voice_mode('normal')
    assert voice.muted is True


def test_privacy_mutes_capture_and_disables_vision_without_unmuting_on_exit(voice):
    voice.set_vision_mode = lambda mode: setattr(voice, 'vision_mode', mode) or mode
    voice.set_voice_mode('privacy')
    assert voice.muted is True
    assert voice.vision_mode == 'off'

    voice.set_voice_mode('normal')
    assert voice.muted is True
    assert voice.vision_mode == 'off'


@pytest.mark.parametrize('mode', ['quiet', 'dnd', 'recording', 'meeting', 'gaming', 'normal'])
def test_non_privacy_modes_do_not_change_microphone_mute(voice, mode):
    voice.set_muted(False)
    voice.set_voice_mode(mode)
    assert voice.muted is False


def test_privacy_vision_gate_requires_explicit_mode_exit(voice):
    voice.set_voice_mode('privacy')
    with pytest.raises(RuntimeError, match='Privacy'):
        voice.set_vision_mode('screen')
    voice.set_voice_mode('normal')
    voice.set_vision_mode = lambda mode: setattr(voice, 'vision_mode', mode) or mode
    assert voice.set_vision_mode('screen') == 'screen'


@pytest.mark.asyncio
async def test_voice_mode_ipc_status_and_transition(voice):
    from voice.ipc import ControlServer

    server = ControlServer(status_provider=voice.status, voice_mode_cb=voice.set_voice_mode)
    status = json.loads(await server._dispatch('mode status'))
    assert status['voice_mode'] == 'normal'
    changed = json.loads(await server._dispatch('mode meeting'))
    assert changed['voice_mode'] == 'meeting'
    assert voice.status()['mode'] == 'conversation'
    assert 'voice_mode=meeting' in server._dispatch('status')


def test_voice_mode_is_persisted_and_privacy_restores_muted(tmp_path, monkeypatch):
    from voice import config, daemon
    from voice.ipc import ControlServer

    state_file = tmp_path / 'state.json'
    monkeypatch.setattr(config, 'STATE_FILE', state_file)
    server = ControlServer()
    server.broadcast_state({'voice_mode': 'privacy', 'muted': True, 'mode': 'conversation'})
    persisted = json.loads(state_file.read_text())
    assert persisted['voice_mode'] == 'privacy'
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    assert daemon._startup_muted(config.Config(autostart_listening=True)) is True
    assert persisted['mode'] == 'conversation'
