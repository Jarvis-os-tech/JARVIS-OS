"""Tests for voice_layer.daemon module."""
import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest


def test_daemon_imports():
    from voice.daemon import LiveVoice, live_config
    assert LiveVoice is not None
    assert callable(live_config)


def test_live_config_produces_valid_dict():
    from voice.daemon import live_config
    config = live_config(voice='Aoede')
    assert config['response_modalities'] == ['AUDIO']
    assert 'system_instruction' in config
    assert 'realtime_input_config' in config
    assert config['realtime_input_config']['automatic_activity_detection']['disabled'] is False
    assert config['realtime_input_config']['automatic_activity_detection']['silence_duration_ms'] == 350
    assert config['realtime_input_config']['automatic_activity_detection']['prefix_padding_ms'] == 100
    assert config['speech_config']['voice_config']['prebuilt_voice_config']['voice_name'] == 'Aoede'
    assert 'language_code' not in config['speech_config']
    assert 'language_codes' not in config['input_audio_transcription']
    assert 'None attached yet' in config['system_instruction']
    assert 'LANGUAGE & ACCENT ROBUSTNESS' in config['system_instruction']


def test_explicit_speech_locale_and_transcription_hints_still_work():
    from voice.config import Config
    from voice.daemon import live_config

    payload = live_config(config=Config(language='en-IN', language_codes=['en-IN', 'hi-IN']))
    assert payload['speech_config']['language_code'] == 'en-IN'
    assert payload['input_audio_transcription']['language_codes'] == ['en-IN', 'hi-IN']


def test_live_config_dynamic_capabilities_with_tools():
    from voice.daemon import live_config
    tools = [{'function_declarations': [{'name': 'set_volume'}, {'name': 'tile_window'}]}]
    config = live_config(voice='Puck', tools=tools)
    assert config['tools'] == tools
    assert 'set_volume, tile_window' in config['system_instruction']
    assert 'CURRENT ATTACHED OS TOOLS (2 available)' in config['system_instruction']


def test_live_config_keeps_phone_requests_off_pc_desktop():
    from voice.daemon import live_config
    instruction = live_config()['system_instruction']
    assert 'Never substitute a PC desktop action for a phone-targeted request' in instruction
    assert 'telephony tools remain available' in instruction


def test_live_voice_status():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    player = Playback(sink='default')
    voice = LiveVoice(player)
    status = voice.status()
    assert 'state' in status
    assert status['state'] in ('connecting', 'speaking', 'listening', 'thinking', 'idle')
    assert 'muted' in status
    assert 'model' in status
    assert status['automatic_barge_in'] is False


def test_live_voice_mute_does_not_interrupt_speech():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    player = Playback(sink='default')
    voice = LiveVoice(player)
    assert not voice.muted
    voice._reply_authorized = voice._waiting = True
    player.enqueue(b'\x01\x00' * 480)
    generation = player.generation

    voice.set_muted(True)
    assert voice.muted
    assert voice.status()['muted'] is True
    assert not player.queue.empty() and player.queued_bytes > 0
    assert player.generation == generation
    assert voice._reply_authorized and voice._waiting

    voice.set_muted(False)
    assert not voice.muted
    assert voice.status()['muted'] is False


@pytest.mark.asyncio
async def test_live_voice_handle_audio_and_turn():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    player = Playback(sink='default')
    voice = LiveVoice(player)
    voice.connected = True
    voice._reply_authorized = True

    # Simulate server event with model turn audio
    event = SimpleNamespace(
        session_resumption_update=None,
        server_content=SimpleNamespace(
            interrupted=False,
            turn_complete=False,
            input_transcription=None,
            output_transcription=None,
            model_turn=SimpleNamespace(
                parts=[SimpleNamespace(
                    inline_data=SimpleNamespace(
                        data=b'\x01\x00' * 480,
                        mime_type='audio/pcm;rate=24000',
                    )
                )]
            ),
        ),
        go_away=None,
        tool_call_cancellation=None,
        tool_call=None,
    )

    await voice.handle(event)
    assert voice.provider_audio_bytes == 960
    assert player.queued_bytes == 960

    # Turn complete
    complete_event = SimpleNamespace(
        session_resumption_update=None,
        server_content=SimpleNamespace(
            interrupted=False,
            turn_complete=True,
            input_transcription=None,
            output_transcription=None,
            model_turn=None,
        ),
        go_away=None,
        tool_call_cancellation=None,
        tool_call=None,
    )
    await voice.handle(complete_event)
    assert not voice._reply_authorized


@pytest.mark.asyncio
async def test_live_voice_send_greeting():
    """send_greeting triggers an initial user turn prompt on session start."""
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    player = Playback(sink='default')
    voice = LiveVoice(player, greet_on_start=True)
    assert not voice._greeted

    sent_turns = []
    fake_session = AsyncMock()
    fake_session.send_client_content = AsyncMock(side_effect=lambda turns, turn_complete: sent_turns.extend(turns))

    await voice.send_greeting(fake_session)
    assert voice._greeted is True
    assert voice._reply_authorized is True
    fake_session.send_client_content.assert_awaited_once()
    assert len(sent_turns) == 1
    assert 'booting up on JARVIS OS' in sent_turns[0].parts[0].text

    # Subsequent calls must not trigger duplicate greeting
    await voice.send_greeting(fake_session)
    assert fake_session.send_client_content.await_count == 1


@pytest.mark.asyncio
async def test_supervise_cleans_workers_after_failure():
    from voice.daemon import supervise

    started, stopped = asyncio.Event(), asyncio.Event()

    async def microphone():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async def transport():
        await started.wait()
        raise ConnectionError('transport lost')

    with pytest.raises(ConnectionError, match='transport lost'):
        await supervise(microphone(), transport())
    assert stopped.is_set()


@pytest.mark.asyncio
async def test_supervise_cancellation_awaits_workers():
    from voice.daemon import supervise

    started, stopped = asyncio.Event(), asyncio.Event()

    async def worker():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    task = asyncio.create_task(supervise(worker()))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set()


@pytest.mark.asyncio
async def test_microphone_eof_reaches_session_without_hanging():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    reader = asyncio.StreamReader()
    reader.feed_eof()
    with pytest.raises(EOFError, match='Microphone stream ended'):
        await asyncio.wait_for(voice.send_audio(AsyncMock(), reader), .5)
    assert voice._capture_queue is None


@pytest.mark.asyncio
async def test_capture_overflow_does_not_drop_turn_boundary():
    from voice.daemon import INPUT_BYTES, LiveVoice
    from voice.playback import MicrophoneBacklogError, Playback
    from voice.speech import GateFrame

    gate = MagicMock(active=True, tail_seconds=.45)
    gate.process.return_value = GateFrame(bytes(INPUT_BYTES), opened=True)
    voice = LiveVoice(Playback('default'), speech_gate=gate)
    reader = asyncio.StreamReader()
    reader.feed_data(bytes(INPUT_BYTES * 2))
    queue = asyncio.Queue(maxsize=1)
    with pytest.raises(MicrophoneBacklogError):
        await asyncio.wait_for(voice._capture_audio(reader, queue), .5)
    assert queue.qsize() == 1


@pytest.mark.asyncio
async def test_speech_activity_does_not_trigger_haptics():
    from unittest.mock import MagicMock

    from voice.daemon import INPUT_BYTES, LiveVoice
    from voice.playback import Playback
    from voice.speech import GateFrame

    gate = MagicMock(active=True, tail_seconds=0.45)
    gate.process.return_value = GateFrame(bytes(INPUT_BYTES), opened=True)
    voice = LiveVoice(Playback('default'), speech_gate=gate)
    voice.haptic = MagicMock()
    reader = asyncio.StreamReader()
    reader.feed_data(bytes(INPUT_BYTES))
    reader.feed_eof()

    with pytest.raises(EOFError, match='Microphone stream ended'):
        await asyncio.wait_for(voice._capture_audio(reader, asyncio.Queue()), 0.5)
    voice.haptic.start.assert_not_called()


@pytest.mark.asyncio
async def test_turn_audio_sent_in_order_with_explicit_boundaries():
    from voice.daemon import INPUT_BYTES, LiveVoice, supervise
    from voice.playback import Playback
    from voice.speech import GateFrame

    voice = LiveVoice(Playback('default'), config=SimpleNamespace(
        auto_vad=False, local_speech=SimpleNamespace(enabled=False)))
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(b'\x01\x00' * 320, opened=True), 0))
    queue.put_nowait((GateFrame(bytes(INPUT_BYTES), closed=True), 0))
    sent = []
    finished = asyncio.Event()

    async def send(**kwargs):
        sent.append(kwargs)
        if 'activity_end' in kwargs:
            finished.set()

    await asyncio.wait_for(supervise(
        voice._send_frames(SimpleNamespace(send_realtime_input=send), queue),
        finished.wait()), 3)
    assert [next(iter(item)) for item in sent] == ['activity_start', 'audio', 'audio', 'activity_end']
    assert sent[1]['audio'].data == b'\x01\x00' * 320


@pytest.mark.asyncio
async def test_turn_audio_sent_auto_vad_flushes_when_capture_pauses():
    from voice.daemon import INPUT_BYTES, LiveVoice, supervise
    from voice.playback import Playback
    from voice.speech import GateFrame

    voice = LiveVoice(Playback('default'), config=SimpleNamespace(auto_vad=True, local_speech=SimpleNamespace(enabled=False)))
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(b'\x01\x00' * 320, opened=True), 0))
    queue.put_nowait((GateFrame(bytes(INPUT_BYTES), closed=True), 0))
    sent = []
    finished = asyncio.Event()

    async def send(**kwargs):
        sent.append(kwargs)
        if kwargs.get('audio_stream_end'):
            finished.set()

    await asyncio.wait_for(supervise(
        voice._send_frames(SimpleNamespace(send_realtime_input=send), queue),
        finished.wait()), .5)
    assert [next(iter(item)) for item in sent] == ['audio', 'audio', 'audio_stream_end']
    assert sent[0]['audio'].data == b'\x01\x00' * 320


