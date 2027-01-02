import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from voice.config import Config
from voice.daemon import LiveVoice
from voice.decision_router import DecisionResult
from voice.local_speech import LocalSpeechConfig, WhistleClient, app_names, command_for
from voice.playback import Playback
from voice.speech import GateFrame


@pytest.mark.parametrize('text,expected', [
    ('Jarvis, please volume down.', ('system_control', {'action': 'volume_adjust', 'value': -5})),
    ('set brightness to 40 percent', ('system_control', {'action': 'brightness_set', 'value': 40})),
    ('switch to workspace two', ('system_control', {'action': 'workspace_switch', 'workspace': '2'})),
    ('Open Firefox', ('launch_app', {'app': 'firefox'})),
    ('stop talking', ('stop', {})),
    ('go to standby', ('enter_standby', {})),
    ('orbit disappear', ('orbit_visibility', {'visible': False})),
    ('orbit appear', ('orbit_visibility', {'visible': True})),
    ('disappear', None),
    ('appear', None),
    ('close window', ('system_control', {'action': 'window_close'})),
    ('close this window', ('system_control', {'action': 'window_close'})),
    ('fullscreen', ('system_control', {'action': 'window_fullscreen'})),
    ('minimize this window', ('system_control', {'action': 'window_minimize'})),
    ('focus kitty', ('system_control', {'action': 'window_focus', 'target': 'kitty'})),
    ('workspace back', ('system_control', {'action': 'workspace_back'})),
    ('previous workspace', ('system_control', {'action': 'workspace_back'})),
    ('move window to workspace three', ('move_window_to_workspace', {'workspace': 3})),
    ('move this window to workspace 4', ('move_window_to_workspace', {'workspace': 4})),
    ('take a screenshot', ('take_screenshot', {'region': 'full'})),
    ('screenshot active window', ('take_screenshot', {'region': 'active'})),
    ('lock screen', ('lock_screen', {})),
    ('reboot my laptop', ('restart_system', {})),
    ('restart the computer', ('restart_system', {})),
    ('shut down my pc', ('shutdown_system', {})),
    ('do not reboot my laptop', None),
    ('should I reboot my laptop?', None),
    ('proceed with reboot', None),
    ('play music', ('system_control', {'action': 'media_play'})),
    ('pause music', ('system_control', {'action': 'media_pause'})),
    ('next track', ('system_control', {'action': 'media_next'})),
    ('previous track', ('system_control', {'action': 'media_previous'})),
    ('switch audio output to headphones', ('audio_set_device', {'device': 'headphones', 'kind': 'output', 'move_streams': True})),
    ('switch microphone to usb mic', ('audio_set_device', {'device': 'usb mic', 'kind': 'input', 'move_streams': True})),
    ('do not lock screen', None),
    ('do not close window', None),
    ('move window to workspace eleven', None),
    ('take a screenshot on my phone', None),
    ('do not open Firefox', None), ('open Firefox and delete documents', None),
    ('could you explain volume down', None), ('set volume to 999', None),
    ('set brightness to 0', None), ('shutdown', None), ('open arbitrary-program', None),
    ('DNS servers', ('capability_run', {'capability': 'network.dns'})),
    ('Jarvis, DNS servers', ('capability_run', {'capability': 'network.dns'})),
    ('what time is it?', ('system_query', {'topic': 'time'})),
    ('what time is it in Asia/Kolkata?', ('system_query', {'topic': 'time', 'time_zone': 'Asia/Kolkata'})),
    ('What time is it in New York?', ('system_query', {'topic': 'time', 'time_zone': 'America/New_York'})),
    ('What time is it in Tokyo?', ('system_query', {'topic': 'time', 'time_zone': 'Asia/Tokyo'})),
    ('What’s the battery level?', ('system_query', {'topic': 'battery'})),
    ('Open my default browser.', ('launch_app', {'app': 'browser'})),
    ('Stop looking.', ('control_vision_mode', {'mode': 'off', 'action': 'stop'})),
    ('Do not stop looking.', None),
    ('Open my default browser and send a message', None),
])
def test_exact_commands_only(text, expected):
    assert command_for(text, {'firefox': 'firefox'}) == expected


@pytest.mark.asyncio
async def test_dns_query_uses_network_capability_and_speaks_readback():
    voice = instance('DNS servers')
    voice.skills.execute = AsyncMock(return_value='{"servers":[{"server":"192.0.2.1"}]}')
    voice.local_router = NS(ready=True, synthesize=AsyncMock(return_value=b'\x01\x00' * 480))
    token = (voice.gate.accepted_turns, voice.player.generation)
    assert await voice._try_local_command(bytes(640), token)
    voice.skills.execute.assert_awaited_once_with('capability_run', {'capability': 'network.dns'})
    voice.local_router.synthesize.assert_awaited_once_with('DNS servers: 192.0.2.1.')