@pytest.mark.asyncio
async def test_audio_stream_end_sent_when_standby_engaged():
    from voice.daemon import INPUT_BYTES, LiveVoice, supervise
    from voice.playback import Playback
    from voice.speech import GateFrame

    voice = LiveVoice(Playback('default'), config=SimpleNamespace(auto_vad=True, local_speech=SimpleNamespace(enabled=False)))
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(bytes(INPUT_BYTES), opened=True), 0))
    queue.put_nowait((GateFrame(bytes(INPUT_BYTES)), 0))
    sent = []
    finished = asyncio.Event()

    async def send(**kwargs):
        sent.append(kwargs)
        if 'audio' in kwargs:
            voice.standby._requested.set()
        if kwargs.get('audio_stream_end') is True:
            finished.set()

    await asyncio.wait_for(supervise(
        voice._send_frames(SimpleNamespace(send_realtime_input=send), queue),
        finished.wait()), .5)
    assert [next(iter(item)) for item in sent] == ['audio', 'audio_stream_end']


@pytest.mark.asyncio
async def test_first_audio_latency_stays_fixed_across_response_chunks(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice._reply_authorized = True
    voice._speech_closed_at = 10.0
    event = SimpleNamespace(server_content=SimpleNamespace(model_turn=SimpleNamespace(
        parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 480))])))
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 10.25)
    await voice.handle(event)
    assert voice.status()['latency']['speech_end_to_first_audio_ms'] == 250
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 10.5)
    await voice.handle(event)
    assert voice.status()['latency']['speech_end_to_first_audio_ms'] == 250


def test_default_turn_wait_preserves_thinking_pauses_and_closes_after_1_2s():
    import struct

    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice.gate.active = True
    voice.gate._needs_reset = False
    # A sub-threshold frame remains quiet regardless of detector probability.
    voice.gate.detector = lambda pcm: 0.0
    quiet = struct.pack('<320h', *([1] * 320))
    for i in range(50):
        assert not voice.gate.process(quiet, now=i * .02).closed
    assert voice.gate.quiet_seconds == 1.0
    for i in range(50, 59):
        assert not voice.gate.process(quiet, now=i * .02).closed
    assert voice.gate.process(quiet, now=1.18).closed


@pytest.mark.asyncio
async def test_provider_latency_measured_from_actual_activity_end(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice._reply_authorized = True
    voice._speech_closed_at = 10.0
    voice.activity_end_sent_at = 10.2
    event = SimpleNamespace(server_content=SimpleNamespace(model_turn=SimpleNamespace(
        parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 480))])))
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 10.5)
    await voice.handle(event)
    assert voice.status()['latency']['activity_end_to_first_audio_ms'] == 300
    assert voice.status()['latency']['speech_end_to_first_audio_ms'] == 500


def test_standard_live_model_uses_its_native_reasoning_profile():
    from voice.daemon import live_config
    assert 'thinking_config' not in live_config()


@pytest.mark.asyncio
async def test_delayed_audio_still_plays_after_warning(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice._reply_authorized = voice._waiting = True
    voice._last_progress = 10.0
    calls = 0
    async def one_cycle(delay):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise asyncio.CancelledError
    monkeypatch.setattr('voice.daemon.asyncio.sleep', one_cycle)
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 26.0)
    with pytest.raises(asyncio.CancelledError):
        await voice.monitor_response()
    assert voice.response_delayed
    assert voice._reply_authorized
    await voice.handle(SimpleNamespace(server_content=SimpleNamespace(model_turn=SimpleNamespace(
        parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 480))]))))
    assert voice.player.queued_bytes == 960
    assert not voice.response_delayed


@pytest.mark.asyncio
async def test_stalled_provider_reconnects_without_resuming_old_answer(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice._reply_authorized = True
    voice._last_progress = 10.0
    voice.resume_handle = 'old-session'
    monkeypatch.setattr('voice.daemon.asyncio.sleep', AsyncMock())
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 56.0)
    with pytest.raises(ConnectionError, match='Please repeat'):
        await voice.monitor_response()
    assert voice.resume_handle is None


@pytest.mark.asyncio
async def test_stalled_transcribed_turn_requests_one_reply_without_filler(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice.connected = voice._reply_authorized = True
    voice._user_text = 'Tell me about the moon'
    voice._last_progress = 87
    voice._reply_wait_started_at = 87
    voice._session = SimpleNamespace(send_client_content=AsyncMock())
    filler = MagicMock()
    monkeypatch.setattr(voice, '_play_filler_reflex', filler)
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 100)
    monkeypatch.setattr('voice.daemon.asyncio.sleep', AsyncMock(side_effect=[None, None, asyncio.CancelledError]))

    with pytest.raises(asyncio.CancelledError):
        await voice.monitor_response()
    filler.assert_not_called()
    voice._session.send_client_content.assert_awaited_once()
    assert voice._reply_recovery_active and voice._waiting


@pytest.mark.parametrize('autostart,prior,expected', [
    (True, None, False),
    (True, '{"muted": true}', True),
    (True, '{"muted": false}', False),
    (False, '{"muted": false}', True),
    (True, '{"muted": false, "standby": true}', True),
    (True, '{"muted": false, "mode": "dictation"}', True),
    (True, '{"muted": 0}', True),
    (True, '{', True),
])
def test_restart_respects_microphone_consent(tmp_path, monkeypatch, autostart, prior, expected):
    from voice import config, daemon

    path = tmp_path / 'state.json'
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    monkeypatch.setattr(config, 'STATE_FILE', path)
    if prior is not None:
        path.write_text(prior)
    assert daemon._startup_muted(config.Config(autostart_listening=autostart)) is expected


def test_explicit_mute_provenance_is_reported_in_status():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback(sink='default'))
    voice.set_muted(True)
    assert voice.status()['mute_provenance'] == 'explicit'
    voice.set_muted(False)
    assert voice.status()['mute_provenance'] == 'explicit_unmute'


@pytest.mark.asyncio
@pytest.mark.parametrize('blocked_name', ['memory', 'memory/sessions.db'])
async def test_voice_survives_unusable_memory_store(tmp_path, monkeypatch, blocked_name):
    from voice import daemon
    from voice.config import Config

    config = Config(enable_tools=False)
    blocked = tmp_path / blocked_name
    blocked.parent.mkdir(exist_ok=True)
    blocked.write_text('keep')
    config.memory.path = str(tmp_path / 'memory')

    async def check_voice(args, key, settings, skills):
        assert await skills.context_async() == ''
        skills.queue_memory_exchange('private', 'reply')
        assert skills.memory is None or not skills._memory_skills._memory_writes

    run_voice = AsyncMock(side_effect=check_voice)
    monkeypatch.setattr(daemon, '_run_voice', run_voice)
    await daemon.run(SimpleNamespace(config_obj=config), '')
    run_voice.assert_awaited_once()
    assert blocked.read_text() == 'keep'
    assert config.memory.enabled


@pytest.mark.asyncio
async def test_status_publisher_recovers_after_write_failure():
    from voice.daemon import LiveVoice

    delivered = asyncio.Event()
    voice = SimpleNamespace(status=lambda: {'muted': True})

    def publish(status):
        voice.broadcast = lambda next_status: delivered.set()
        raise OSError('disk full')

    voice.broadcast = publish
    task = asyncio.create_task(LiveVoice.publish_status(voice))
    try:
        await asyncio.wait_for(delivered.wait(), 1)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_production_setup_attaches_memory_and_drains_on_exit(tmp_path, monkeypatch):
    from google.genai import types

    from memory.bridge import MemoryBridge
    from voice import config as voice_config
    from voice import daemon
    from voice.config import Config
    from voice.echo import MonitorEchoCancellation

    monkeypatch.setattr(voice_config, "STATE_HOME", tmp_path)
    monkeypatch.setattr(voice_config, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg_state"))
    monkeypatch.setattr(MonitorEchoCancellation, "start", AsyncMock(return_value=False))
    config = Config(autostart_listening=False)
    config.memory.path = str(tmp_path / 'memory')
    bridge = MemoryBridge(config.memory)
    bridge.remember('Prefers cobalt notebooks')
    bridge.close()
    seen = {}

    class StopSetup(BaseException):
        pass

    original = daemon.live_config

    def capture_config(**kwargs):
        seen.update(kwargs)
        result = original(**kwargs)
        assert 'cobalt' in result['system_instruction']
        types.LiveConnectConfig(**result)
        raise StopSetup

    monkeypatch.setattr(daemon, 'live_config', capture_config)
    ipc = MagicMock()
    ipc.start = AsyncMock()
    ipc.close = AsyncMock()
    monkeypatch.setattr(daemon, 'ControlServer', lambda **kwargs: ipc)
    with pytest.raises(StopSetup):
        await daemon.run(SimpleNamespace(config_obj=config), 'not-sent')
    assert seen['skills']._closed
    passed_config = seen['config']
    assert passed_config.model == config.model or passed_config.model == 'gemini-3.8-live'
    assert passed_config.voice == config.voice
    assert passed_config.barge_in == config.barge_in
    assert seen['tools'][0]['function_declarations']
    tool_names = {t['name'] for t in seen['tools'][0]['function_declarations']}
    registered = {tool['name'] for tool in seen['skills'].declarations}
    assert 'github_connection_status' in registered
    assert 'google_connection_status' in registered
    assert 'discover_domain_tools' in tool_names
    assert 'execute_domain_tool' in tool_names
    assert {'system_control', 'get_system_information', 'open_application'} <= tool_names
    assert len(tool_names) < len(registered)
    ipc.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_provider_memory_tool_roundtrip_and_unknown_tool(tmp_path):
    from memory.skills import MemorySkills
    from voice.config import Config
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    config = Config()
    config.memory.path = str(tmp_path)
    skills = MemorySkills(config)
    try:
        await skills.start()
        voice = LiveVoice(Playback('default'), skills=skills, config=config)
        voice._reply_authorized = True
        session = SimpleNamespace(send_tool_response=AsyncMock())
        for name, args in [('remember_memory', {'text': 'Prefers copper notebooks'}), ('unsupported', {})]:
            event = SimpleNamespace(tool_call=SimpleNamespace(function_calls=[
                SimpleNamespace(id='call-1', name=name, args=args)]))
            await voice.handle(event, session)
            response = session.send_tool_response.call_args.kwargs['function_responses'][0]
            assert response.id == 'call-1'
            assert ('error' in response.response) == (name == 'unsupported')
            if name == 'remember_memory':
                await voice.handle(SimpleNamespace(server_content=SimpleNamespace(turn_complete=True)))
                assert voice._reply_authorized
                await voice.handle(SimpleNamespace(server_content=SimpleNamespace(
                    model_turn=SimpleNamespace(parts=[
                        SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 480))]))))
                assert voice.player.queued_bytes == 960
                await voice.handle(SimpleNamespace(server_content=SimpleNamespace(turn_complete=True)))
                assert not voice._reply_authorized
        recalled = await skills.execute('recall_memory', {'query': 'copper'})
        assert 'copper' in recalled['facts'][0]['text']
    finally:
        await skills.close_agent_jobs()


def test_live_config_omits_memory_when_disabled():
    from voice.config import Config
    from voice.daemon import live_config

    config = Config()
    config.memory.enabled = False
    skills = SimpleNamespace(memory_context=MagicMock(return_value='private memory'))
    instruction = live_config(skills=skills, config=config)['system_instruction']
    assert 'Active Memory Context' not in instruction
    assert 'private memory' not in instruction


@pytest.mark.asyncio
async def test_completed_turn_clears_delay_warning():
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice.response_delayed = True
    voice.last_error = 'The response is taking longer than expected.'
    await voice.handle(SimpleNamespace(server_content=SimpleNamespace(turn_complete=True)))
    assert not voice.response_delayed
    assert voice.last_error == ''


def test_idle_connected_microphone_reports_listening():
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice.connected = True
    assert voice.status()['listening']
    voice.muted = True
    assert not voice.status()['listening']
    assert voice.status()['connection_state'] == 'muted'


@pytest.mark.parametrize('muted,volume,state,issue', [
    (True, 42, 'microphone_muted', 'System microphone is muted.'),
    (False, 0, 'microphone_silent', 'Microphone volume is zero.'),
])
def test_system_microphone_block_cannot_report_listening(muted, volume, state, issue):
    from voice.daemon import LiveVoice
    from voice.ipc import ControlServer
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice.connected = True
    voice.microphone_state = {'source': 'actual-input', 'muted': muted,
                                  'volume_percent': volume, 'issue': issue}
    status = voice.status()
    assert status['state'] == state
    assert status['connection_state'] == state
    assert not status['listening']
    assert status['error'] == issue
    assert status['microphone']['source'] == 'actual-input'
    assert issue in ControlServer(status_provider=voice.status)._dispatch('status')
    # A read-only health check must preserve the user's software mute choice.
    assert voice.muted is False