def test_ambiguous_application_name_is_not_routed():
    assert 'editor' not in app_names([('a', 'Editor; Text'), ('b', 'Editor; Code')])


def instance(text='volume down'):
    skills = NS(execute=AsyncMock(return_value='{"ok":true,"status":"completed"}'))
    voice = LiveVoice(Playback('test'), config=Config(auto_vad=False), skills=skills)
    voice.decision_router.evaluate = AsyncMock(
        return_value=DecisionResult(is_for_jarvis=True, ack_clip='none', route='gemini_live')
    )
    voice.local_speech = NS(ready=True, config=LocalSpeechConfig(enabled=True),
                            transcribe=AsyncMock(return_value=text))
    voice._reply_authorized = True
    voice._local_apps = {'firefox': 'firefox'}
    return voice


async def short_turn(voice, session):
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(bytes(640), opened=True), 0))
    queue.put_nowait((GateFrame(bytes(640), closed=True), 0))
    worker = asyncio.create_task(voice._send_frames(session, queue))
    return worker


@pytest.mark.asyncio
async def test_local_action_never_reaches_cloud():
    voice = instance()
    session = NS(send_realtime_input=AsyncMock())
    worker = await short_turn(voice, session)
    try:
        async with asyncio.timeout(2):
            while voice.last_local_outcome is None:
                await asyncio.sleep(0)
        voice.skills.execute.assert_awaited_once_with('system_control', {'action': 'volume_adjust', 'value': -5})
        session.send_realtime_input.assert_not_awaited()
        assert not voice._reply_authorized
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_local_pronunciation_changes_only_speech_not_input_or_window_target(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    config = tmp_path / 'jarvis-voice'
    config.mkdir()
    (config / 'pronunciations.json').write_text('{"kitty": "కిట్టీ"}', encoding='utf-8')
    voice = instance('focus kitty')
    voice.local_router = NS(ready=True, synthesize=AsyncMock(return_value=b''))
    token = (voice.gate.accepted_turns, voice.player.generation)
    assert await voice._try_local_command(bytes(640), token)
    voice.skills.execute.assert_awaited_once_with('system_control', {'action': 'window_focus', 'target': 'kitty'})
    assert voice._last_turn_text == 'focus kitty'
    voice.local_router.synthesize.assert_awaited_once_with('Focused కిట్టీ.')


def test_pronunciation_allows_zwj_zwnj_and_rejects_controls(tmp_path, monkeypatch):
    from voice.pronunciation import speech_text

    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    config = tmp_path / 'jarvis-voice'
    config.mkdir()
    (config / 'pronunciations.json').write_text('{"term": "అ\u200cర\u200d"}', encoding='utf-8')
    assert speech_text('say term') == 'say అ\u200cర\u200d'
    (config / 'pronunciations.json').write_text('{"term": "bad\\u0007"}', encoding='utf-8')
    assert speech_text('say term') == 'say term'


@pytest.mark.parametrize('text,expected', [
    ('Reopen the result card.', True),
    ("Don't reopen the result card.", False),
    ('Do not ever reopen that card.', False),
    ('Show the result card, not reopen it.', False),
])
def test_reopen_gate_rejects_negation(text, expected):
    assert LiveVoice._requests_reopen(text) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize('text', ['tell me a story', None])
async def test_unmatched_or_uncertain_short_speech_forwards_original_audio_once(text):
    voice = instance(text)
    finished = asyncio.Event()
    sent = []
    async def send(**kwargs):
        sent.append(kwargs)
        if 'activity_end' in kwargs:
            finished.set()
    worker = await short_turn(voice, NS(send_realtime_input=send))
    try:
        await asyncio.wait_for(finished.wait(), 2)
        assert [next(iter(item)) for item in sent] == ['activity_start', 'audio', 'audio', 'activity_end']
        voice.skills.execute.assert_not_awaited()
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_long_speech_starts_cloud_streaming_before_turn_ends():
    voice = instance()
    voice.local_speech.config.max_command_seconds = .02
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(bytes(640), opened=True), 0))
    queue.put_nowait((GateFrame(bytes(640)), 0))
    sent = asyncio.Event()
    async def send(**kwargs):
        if 'audio' in kwargs:
            sent.set()
    worker = asyncio.create_task(voice._send_frames(NS(send_realtime_input=send), queue))
    try:
        await asyncio.wait_for(sent.wait(), 2)
        voice.local_speech.transcribe.assert_not_awaited()
        voice.skills.execute.assert_not_awaited()
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_offline_short_command_uses_same_executor():
    voice = instance()
    worker = await short_turn(voice, None)
    try:
        async with asyncio.timeout(2):
            while voice.last_local_outcome is None:
                await asyncio.sleep(0)
        voice.skills.execute.assert_awaited_once()
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_stale_decode_does_not_execute_after_new_turn():
    voice = instance()
    async def decode(pcm):
        voice.gate.accepted_turns += 1
        return 'volume down'
    voice.local_speech.transcribe = decode
    assert await voice._try_local_command(bytes(640), (0, 0))
    voice.skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_action_is_consumed_without_cloud_retry():
    voice = instance()
    voice.skills.execute.side_effect = RuntimeError('execution uncertain')
    assert await voice._try_local_command(bytes(640), (0, 0))
    assert voice.last_local_outcome == 'failed'
    voice.skills.execute.assert_awaited_once()