@pytest.mark.asyncio
async def test_microphone_monitor_recovers_when_system_unmutes(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice.connected = True
    snapshots = [{'source': 'actual-input', 'muted': True, 'volume_percent': 42,
                      'issue': 'System microphone is muted.'},
                 {'source': 'actual-input', 'muted': False, 'volume_percent': 42, 'issue': ''}]
    observed = []
    async def health():
        return snapshots.pop(0)
    async def cycle(_):
        observed.append(voice.status())
        if not snapshots:
            raise asyncio.CancelledError
    monkeypatch.setattr('voice.daemon.read_microphone_state', health)
    monkeypatch.setattr('voice.daemon.asyncio.sleep', cycle)
    with pytest.raises(asyncio.CancelledError):
        await voice.monitor_microphone()
    assert not observed[0]['listening']
    assert observed[1]['listening']
    assert observed[1]['error'] == ''


def test_unknown_microphone_health_does_not_invent_mute():
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice.connected = True
    voice.microphone_state = {'source': '', 'muted': None, 'volume_percent': None,
                                  'issue': 'Unable to verify microphone state.'}
    assert voice.status()['listening']
    assert voice.status()['error'] == ''


@pytest.mark.asyncio
async def test_response_watchdog_does_not_reconnect_during_tool(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    voice._reply_authorized = True
    voice._tools_in_flight = 1
    voice._last_progress = 1.0
    count = 0
    async def cycles(_):
        nonlocal count
        count += 1
        if count > 1:
            raise asyncio.CancelledError
    monkeypatch.setattr('voice.daemon.asyncio.sleep', cycles)
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 100.0)
    with pytest.raises(asyncio.CancelledError):
        await voice.monitor_response()
    assert voice._reply_authorized


@pytest.mark.asyncio
async def test_tool_call_id_deduplicates_control_effect():
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    skills = SimpleNamespace(declarations=[{'name': 'test_action'}], execute=AsyncMock(return_value='done'))
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    session = SimpleNamespace(send_tool_response=AsyncMock())
    event = SimpleNamespace(function_calls=[SimpleNamespace(id='one-effect', name='test_action', args={})])
    await voice.handle_tools(event, session)
    await voice.handle_tools(event, session)
    assert skills.execute.await_count == 1
    assert session.send_tool_response.await_count == 2
    assert session.send_tool_response.await_args.kwargs['function_responses'][0].response['cached'] is True
    new_intent = SimpleNamespace(function_calls=[
        SimpleNamespace(id='new-intent', name='test_action', args={'target': 'different'})
    ])
    await voice.handle_tools(new_intent, session)
    assert skills.execute.await_count == 2
    assert session.send_tool_response.await_count == 3




@pytest.mark.asyncio
@pytest.mark.parametrize('result, suppressed', [
    ({'status': 'unverified_effect', 'verified': False, 'dispatched': True}, True),
    ({'status': 'blocked', 'verified': False, 'dispatched': False}, False),
])
async def test_explicit_literal_typing_only_speaks_when_not_dispatched(
        result, suppressed, monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    skills = SimpleNamespace(declarations=[{'name': 'type_text'}], execute=AsyncMock(return_value=result))
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    voice._input_finished = True
    voice._user_text = 'Type Halloween'
    voice._move = 'answer'
    monkeypatch.setattr(voice, '_speaker_ready', AsyncMock(return_value=True))
    monkeypatch.setattr(voice, '_settling_input', lambda: 0)
    monkeypatch.setattr(voice, '_hold_for_transcript', lambda: False)
    session = SimpleNamespace(send_tool_response=AsyncMock())

    await voice.handle_tools(SimpleNamespace(function_calls=[
        SimpleNamespace(id='literal', name='type_text', args={'text': 'Halloween'}),
    ]), session)

    assert voice._drop_response is suppressed


@pytest.fixture
def current_capture(tmp_path, monkeypatch):
    from kernel import awareness, workspace_observer

    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    monkeypatch.setattr(workspace_observer, 'context_current', lambda data: True)
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(awareness, 'time', SimpleNamespace(time=lambda: clock.now))
    awareness.write_snapshot('workspace', {
        'status': 'available', 'locked': False, 'paused': False,
        'selection': {'status': 'available', 'text': 'private output'},
        'terminal': {'status': 'available', 'text': 'private output'},
    })
    return clock


@pytest.mark.asyncio
@pytest.mark.parametrize('name,args,request_text', [
    ('workspace_awareness', {'action': 'read_selection'}, 'Explain my selected text'),
    ('execute_domain_tool', {'domain': 'core', 'tool_name': 'workspace_awareness',
                             'arguments_json': '{"action":"read_terminal"}'}, 'Explain my terminal output'),
    ('read_terminal', {}, 'Read my terminal output'),
    ('read_screen', {}, 'What is on my screen?'),
    ('execute_domain_tool', {'domain': 'desktop', 'tool_name': 'inspect_screen',
                             'arguments_json': '{"region":"active"}'}, 'Inspect the active window'),
])
async def test_private_workspace_contents_are_not_cached_or_replayed(name, args, request_text, current_capture):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    skills = SimpleNamespace(declarations=[{'name': name}], execute=AsyncMock(return_value='private output'))
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    voice._user_text = request_text
    session = SimpleNamespace(send_tool_response=AsyncMock())
    event = SimpleNamespace(function_calls=[SimpleNamespace(id='read-once', name=name, args=args)])
    await voice.handle_tools(event, session)
    assert 'private output' in str(session.send_tool_response.await_args.kwargs['function_responses'][0].response)
    assert 'private output' not in str(voice._tool_results)
    await voice.handle_tools(event, session)
    replay = session.send_tool_response.await_args.kwargs['function_responses'][0].response
    assert replay['ok'] is False
    assert 'private output' not in str(replay)
    skills.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_interrupted_workspace_read_never_detaches():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def execute(name, args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    skills = SimpleNamespace(declarations=[{'name': 'workspace_awareness'}], execute=execute)
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    voice._user_text = 'Explain my selected text'
    voice._wait_for_user_speech_interruption = started.wait
    voice.background_manager = MagicMock()
    session = SimpleNamespace(send_tool_response=AsyncMock())
    call = SimpleNamespace(id='private', name='workspace_awareness', args={'action': 'read_selection'})
    await asyncio.wait_for(voice.handle_tools(SimpleNamespace(function_calls=[call]), session), 1)
    assert cancelled.is_set()
    voice.background_manager.register_in_flight.assert_not_called()
    assert not session.send_tool_response.await_args.kwargs['function_responses'][0].response['ok']


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['transcript', 'turn', 'pause', 'expired', 'replaced', 'batch'])
async def test_workspace_read_revalidated_at_delivery(change, current_capture):
    from kernel import awareness
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    blocked = asyncio.Event()
    resume = asyncio.Event()

    async def execute(name, args):
        if name == 'read_terminal':
            return 'private output'
        blocked.set()
        await resume.wait()
        return 'ordinary result'

    class SendLock(asyncio.Lock):
        async def acquire(self):
            if self.locked():
                blocked.set()
            return await super().acquire()

    calls = [SimpleNamespace(id='one', name='read_terminal', args={})]
    if change == 'batch':
        calls.append(SimpleNamespace(id='two', name='test_action', args={}))
    skills = SimpleNamespace(declarations=[{'name': call.name} for call in calls], execute=execute)
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    voice._user_text = 'Read my terminal output'
    session = SimpleNamespace(send_tool_response=AsyncMock())
    voice.send_lock = SendLock()
    async with voice.send_lock:
        worker = asyncio.create_task(voice.handle_tools(SimpleNamespace(function_calls=calls), session))
        await asyncio.wait_for(blocked.wait(), 1)
        if change in ('transcript', 'batch'):
            voice._user_text += ', but do not share it'
        elif change == 'turn':
            voice.gate.accepted_turns += 1
        elif change == 'pause':
            awareness.write_snapshot('workspace', {'status': 'paused', 'locked': False, 'paused': True})
        elif change == 'expired':
            current_capture.now += 6
        else:
            awareness.write_snapshot('workspace', {'status': 'available', 'locked': False, 'paused': False})
        resume.set()
    await asyncio.wait_for(worker, 1)
    responses = session.send_tool_response.await_args.kwargs['function_responses']
    assert not responses[0].response['ok']
    assert 'private output' not in str(responses)
    if change == 'batch':
        assert responses[1].response['result'] == 'ordinary result'


@pytest.mark.asyncio
async def test_voice_can_answer_another_turn_while_linkedin_draft_runs(monkeypatch):
    from control.skills import UnifiedSkills
    from skills.domains.linkedin import linkedin_dept
    from skills.skills import DesktopSkills
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    release = threading.Event()
    started = threading.Event()

    def draft(**kwargs):
        started.set()
        assert release.wait(3)
        return SimpleNamespace(
            post_id='draft-1', target_slot='tomorrow', pillar='Testing', formula_code='F7',
            char_count=5, humanizer_passed=True, review_card_path='draft.json', content='Draft',
        )

    desktop = DesktopSkills()
    monkeypatch.setattr(linkedin_dept, 'draft_and_stage_post', draft)
    monkeypatch.setattr(desktop, '_task_event_response', AsyncMock(side_effect=lambda _, job: job))
    skills = UnifiedSkills(desktop_skills=desktop)
    voice = LiveVoice(Playback('default'), skills=skills)
    session = SimpleNamespace(send_tool_response=AsyncMock())

    async def call(name, args):
        voice._reply_authorized = True
        await voice.handle_tools(SimpleNamespace(function_calls=[
            SimpleNamespace(id=name, name=name, args=args)
        ]), session)
        return session.send_tool_response.await_args.kwargs['function_responses'][0].response

    try:
        receipt = await asyncio.wait_for(call('linkedin_draft_post', {'topic': 'Testing'}), 1)
        assert receipt['status'] == 'queued' and not receipt['completed']
        assert await asyncio.to_thread(started.wait, 1)
        voice.gate.accepted_turns += 1
        voice._start_reply_watch()
        assert (await call('get_assistant_status', {}))['completed']
        task_id = json.loads(receipt['result'])['id']
        assert desktop._task_runner.status(task_id)['status'] == 'running'
        release.set()
        await asyncio.wait_for(desktop.task_events.get(), 5)
        result = desktop._task_runner.status(task_id)
        assert result['status'] == 'completed'
        assert result['steps'][0]['status'] == 'completed'
    finally:
        release.set()
        await skills.close_agent_jobs()


@pytest.mark.parametrize("name", ["confirm_last", "confirm_system_action"])
@pytest.mark.parametrize("finished", [False, True])
@pytest.mark.asyncio
async def test_spoken_confirmation_needs_matching_transcript_and_new_turn(name, finished):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    executor = SimpleNamespace(pending=("held", {}))
    control = SimpleNamespace(executor=executor)
    skills = SimpleNamespace(
        declarations=[{'name': name}],
        control=control,
        execute=AsyncMock(return_value='unexpected'),
        confirm_approval=AsyncMock(return_value='done'),
    )
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    voice._confirmation_approval_id = "captured-approval"
    session = SimpleNamespace(send_tool_response=AsyncMock())
    await voice.handle(SimpleNamespace(server_content=SimpleNamespace(
        input_transcription=SimpleNamespace(text='confirm', finished=True))), session)
    voice._confirmation_gate_turn = voice.gate.accepted_turns

    await voice.handle_tools(SimpleNamespace(function_calls=[
        SimpleNamespace(id='same-turn', name=name, args={'heard_phrase': 'confirm'})
    ]), session)
    skills.confirm_approval.assert_not_awaited()
    skills.execute.assert_not_awaited()

    voice.gate.accepted_turns += 1
    voice._user_text = ''
    await voice.handle(SimpleNamespace(server_content=SimpleNamespace(
        input_transcription=SimpleNamespace(text='confirm', finished=finished))), session)
    await voice.handle_tools(SimpleNamespace(function_calls=[
        SimpleNamespace(id='new-turn', name=name, args={'heard_phrase': 'confirm'})
    ]), session)
    if finished:
        skills.confirm_approval.assert_awaited_once_with('confirm', 'captured-approval')
    else:
        skills.confirm_approval.assert_not_awaited()
    skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirmation_dispatch_uses_bounded_tool_runner(monkeypatch):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked_confirmation(*_):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    skills = SimpleNamespace(
        declarations=[{'name': 'confirm_last'}],
        confirm_approval=AsyncMock(side_effect=blocked_confirmation),
    )
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    voice._confirmation_approval_id = 'original-receipt'
    voice._confirmation_gate_turn = 0
    voice.gate.accepted_turns = 1
    voice._input_finished = True
    voice._user_text = 'yes'
    monkeypatch.setattr('voice.daemon.tool_timeout', lambda *_: 0.01)
    session = SimpleNamespace(send_tool_response=AsyncMock())

    await voice.handle_tools(SimpleNamespace(function_calls=[
        SimpleNamespace(id='bounded-confirm', name='confirm_last', args={'heard_phrase': 'yes'})
    ]), session)

    response = session.send_tool_response.call_args.kwargs['function_responses'][0].response
    assert started.is_set()
    await asyncio.sleep(0)
    assert cancelled.is_set()
    assert response['status'] == 'unknown'
    assert voice._tools_in_flight == 0
    assert voice._current_tool_task is None


def test_omarchy_routing_only_when_attached():
    from voice.daemon import build_instruction, live_config
    assert 'OMARCHY DESKTOP SKILL' in build_instruction([{'function_declarations': [{'name': 'omarchy_help'}]}])
    assert 'OMARCHY DESKTOP SKILL' not in build_instruction()
    assert live_config()['session_resumption'] == {}


def test_desktop_capability_instruction_requires_schema_before_run():
    from voice.daemon import build_instruction

    instruction = build_instruction(['discover_domain_tools', 'execute_domain_tool'])
    assert 'domain="desktop", query=<requested capability>' in instruction
    assert '"query": <query>, "limit": <limit>' in instruction
    assert '"capability": <capability>, "target": <target>, "params": <params>' in instruction
    assert 'discover core.list_workspaces' in instruction
    assert 'system_control workspace_get' in instruction



def test_terminal_instruction_uses_focused_shell_and_routes_dns():
    from voice.daemon import build_instruction

    instruction = build_instruction(['run_in_terminal', 'execute_domain_tool'])
    assert 'Use the focused terminal only' in instruction
    assert 'never open or attach tmux as a fallback' in instruction
    assert 'network.dns' in instruction
    assert 'Do not use run_in_terminal or shell commands' in instruction

def test_power_routing_requires_one_matching_confirmation():
    from voice.daemon import build_instruction
    instruction = build_instruction(['system_power', 'confirm_system_action'])
    assert 'never route these actions through `run_in_terminal`' in instruction
    assert 'Ask for confirmation once' in instruction
    assert 'If it fails or is denied, report the error without asking again' in instruction


def test_standby_status_and_confirm_wake():
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    assert voice.status()['standby'] is False
    assert voice.status()['state'] != 'standby'

    voice.standby_active = True
    assert voice.status()['standby'] is True
    assert voice.status()['state'] == 'standby'
    assert voice.status()['connection_state'] == 'standby'

    assert voice._wake_confirmation_pending is False
    voice.confirm_wake()
    assert voice._wake_confirmation_pending is True


@pytest.mark.asyncio
async def test_monitor_standby_raises_enter_standby():
    from voice.daemon import EnterStandby, LiveVoice
    from voice.playback import Playback
    voice = LiveVoice(Playback('default'))
    await voice.standby.request()
    with pytest.raises(EnterStandby):
        await voice.monitor_standby()


def test_long_command_turn_silence_threshold():
    import struct

    from voice.config import Config
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    cfg = Config(turn_silence_frames=35)
    voice = LiveVoice(Playback('default'), config=cfg)
    assert voice.gate.silence_frames == 35

    voice.gate.active = True
    voice.gate._needs_reset = False
    voice.gate.detector = lambda pcm: 0.0
    quiet = struct.pack('<320h', *([1] * 320))
    # 30 frames of quiet pause (600ms) must not close the turn
    for i in range(34):
        assert not voice.gate.process(quiet, now=i * .02).closed
    # At frame 35 (700ms), speech turn closes cleanly
    assert voice.gate.process(quiet, now=.68).closed


@pytest.mark.asyncio
async def test_send_greeting_skipped_if_already_greeted_or_user_speaking(tmp_path, monkeypatch):
    from voice.config import Config
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    cfg = Config(greet_on_start=True)
    voice = LiveVoice(Playback('default'), config=cfg)

    # 1. User is already speaking -> greeting skipped
    voice.gate.active = True
    fake_session = AsyncMock()
    await voice.send_greeting(fake_session)
    fake_session.send_client_content.assert_not_awaited()
    assert voice._greeted is True

    # 2. Reset and test flag existence -> greeting skipped
    voice2 = LiveVoice(Playback('default'), config=cfg)
    flag_dir = tmp_path / 'jarvis'
    flag_dir.mkdir(parents=True, exist_ok=True)
    (flag_dir / 'greeted.flag').touch()
    await voice2.send_greeting(fake_session)
    fake_session.send_client_content.assert_not_awaited()
    assert voice2._greeted is True


@pytest.mark.asyncio
async def test_interrupted_while_gate_active_preserves_authorization():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice.connected = True
    voice.gate.active = True
    voice._reply_authorized = True
    voice._waiting = True

    event = SimpleNamespace(
        server_content=SimpleNamespace(interrupted=True),
        tool_call=None, session_resumption_update=None, go_away=None, tool_call_cancellation=None,
    )
    await voice.handle(event)

    # Gate must remain active and turn authorized when interrupted arrives during new speech
    assert voice.gate.active is True
    assert voice._reply_authorized is True


@pytest.mark.asyncio
async def test_tool_turn_complete_without_audio_does_not_hang():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice.connected = True
    voice._reply_authorized = True
    voice._tool_response_pending = True
    voice._tool_intermediate_received = False
    voice._waiting = True

    event = SimpleNamespace(
        server_content=SimpleNamespace(turn_complete=True),
        tool_call=None, session_resumption_update=None, go_away=None, tool_call_cancellation=None,
    )
    # First turn_complete is intermediate tool boundary -> waits for response
    await voice.handle(event)
    assert voice._tool_intermediate_received is True
    assert voice._reply_authorized is True

    # Second turn_complete with no audio -> cleanly completes turn without hanging
    await voice.handle(event)
    assert voice._tool_response_pending is False
    assert voice._waiting is False
    assert voice._reply_authorized is False


@pytest.mark.asyncio
async def test_send_inputs_forwards_user_text_and_test_bar():
    from skills.input_bar import TestBar
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    class FakeSkills:
        def __init__(self):
            self.test_bar = TestBar()

    skills = FakeSkills()
    voice = LiveVoice(Playback('default'), skills=skills)
    sent_turns = []

    class FakeSession:
        async def send_client_content(self, turns, turn_complete):
            sent_turns.append((turns, turn_complete))

    session = FakeSession()

    # Enqueue into skills test_bar (input bar HUD)
    skills.test_bar.items.put_nowait({'text': 'query from hud', 'data': b'', 'mime': '', 'name': ''})

    # Also enqueue via voice.send_text (IPC/CLI)
    voice.send_text('query from ipc')

    worker = asyncio.create_task(voice.send_inputs(session))
    await asyncio.sleep(0.2)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker

    assert len(sent_turns) == 2
    # Verify first turn from test_bar: sent_turns is list of (turns_list, turn_complete)
    content1 = sent_turns[0][0][0]
    assert any(getattr(p, 'text', '') == 'query from hud' for p in content1.parts)
    assert sent_turns[0][1] is True  # turn_complete

    # Verify second turn from IPC
    content2 = sent_turns[1][0][0]
    assert any(getattr(p, 'text', '') == 'query from ipc' for p in content2.parts)
    assert sent_turns[1][1] is True  # turn_complete

    # State flags updated
    assert voice._reply_authorized is True
    assert voice._waiting is True
    assert voice._model_active is True


@pytest.mark.asyncio
async def test_interruption_does_not_drop_subsequent_model_response():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice._model_active = True
    voice._accept_interruption()
    assert voice._barge_pending is True
    assert voice._barge_turn is True
    assert voice._reply_authorized is True

    # Interruption event arrives for old generation
    event_interrupted = SimpleNamespace(
        server_content=SimpleNamespace(interrupted=True),
        tool_call=None, session_resumption_update=None, go_away=None, tool_call_cancellation=None,
    )
    await voice.handle(event_interrupted)
    assert voice._barge_pending is True
    assert voice.provider_interruptions == 1

    event_complete = SimpleNamespace(
        server_content=SimpleNamespace(turn_complete=True),
        tool_call=None, session_resumption_update=None, go_away=None, tool_call_cancellation=None,
    )
    await voice.handle(event_complete)
    assert voice._barge_pending is False
    assert voice._reply_authorized is True

    # New model response arrives with audio
    enqueued = []
    voice.player.enqueue = lambda data: enqueued.append(data)
    event_audio = SimpleNamespace(
        server_content=SimpleNamespace(
            interrupted=False,
            model_turn=SimpleNamespace(
                parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 160))]
            ),
        ),
        tool_call=None, session_resumption_update=None, go_away=None, tool_call_cancellation=None,
    )
    await voice.handle(event_audio)
    assert len(enqueued) == 1
    assert voice.provider_audio_bytes == 320