@pytest.mark.asyncio
async def test_orbit_visibility_command_toggles_broadcast_state():
    voice = instance('orbit disappear')
    voice.broadcast = Mock()
    assert await voice._try_local_command(bytes(640), (0, 0))
    assert voice.orbit_visible is False
    assert voice.broadcast.call_args.args[0]['orbit_visible'] is False
    voice.skills.execute.assert_not_awaited()

    voice = instance('orbit appear')
    voice.broadcast = Mock()
    assert await voice._try_local_command(bytes(640), (0, 0))
    assert voice.orbit_visible is True
    assert voice.broadcast.call_args.args[0]['orbit_visible'] is True


# Verify that when tools are disabled in configuration, local offline commands are bypassed
@pytest.mark.asyncio
async def test_disabled_tools_also_disable_local_actions():
    voice = instance()
    voice.config.enable_tools = False
    assert not await voice._try_local_command(bytes(640), (0, 0))
    voice.skills.execute.assert_not_awaited()


# Verify that muted state or active standby prevents local transcription and execution
@pytest.mark.asyncio
@pytest.mark.parametrize('private', ['muted', 'standby'])
async def test_private_modes_do_not_transcribe_local_audio(private):
    voice = instance()
    if private == 'muted':
        voice.muted = True
    else:
        voice.standby._requested.set()
    assert await voice._try_local_command(bytes(640), (0, 0))
    voice.local_speech.transcribe.assert_not_awaited()
    voice.skills.execute.assert_not_awaited()


# Verify that general conversational speech is forwarded to cloud streaming after early prefix check
@pytest.mark.asyncio
async def test_ordinary_speech_streams_early_without_waiting_for_turn_end():
    voice = instance('what time')
    queue = asyncio.Queue()
    for i in range(40):
        queue.put_nowait((GateFrame(bytes(640), opened=i == 0), 0))
    sent = asyncio.Event()
    async def send(**kwargs):
        if 'audio' in kwargs:
            sent.set()
    worker = asyncio.create_task(voice._send_frames(NS(send_realtime_input=send), queue))
    try:
        await asyncio.wait_for(sent.wait(), 2)
        voice.skills.execute.assert_not_awaited()
        voice.local_speech.transcribe.assert_awaited_once()
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_native_timeout_kills_worker_and_returns_to_cloud_path():
    client = WhistleClient(LocalSpeechConfig(enabled=True, decode_timeout=.05))
    stopped = asyncio.Event()
    async def forever():
        await asyncio.Event().wait()
    process = NS(stdin=NS(write=lambda data: None, drain=AsyncMock()),
                 stdout=NS(readline=forever), returncode=None,
                 kill=stopped.set, wait=AsyncMock())
    client.process, client.ready = process, True
    assert await asyncio.wait_for(client.transcribe(bytes(640)), .2) is None
    assert stopped.is_set()
    assert not client.ready


@pytest.mark.asyncio
async def test_low_confidence_words_cannot_run_a_command():
    client = WhistleClient(LocalSpeechConfig(enabled=True))
    client.process = NS(stdin=NS(write=lambda data: None, drain=AsyncMock()),
                        stdout=NS(readline=AsyncMock(return_value=b'{"text":"volume down","words":[{"probability":0.3}]}\n')))
    client.ready = True
    assert await client.transcribe(bytes(640)) is None


@pytest.mark.asyncio
async def test_cancellation_does_not_abandon_an_admitted_action():
    voice = instance()
    admitted, finish = asyncio.Event(), asyncio.Event()
    async def action(*args):
        admitted.set()
        await finish.wait()
        return '{"ok":true}'
    voice.skills.execute.side_effect = action
    worker = asyncio.create_task(voice._try_local_command(bytes(640), (0, 0)))
    await admitted.wait()
    worker.cancel()
    await asyncio.sleep(0)
    assert not worker.done()
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await worker
    voice.skills.execute.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('words,reading', [('What time is it in Tokyo?', '12:35 JST'),
                                           ('What’s the battery level?', 'BAT0: 65% (Discharging)')])
async def test_local_queries_speak_the_actual_reading(words, reading):
    voice = instance(words)
    voice.skills.execute.return_value = reading
    voice.local_router = NS(ready=True, synthesize=AsyncMock(return_value=b'\x01\x00' * 480))
    assert await voice._try_local_command(bytes(640), (0, 0))
    voice.local_router.synthesize.assert_awaited_once_with(reading)