@pytest.mark.asyncio
async def test_send_inputs_prefetches_urls_and_attaches_web_content(monkeypatch):
    from skills.input_bar import TestBar
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    monkeypatch.setattr(
        'control.web_text.bounded_page_text',
        lambda url, timeout=12: f"Mock page text for {url}",
    )

    class FakeSkills:
        def __init__(self):
            self.test_bar = TestBar()

    skills = FakeSkills()
    voice = LiveVoice(Playback('default'), skills=skills)
    sent_turns = []

    class FakeSession:
        async def send_client_content(self, turns, turn_complete):
            sent_turns.append((turns, turn_complete))

    session = FakeSession()
    voice.send_text('please check https://example.com/article')

    worker = asyncio.create_task(voice.send_inputs(session))
    await asyncio.sleep(0.15)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker

    assert len(sent_turns) == 1
    content = sent_turns[0][0][0]
    full_text = content.parts[0].text
    assert 'please check https://example.com/article' in full_text
    assert '[Live Web Page Content for https://example.com/article]' in full_text
    assert 'Mock page text for https://example.com/article' in full_text


@pytest.mark.asyncio
async def test_attachment_waiting_to_send_cannot_inherit_intervening_speech():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    sent = asyncio.Event()

    async def send_client_content(**kwargs):
        sent.set()

    voice.send_input({'data': b'notes', 'name': 'notes.txt'})
    async with voice.send_lock:
        worker = asyncio.create_task(voice.send_inputs(SimpleNamespace(send_client_content=send_client_content)))
        await asyncio.sleep(0)
        assert voice._input_queue.empty()
        voice.gate.accepted_turns += 1
        spoken_turn = voice.gate.accepted_turns
        voice._user_text = 'Read my terminal output'
        voice._reply_authorized = True
    try:
        await asyncio.wait_for(sent.wait(), 2)
        async with voice.send_lock:
            assert voice._user_text == ''
            assert voice.gate.accepted_turns > spoken_turn
    finally:
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker


def test_voice_input_queue_is_bounded_without_mutating_dropped_input():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    for index in range(voice._input_queue.maxsize + 1):
        voice.send_input({'text': f'command {index}'})

    assert voice._input_queue.qsize() == 32
    assert voice.gate.accepted_turns == 32


@pytest.mark.asyncio
async def test_send_inputs_formats_code_and_image_attachments():
    from skills.input_bar import TestBar
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    class FakeSkills:
        def __init__(self):
            self.test_bar = TestBar()

    skills = FakeSkills()
    voice = LiveVoice(Playback('default'), skills=skills)
    sent_turns = []

    class FakeSession:
        async def send_client_content(self, turns, turn_complete):
            sent_turns.append((turns, turn_complete))

    session = FakeSession()

    # Code attachment
    skills.test_bar.items.put_nowait({
        'text': 'Read my terminal output',
        'data': b'def add(a, b):\n    return a + b\n',
        'mime': 'text/x-python',
        'name': 'math_utils.py',
    })

    # Image attachment
    png_bytes = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
    skills.test_bar.items.put_nowait({
        'text': '',
        'data': png_bytes,
        'mime': 'image/png',
        'name': 'screenshot.png',
    })

    worker = asyncio.create_task(voice.send_inputs(session))
    await asyncio.sleep(0.2)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker

    assert len(sent_turns) == 2

    # Verify code attachment turn
    turn1_content = sent_turns[0][0][0]
    parts1_text = [p.text for p in turn1_content.parts if getattr(p, 'text', None)]
    assert any('Read my terminal output' in t for t in parts1_text)
    assert any('Attached file: math_utils.py' in t for t in parts1_text)
    assert any('def add(a, b):' in t for t in parts1_text)

    # Verify image attachment turn
    turn2_content = sent_turns[1][0][0]
    assert any('screenshot.png' in getattr(p, 'text', '') for p in turn2_content.parts)
    assert any(getattr(getattr(p, 'inline_data', None), 'mime_type', '') == 'image/png' for p in turn2_content.parts)

    # The image-only turn must not inherit consent from the preceding typed request.
    skills.declarations = [{'name': 'read_terminal'}]
    skills.execute = AsyncMock(return_value='private output')
    session.send_tool_response = AsyncMock()
    call = SimpleNamespace(id='image', name='read_terminal', args={})
    await voice.handle_tools(SimpleNamespace(function_calls=[call]), session)
    skills.execute.assert_not_awaited()
    response = session.send_tool_response.await_args.kwargs['function_responses'][0].response
    assert response['status'] == 'conversational_intent_required'


@pytest.mark.asyncio
async def test_nlu_gate_intercepts_unwanted_pairing_and_intrusive_tools():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    skills = SimpleNamespace(
        declarations=[{'name': 'phone_pair'}, {'name': 'phone_list_contacts'}],
        execute=AsyncMock(return_value='executed')
    )
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    sent_responses = []

    class FakeSession:
        async def send_tool_response(self, function_responses):
            sent_responses.extend(function_responses)

    session = FakeSession()

    # User is explaining a connection issue, model tries to call phone_pair
    voice._user_text = "But it's still showing the PC unavailable connection. The reason why it's showingspot"
    event = SimpleNamespace(function_calls=[SimpleNamespace(id='call-1', name='phone_pair', args={})])
    await voice.handle_tools(event, session)

    # phone_pair must NOT be executed by skills
    skills.execute.assert_not_awaited()
    assert len(sent_responses) == 1
    resp = sent_responses[0].response
    assert resp['status'] == 'conversational_intent_required'
    assert 'Phone companion pairing is unavailable' in resp['error']


def test_hyprland_monitor_and_session_context_ring_buffer_and_deictic():
    from voice.hypr_monitor import HyprlandMonitor, SessionContext

    ctx = SessionContext(maxlen=10)
    mon = HyprlandMonitor(context=ctx)
    assert not mon.has_context

    # Fill beyond 10 items to verify bounded ring buffer
    for i in range(12):
        mon._handle_event('workspace', str(i + 1))
    assert len(ctx.items) == 10
    assert ctx.workspace == '12'

    mon._handle_event('focusedmon', 'DP-1,3')
    mon._handle_event('activewindow', 'firefox,Project Spec')
    mon._handle_event('activewindowv2', '55b168d36830')
    assert mon.active_window == {'class': 'firefox', 'title': 'Project Spec', 'address': '0x55b168d36830'}
    assert ctx.monitor == 'DP-1'
    assert ctx.workspace == '3'

    ctx.record_from_tool('read_file', {'path': '/home/g0pi/notes.md'})
    ctx.record_from_tool('launch_app', {'app': 'kitty'})
    ctx.record_from_tool('show_widget', {'widget_id': 'card-42'})
    assert len(ctx.items) == 10
    assert ctx.last_file_path == '/home/g0pi/notes.md'
    assert ctx.last_launched_app == 'kitty'
    assert ctx.last_widget_id == 'card-42'

    # Deictic resolution without read_screen
    assert ctx.resolve_deictic('close this window')['kind'] == 'window'
    assert ctx.resolve_deictic('summarize this file') == {'kind': 'file', 'value': '/home/g0pi/notes.md'}
    assert ctx.resolve_deictic('close that widget') == {'kind': 'widget', 'value': 'card-42'}
    assert ctx.resolve_deictic('reopen that app') == {'kind': 'app', 'value': 'firefox'}

    for request in ('close this window', 'summarize this file', 'close that widget', 'reopen that app'):
        assert mon.prompt_context(request) == '[Desktop Context: window=firefox | ws=3 | mon=DP-1]'

    # Closing the active window clears active_window cleanly
    mon._handle_event('closewindow', '55b168d36830')
    assert mon.active_window == {}
    assert ctx.active_window == {'class': '', 'title': '', 'address': ''}
    assert mon.get_desktop_context('reopen that app') == '[Desktop Context: ws=3 | mon=DP-1]'


def test_hyprland_rejects_free_text_and_invalidates_lost_focus():
    from voice.hypr_monitor import HyprlandMonitor

    mon = HyprlandMonitor()
    mon._handle_event('focusedmon', 'private output,private workspace')
    mon._handle_event('activewindow', 'not an app,secret title')
    mon._handle_event('activewindowv2', '0xabc')
    mon.context.record_file('/private/document')
    assert not mon.prompt_context('review this file')
    assert not mon.get_desktop_context('this window')

    mon._handle_event('workspacev2', '2,private workspace')
    mon._handle_event('activewindow', 'org.example.Editor,secret title')
    mon._handle_event('activewindowv2', 'def')
    assert mon.prompt_context() == '[Desktop Context: window=org.example.Editor | ws=2]'
    mon._handle_event('activewindow', 'kitty,secret shell output')
    mon._handle_event('activewindowv2', '123')
    assert mon.prompt_context() == '[Desktop Context: window=kitty | ws=2]'
    mon._handle_event('activewindowv2', 'abc')
    assert mon.prompt_context() == '[Desktop Context: ws=2]'
    mon._handle_event('activewindow', 'kitty,secret shell output')
    mon._handle_event('workspace', '3')
    assert mon.prompt_context() == '[Desktop Context: ws=3]'


@pytest.mark.asyncio
async def test_hyprland_snapshot_loss_and_disconnect_clear_live_context(monkeypatch):
    from voice.hypr_monitor import HyprlandMonitor

    mon = HyprlandMonitor()
    mon._handle_event('focusedmon', 'DP-1,5')
    mon._handle_event('activewindow', 'firefox,secret')
    mon._query_json = AsyncMock(side_effect=[{'id': 2, 'name': 'private workspace'}, {}, None, None])
    assert await mon.refresh_snapshot()
    assert mon.prompt_context() == '[Desktop Context: ws=2]'
    assert not await mon.refresh_snapshot()
    assert not mon.prompt_context()

    mon._handle_event('activewindow', 'code,private window')

    async def eof():
        mon._running = False
        return b''

    reader = SimpleNamespace(readline=eof)
    writer = MagicMock()
    monkeypatch.setattr(type(mon), 'socket_path', MagicMock())
    monkeypatch.setattr(asyncio, 'open_unix_connection', AsyncMock(return_value=(reader, writer)))
    mon.refresh_snapshot = AsyncMock(return_value=True)
    mon._running = True
    await mon._listen_loop()
    assert not mon.prompt_context()


@pytest.mark.parametrize('status', ['locked', 'paused', 'lock_unknown'])
def test_workspace_privacy_state_suppresses_secondary_hyprland_context(status, tmp_path, monkeypatch):
    from kernel import awareness
    from voice.daemon import LiveVoice
    from voice.hypr_monitor import HyprlandMonitor

    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    voice = object.__new__(LiveVoice)
    voice.hypr_monitor = HyprlandMonitor()
    voice.hypr_monitor._handle_event('focusedmon', 'DP-1,3')
    voice.hypr_monitor._handle_event('activewindow', 'firefox,secret title')
    assert 'window=firefox' in voice.get_desktop_context()
    awareness.write_snapshot('workspace', {
        'status': status, 'locked': status == 'locked', 'paused': status == 'paused',
    })
    context = voice.get_desktop_context()
    assert status in context
    assert all(value not in context for value in ('firefox', 'secret title', 'ws=3', 'DP-1'))


@pytest.mark.asyncio
async def test_desktop_context_injected_into_voice_and_text_turns(tmp_path, monkeypatch):
    from voice.daemon import INPUT_BYTES, LiveVoice, supervise
    from voice.playback import Playback
    from voice.speech import GateFrame

    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    voice = LiveVoice(Playback('default'), config=SimpleNamespace(
        auto_vad=False, local_speech=SimpleNamespace(enabled=False)))
    voice.hypr_monitor._handle_event('focusedmon', 'eDP-1,4')
    voice.hypr_monitor._handle_event('activewindow', 'code,daemon.py')
    voice.hypr_monitor._handle_event('activewindowv2', 'abc123')

    # 1. Voice turn injects compact context with turn_complete=False once when changed
    client_contents = []
    realtime_inputs = []
    finished = asyncio.Event()

    async def send_client_content(turns, turn_complete):
        client_contents.append((turns, turn_complete))

    async def send_realtime_input(**kwargs):
        realtime_inputs.append(kwargs)
        if 'activity_end' in kwargs:
            finished.set()

    session = SimpleNamespace(
        send_client_content=send_client_content,
        send_realtime_input=send_realtime_input,
    )
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(b'\x01\x00' * 320, opened=True), 0))
    queue.put_nowait((GateFrame(bytes(INPUT_BYTES), closed=True), 0))

    await asyncio.wait_for(supervise(voice._send_frames(session, queue), finished.wait()), 2)
    assert len(client_contents) == 1
    assert client_contents[0][1] is False
    ctx_text = client_contents[0][0][0].parts[0].text
    assert 'window=code' in ctx_text
    assert 'daemon.py' not in ctx_text and 'abc123' not in ctx_text
    assert 'ws=4' in ctx_text
    assert 'mon=eDP-1' in ctx_text

    # 2. Switch window and send typed text -> injects updated context alongside user text
    voice.hypr_monitor._handle_event('activewindow', 'kitty,zsh')
    voice.send_text('close this')
    worker = asyncio.create_task(voice.send_inputs(session))
    await asyncio.sleep(0.15)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker
    assert len(client_contents) == 2
    assert client_contents[1][1] is True
    parts_text = [p.text for p in client_contents[1][0][0].parts]
    assert parts_text[0] == 'close this'
    assert any('window=kitty' in t for t in parts_text[1:])
    assert all('zsh' not in t and 'daemon.py' not in t for t in parts_text[1:])


@pytest.mark.asyncio
async def test_unified_dictation_mode_isolates_mic_and_streams_text():
    from voice.daemon import LiveVoice
    from voice.local_speech import LocalSpeechConfig
    from voice.playback import Playback
    from voice.speech import GateFrame

    emitted = []
    voice = LiveVoice(
        Playback('default'),
        config=SimpleNamespace(auto_vad=True, local_speech=LocalSpeechConfig(enabled=True), enable_tools=True),
        skills=SimpleNamespace(execute=AsyncMock()),
    )
    voice.connected = True
    voice.local_speech = SimpleNamespace(ready=True, config=LocalSpeechConfig(enabled=True), transcribe=AsyncMock())
    voice._dictation_transcriber = AsyncMock(side_effect=['Hello world.', 'Second line.\nNext.'])
    voice._dictation_emitter = lambda txt: emitted.append(txt)

    res = await voice.control_dictation('start')
    assert res['active'] is True
    assert voice.dictation_mode is True
    assert voice.status()['mode'] == 'dictation'
    assert voice.status()['dictation']['active'] is True

    session = SimpleNamespace(
        send_realtime_input=AsyncMock(),
        send_client_content=AsyncMock(),
    )
    queue = asyncio.Queue()
    speech_chunk = b'\x10\x05' * 320
    # Turn 1 while dictating
    queue.put_nowait((GateFrame(speech_chunk, opened=True), 0))
    queue.put_nowait((GateFrame(speech_chunk), 0))
    queue.put_nowait((GateFrame(speech_chunk, closed=True), 0))
    # Turn 2 left unclosed in buffer to test flush on stop
    queue.put_nowait((GateFrame(speech_chunk, opened=True), 0))
    queue.put_nowait((GateFrame(speech_chunk), 0))
    queue.put_nowait((GateFrame(speech_chunk), 0))

    worker = asyncio.create_task(voice._send_frames(session, queue))
    try:
        async with asyncio.timeout(2):
            while len(emitted) < 1 or len(voice._dictation_pcm) < 1920:
                await asyncio.sleep(0.01)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)

    # First closed segment streamed without hitting Gemini Live or local commands
    assert emitted == ['Hello world.']
    session.send_realtime_input.assert_not_awaited()
    session.send_client_content.assert_not_awaited()
    voice.skills.execute.assert_not_awaited()

    # Stopping dictation flushes remaining buffered speech cleanly
    stop_res = await voice.control_dictation('stop')
    assert stop_res['active'] is False
    assert voice.dictation_mode is False
    assert voice.status()['mode'] == 'conversation'
    assert emitted == ['Hello world.', 'Second line. Next.']


def test_dictation_transcription_uses_connector_stored_groq_key(monkeypatch):
    from voice.daemon import LiveVoice

    voice = LiveVoice.__new__(LiveVoice)
    voice.config = SimpleNamespace(api_key='', api_key_env='GEMINI_API_KEY')
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.setattr(
        'connectors.credentials.get',
        lambda name: 'test-groq-key' if name == 'GROQ_API_KEY' else '',
    )
    monkeypatch.setattr('control.budget.reserve', lambda *_args: None)

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        @staticmethod
        def read():
            return b'{"text":"recognized phrase"}'

    request_body = {}

    def fake_urlopen(request, **_kwargs):
        request_body['body'] = request.data
        return Response()

    monkeypatch.setattr('urllib.request.urlopen', fake_urlopen)
    assert voice._transcribe_dictation_cloud_sync(b'wav bytes') == 'recognized phrase'
    assert b'name="language"' not in request_body['body']


@pytest.mark.asyncio
async def test_dictation_uses_virtual_keyboard_when_external_typers_are_missing(monkeypatch):
    from voice.daemon import LiveVoice

    voice = LiveVoice.__new__(LiveVoice)
    voice._dictation_emitter = None
    voice._dictation_segments = []
    calls = {}

    class Process:
        returncode = 0

        async def communicate(self, payload):
            calls['payload'] = payload
            return b'', b''

    async def spawn(*args, **kwargs):
        calls['args'] = args
        calls['kwargs'] = kwargs
        return Process()

    monkeypatch.setattr('voice.daemon.shutil.which', lambda _name: None)
    monkeypatch.setattr('kernel.desktop_session.recover_desktop_environment', lambda _env: {})
    monkeypatch.setattr('kernel.secret_env.sanitized_subprocess_env', lambda _env: {})
    monkeypatch.setattr('voice.daemon.asyncio.create_subprocess_exec', spawn)

    assert await voice._type_dictated_text('spoken text')
    assert calls['args'][1].endswith('/control/wayland_keyboard.py')
    assert calls['payload'] == b'spoken text'


@pytest.mark.asyncio
async def test_unified_dictation_cancel_discards_unflushed_buffer_and_restores_mute():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    emitted = []
    voice = LiveVoice(Playback('default'))
    voice.muted = True
    voice._dictation_transcriber = AsyncMock(return_value='should not emit')
    voice._dictation_emitter = lambda txt: emitted.append(txt)

    await voice.control_dictation('start')
    assert voice.dictation_mode is True
    assert voice.muted is False
    voice._dictation_pcm.extend(b'\x10\x05' * 1600)

    res = await voice.control_dictation('cancel')
    assert res['active'] is False
    assert res['cancelled'] is True
    assert voice.dictation_mode is False
    assert voice.muted is True
    assert emitted == []
    voice._dictation_transcriber.assert_not_awaited()


@pytest.mark.asyncio
async def test_local_needs_confirmation_suppresses_local_tts_when_cloud_speaks():
    from voice.daemon import LiveVoice
    from voice.local_speech import LocalSpeechConfig
    from voice.playback import Playback

    skills = SimpleNamespace(
        execute=AsyncMock(return_value='{"status":"needs_confirmation","action":"lock_screen"}'),
    )
    voice = LiveVoice(
        Playback('default'),
        config=SimpleNamespace(auto_vad=True, local_speech=LocalSpeechConfig(enabled=True), enable_tools=True),
        skills=skills,
    )
    voice.connected = True
    voice._session = object()
    voice.local_speech = SimpleNamespace(
        ready=True,
        config=LocalSpeechConfig(enabled=True),
        transcribe=AsyncMock(return_value='lock the screen'),
    )
    voice.local_router = SimpleNamespace(
        ready=True,
        error='',
        last_inference_ms=None,
        route=AsyncMock(return_value=None),
        synthesize=AsyncMock(return_value=b'\x01\x00' * 100),
    )
    voice._recover_empty_reply = AsyncMock(return_value=True)
    skills.control = SimpleNamespace(executor=SimpleNamespace(
        pending_approval=MagicMock(side_effect=AssertionError("must not borrow another approval")),
    ))
    voice._confirmation_approval_id = "unrelated-approval"

    token = (voice.gate.accepted_turns, voice.player.generation)
    handled = await voice._try_local_command(b'\x01\x00' * 100, token)
    assert handled is True
    skills.execute.assert_awaited_once_with('lock_screen', {})
    assert voice.last_local_outcome == 'needs_confirmation'
    assert voice._confirmation_approval_id is None
    skills.control.executor.pending_approval.assert_not_called()
    voice._recover_empty_reply.assert_awaited_once()
    # Cloud spoken confirmation was requested, so local TTS must not play concurrently.
    voice.local_router.synthesize.assert_not_awaited()

    # Offline / when cloud spoken confirmation is not requested, local TTS still runs.
    voice._recover_empty_reply = AsyncMock(return_value=False)
    voice.connected = False
    voice.gate.accepted_turns += 1
    token_offline = (voice.gate.accepted_turns, voice.player.generation)
    handled_offline = await voice._try_local_command(b'\x01\x00' * 100, token_offline)
    assert handled_offline is True
    voice.local_router.synthesize.assert_awaited_once()



@pytest.mark.asyncio
async def test_unbound_tool_hold_cannot_borrow_control_approval():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    executor = SimpleNamespace(
        pending_approval=MagicMock(side_effect=AssertionError("must not borrow another approval")),
    )
    skills = SimpleNamespace(
        declarations=[{"name": "test_hold"}, {"name": "confirm_last"}],
        control=SimpleNamespace(executor=executor),
        execute_with_approval=AsyncMock(return_value=('{"status":"needs_confirmation"}', None)),
        execute=AsyncMock(),
        confirm_approval=AsyncMock(),
    )
    voice = LiveVoice(Playback("default"), skills=skills)
    voice._reply_authorized = True
    voice._confirmation_approval_id = "unrelated-control-approval"
    session = SimpleNamespace(send_tool_response=AsyncMock())
    await voice.handle_tools(SimpleNamespace(function_calls=[
        SimpleNamespace(id="unbound", name="test_hold", args={}),
    ]), session)
    assert voice._confirmation_approval_id is None
    executor.pending_approval.assert_not_called()
    voice.gate.accepted_turns += 1
    voice._user_text = "confirm"
    voice._input_finished = True
    await voice.handle_tools(SimpleNamespace(function_calls=[
        SimpleNamespace(id="reject-unbound", name="confirm_last", args={"heard_phrase": "confirm"}),
    ]), session)
    assert session.send_tool_response.await_args.kwargs["function_responses"][0].response["status"] == "failed"
    skills.confirm_approval.assert_not_awaited()
    skills.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("detached", [False, True])
async def test_stale_approval_completion_retains_receipt_without_rebinding(detached):
    from kernel.background_tasks import BackgroundTaskManager
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    started = asyncio.Event()
    release = asyncio.Event()
    interrupt = asyncio.Event()

    async def execute(name, args):
        if args["draft"] == "old":
            started.set()
            await release.wait()
            return "ERROR: This action needs spoken confirmation.", "old-receipt"
        return "ERROR: This action needs spoken confirmation.", "new-receipt"

    skills = SimpleNamespace(
        declarations=[{"name": "test_publish"}],
        execute_with_approval=execute,
    )
    voice = LiveVoice(Playback("default"), skills=skills)
    voice.background_manager = BackgroundTaskManager()
    voice._wait_for_user_speech_interruption = interrupt.wait
    voice._reply_authorized = True
    session = SimpleNamespace(send_tool_response=AsyncMock())
    old_call = asyncio.create_task(voice.handle_tools(SimpleNamespace(function_calls=[
        SimpleNamespace(id="old", name="test_publish", args={"draft": "old"}),
    ]), session))
    try:
        await asyncio.wait_for(started.wait(), 1)
        if detached:
            interrupt.set()
            await asyncio.wait_for(old_call, 1)
            started_response = session.send_tool_response.await_args.kwargs["function_responses"][0].response
            task_id = started_response["result"]["task_id"]
            interrupt.clear()
        voice.gate.accepted_turns += 1
        await voice.handle_tools(SimpleNamespace(function_calls=[
            SimpleNamespace(id="new", name="test_publish", args={"draft": "new"}),
        ]), session)
        assert voice._confirmation_approval_id == "new-receipt"
        latest_gate = voice._confirmation_gate_turn
        release.set()
        if detached:
            background = voice.background_manager._tasks[task_id]
            await asyncio.wait_for(background._asyncio_task, 1)
            await asyncio.sleep(0)
            assert background.result["approval_id"] == "old-receipt"
            assert background.status == "needs_confirmation"
            assert background.arguments == {"draft": "old"}
        else:
            await asyncio.wait_for(old_call, 1)
            old_response = session.send_tool_response.await_args.kwargs["function_responses"][0].response
            assert old_response["result"]["approval_id"] == "old-receipt"
        assert voice._confirmation_approval_id == "new-receipt"
        assert voice._confirmation_gate_turn == latest_gate
    finally:
        release.set()
        await old_call


@pytest.mark.asyncio
async def test_confirmation_does_not_block_voice_loop_on_executor_lock():
    from control.config import Config
    from control.skills import ControlSkills, UnifiedSkills
    from control.tools import Result
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    control = ControlSkills(Config())
    control.executor._tool_test_hold = MagicMock(return_value=Result(True, "executed"))
    _, approval_id = control.executor.hold_for_confirmation_with_id("test_hold", {})
    started = threading.Event()
    release = threading.Event()

    def busy_handler():
        with control.executor._lock:
            started.set()
            release.wait(1)

    worker = asyncio.create_task(asyncio.to_thread(busy_handler))
    voice = LiveVoice(Playback("default"), skills=UnifiedSkills(control_skills=control))
    voice._reply_authorized = True
    voice._user_text = "confirm"
    voice._input_finished = True
    voice._confirmation_approval_id = approval_id
    session = SimpleNamespace(send_tool_response=AsyncMock())
    try:
        assert await asyncio.to_thread(started.wait, 1)
        confirmation = asyncio.create_task(voice.handle_tools(SimpleNamespace(function_calls=[
            SimpleNamespace(id="busy-confirm", name="confirm_last", args={"heard_phrase": "confirm"}),
        ]), session))
        await asyncio.wait_for(confirmation, 0.3)
        assert not worker.done()
        control.executor._tool_test_hold.assert_not_called()
        assert session.send_tool_response.await_args.kwargs["function_responses"][0].response["status"] == "failed"
    finally:
        release.set()
        await worker
        await control.close()


@pytest.mark.asyncio
async def test_dictation_timeout_stops_process_and_does_not_replay(monkeypatch):
    from voice.daemon import LiveVoice

    voice = LiveVoice.__new__(LiveVoice)
    voice._dictation_emitter = None
    voice._dictation_segments = []
    spawned = []
    stopped = []

    class HangingProcess:
        returncode = None

        async def communicate(self, *_args):
            raise TimeoutError('hung')

    async def fake_spawn(*args, **_kwargs):
        spawned.append(args[0])
        return HangingProcess()

    async def fake_stop(proc):
        stopped.append(proc)

    monkeypatch.setattr('voice.daemon.shutil.which', lambda name: f'/usr/bin/{name}')
    monkeypatch.setattr('kernel.desktop_session.recover_desktop_environment', lambda _env: {})
    monkeypatch.setattr('kernel.secret_env.sanitized_subprocess_env', lambda _env: {})
    monkeypatch.setattr('voice.daemon.asyncio.create_subprocess_exec', fake_spawn)
    monkeypatch.setattr('voice.daemon.stop_process', fake_stop)

    assert await voice._type_dictated_text('hello world') is False
    assert spawned == ['/usr/bin/wtype']
    assert len(stopped) == 1


@pytest.mark.asyncio
async def test_vision_capture_stops_timed_out_subprocess(monkeypatch, tmp_path):
    from voice.daemon import LiveVoice

    voice = LiveVoice.__new__(LiveVoice)
    voice._camera_device = str(tmp_path / 'video0')
    (tmp_path / 'video0').write_bytes(b'')
    stopped = []

    class HangingProcess:
        returncode = None

        async def communicate(self):
            raise TimeoutError('hung')

    async def fake_spawn(*_args, **_kwargs):
        return HangingProcess()

    async def fake_stop(proc):
        stopped.append(proc)

    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    monkeypatch.setattr('voice.daemon.shutil.which', lambda name: f'/usr/bin/{name}')
    monkeypatch.setattr('voice.daemon.asyncio.create_subprocess_exec', fake_spawn)
    monkeypatch.setattr('voice.daemon.stop_process', fake_stop)

    assert await voice._capture_screen_frame() is None
    assert await voice._capture_camera_frame() is None
    assert len(stopped) == 2


@pytest.mark.asyncio
async def test_recover_empty_reply_resets_recovery_active_on_error():
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    voice = LiveVoice(Playback('default'))
    voice.connected = True
    voice._reply_authorized = True
    session = SimpleNamespace(send_client_content=AsyncMock(side_effect=RuntimeError('boom')))
    voice._session = session

    result = await voice._recover_empty_reply(session, status_text='test status')
    assert result is False
    assert voice._reply_recovery_active is False
    assert voice._status_reply_active is False


@pytest.mark.asyncio
async def test_handle_tools_logs_non_ok_and_avoids_stale_private_read_commit(monkeypatch, caplog):
    from voice.daemon import LiveVoice
    from voice.playback import Playback

    skills = SimpleNamespace(
        declarations=[{'name': 'read_terminal', 'description': 'read'}],
        execute=AsyncMock(return_value='{"ok": true, "status": "success", "completed": true, "text": "secret"}'),
    )
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    voice._user_text = 'read the terminal'
    voice._input_finished = True
    session = SimpleNamespace(send_tool_response=AsyncMock())

    monkeypatch.setattr('control.nlu.workspace_action', lambda name, _args: 'read_terminal' if name == 'read_terminal' else None)
    monkeypatch.setattr('kernel.awareness.read_snapshot', lambda _kind: {'window': 'a'})
    monkeypatch.setattr('kernel.workspace_observer.current_workspace', lambda: {'window': 'b'})

    with caplog.at_level('WARNING', logger='voice_layer'):
        await voice.handle_tools(SimpleNamespace(function_calls=[
            SimpleNamespace(id='pr-1', name='read_terminal', args={}),
        ]), session)

    sent = session.send_tool_response.await_args.kwargs['function_responses'][0].response
    assert sent['status'] == 'rejected'
    assert voice._last_tool['status'] == 'rejected'
    assert voice._last_tool['ok'] is False
    assert 'no longer current' in voice._last_tool['error']
    assert voice._action_evidence_verified is False
    assert voice._action_evidence_status == 'rejected'
    assert any('read_terminal returned rejected' in rec.message for rec in caplog.records)


@pytest.mark.asyncio
async def test_standby_detector_lock_serializes_reset_and_process():
    import threading

    from voice.standby import StandbyController

    overlap = False
    in_call = False
    guard = threading.Lock()

    class SlowDetector:
        phrases = ('hey jarvis',)
        peak_score = 0.0

        def reset(self):
            nonlocal overlap, in_call
            with guard:
                if in_call:
                    overlap = True
                in_call = True
            try:
                import time
                time.sleep(0.02)
            finally:
                with guard:
                    in_call = False

        def process(self, _frame):
            nonlocal overlap, in_call
            with guard:
                if in_call:
                    overlap = True
                in_call = True
            try:
                import time
                time.sleep(0.02)
                return False
            finally:
                with guard:
                    in_call = False

    controller = StandbyController(detector=SlowDetector())
    await asyncio.gather(
        asyncio.to_thread(controller._reset_detector),
        asyncio.to_thread(controller._process_detector_frame, b'\x00' * 640),
    )
    assert overlap is False


@pytest.mark.asyncio
async def test_playback_cancel_pending_tracks_cleanup_task():
    from voice.playback import Playback

    playback = Playback('default')
    gate = asyncio.Event()

    class DummyProcess:
        returncode = None
        stdin = None

        def terminate(self):
            pass

        async def wait(self):
            await gate.wait()

    playback.process = DummyProcess()
    playback.cancel_pending()
    assert len(playback._cleanup_tasks) == 1
    gate.set()
    await asyncio.gather(*list(playback._cleanup_tasks))
    assert len(playback._cleanup_tasks) == 0


@pytest.mark.asyncio
async def test_os_speaker_watchers_stop_process_on_cancel(monkeypatch):
    from voice import os_speaker

    stopped = []

    class FakeStdout:
        async def readline(self):
            await asyncio.Event().wait()

    class FakeProcess:
        returncode = None
        stdout = FakeStdout()

    async def fake_spawn(*_args, **_kwargs):
        return FakeProcess()

    async def fake_stop(proc):
        stopped.append(proc)

    monkeypatch.setattr('voice.os_speaker.asyncio.create_subprocess_exec', fake_spawn)
    monkeypatch.setattr('voice.os_speaker.stop_process', fake_stop)

    arbiter = SimpleNamespace(handle_event=AsyncMock())
    for watcher in (os_speaker.watch_dbus_notifications, os_speaker.watch_systemd_health):
        task = asyncio.create_task(watcher(arbiter))
        await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    assert len(stopped) == 2
