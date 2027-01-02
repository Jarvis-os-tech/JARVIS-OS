"""Bounded feedback and speech-only recovery for missing provider audio."""
import asyncio
import struct
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from voice.daemon import LiveVoice, connect_session
from voice.playback import Playback


def voice():
    instance = LiveVoice(Playback('test'))
    instance.connected = True
    instance._reply_authorized = instance._waiting = True
    instance._reply_notices = {'reply_waiting': bytes(960), 'reply_unavailable': bytes(1920)}
    return instance


def completed():
    return NS(server_content=NS(turn_complete=True))


@pytest.mark.asyncio
@pytest.mark.parametrize('text', ['Jarvis', 'Jarvis, Jarvis!', 'Jarvis Jarvijs', 'Hey Jarvis...', 'జార్విస్', 'जार्विस'])
async def test_awake_name_call_plays_audio_without_authorizing_tools(text):
    instance = voice()
    await instance.handle(NS(server_content=NS(input_transcription=NS(text=text, finished=True))))
    assert not instance._tool_turn_authorized()
    await instance.handle(NS(server_content=NS(model_turn=NS(parts=[
        NS(inline_data=NS(data=b'\x01\x00' * 480))]))))
    assert instance.player.queued_bytes == 960


@pytest.mark.asyncio
async def test_name_prefix_waits_for_rest_of_request():
    instance = voice()
    instance._speech_closed_at = asyncio.get_running_loop().time()
    await instance.handle(NS(server_content=NS(input_transcription=NS(text='Jarvis', finished=False))))
    assert instance._hold_for_transcript()
    await instance.handle(NS(server_content=NS(input_transcription=NS(text=', wait', finished=True))))
    assert instance._quiet_turn and not instance._reply_authorized


@pytest.mark.asyncio
async def test_silent_name_call_gets_one_speech_only_retry(monkeypatch):
    instance = voice()
    instance._session = NS(send_client_content=AsyncMock())
    instance._speech_closed_at = instance._reply_wait_started_at = instance._last_progress = 10
    instance._user_text = 'Jarvis, Jarvis'
    monkeypatch.setattr('voice.daemon.time', NS(monotonic=lambda: 12))
    monkeypatch.setattr('voice.daemon.asyncio.sleep', AsyncMock(side_effect=[None, None, asyncio.CancelledError]))
    with pytest.raises(asyncio.CancelledError):
        await instance.monitor_response()
    instance._session.send_client_content.assert_awaited_once()
    assert 'listening' in instance._session.send_client_content.await_args.kwargs['turns'][0].parts[0].text
    assert not instance._tool_turn_authorized()


@pytest.mark.asyncio
async def test_stalled_tool_answer_after_preamble_recovers_once_without_extending_deadline(monkeypatch):
    instance = voice()
    instance._session = NS(send_client_content=AsyncMock())
    instance._reply_started = True
    instance._tool_answer_pending = True
    instance._reply_wait_started_at = instance._last_progress = 10
    instance._user_text = 'What is the volume?'
    instance.resume_handle = 'old'
    clock = NS(now=18)
    monkeypatch.setattr('voice.daemon.time', NS(monotonic=lambda: clock.now))
    with monkeypatch.context() as scoped:
        scoped.setattr('voice.daemon.asyncio.sleep', AsyncMock(
            side_effect=[None, None, asyncio.CancelledError]))
        with pytest.raises(asyncio.CancelledError):
            await instance.monitor_response()
    instance._session.send_client_content.assert_awaited_once()
    assert instance._reply_recovery_active and instance._last_progress == 10
    clock.now = 29
    monkeypatch.setattr('voice.daemon.asyncio.sleep', AsyncMock(side_effect=[None, asyncio.CancelledError]))
    with pytest.raises(ConnectionError, match='Please repeat'):
        await instance.monitor_response()
    assert instance.resume_handle is None


@pytest.mark.asyncio
async def test_post_tool_audio_wins_while_stall_recovery_waits():
    instance = voice()
    instance._reply_started = instance._tool_answer_pending = True
    session = NS(send_client_content=AsyncMock())
    async with instance.send_lock:
        recovery = asyncio.create_task(instance._recover_empty_reply(session, stalled=True))
        await asyncio.sleep(0)
        await instance.handle(NS(server_content=NS(model_turn=NS(parts=[
            NS(inline_data=NS(data=b'\x01\x00' * 480))]))))
    assert not await recovery
    session.send_client_content.assert_not_awaited()
    assert instance.player.queued_bytes == 960


def test_bundled_feedback_contains_bounded_non_silent_pcm():
    root = Path(__file__).resolve().parents[1]
    assets = root / 'voice/assets' if (root / 'voice/assets').exists() else root / 'voice_layer/assets'
    for name in ('reply_waiting.pcm', 'reply_unavailable.pcm', 'filler_hmm.pcm',
                 'filler_ah.pcm', 'filler_sure.pcm', 'filler_on_it.pcm'):
        pcm = (assets / name).read_bytes()
        assert 12000 <= len(pcm) <= 480000
        assert len(pcm) % 2 == 0
        assert max(abs(sample[0]) for sample in struct.iter_unpack('<h', pcm)) > 1000


@pytest.mark.asyncio
async def test_empty_answer_retries_once_then_speaks_failure_notice():
    instance = voice()
    session = NS(send_client_content=AsyncMock())
    await instance.handle(completed(), session)
    assert instance._reply_authorized
    assert instance._reply_recovery_active
    session.send_client_content.assert_awaited_once()
    await instance.handle(completed(), session)
    session.send_client_content.assert_awaited_once()
    assert not instance._reply_authorized
    assert instance.player.queued_bytes == len(instance._reply_notices['reply_unavailable'])
    assert instance.last_error == 'No spoken answer was received.'

@pytest.mark.asyncio
async def test_silent_provider_pcm_keeps_one_shot_recovery_eligible():
    instance = voice()
    session = NS(send_client_content=AsyncMock())
    await instance.handle(
        NS(server_content=NS(model_turn=NS(parts=[
            NS(inline_data=NS(data=bytes(960)))]))),
        session,
    )
    assert instance.provider_audio_bytes == 960
    assert not instance._reply_started
    assert instance._waiting
    assert instance.player.queued_bytes == 0
    await instance.handle(completed(), session)
    assert instance._reply_recovery_active
    session.send_client_content.assert_awaited_once()

@pytest.mark.asyncio
async def test_recovered_audio_plays_and_recovery_cannot_repeat_an_action():
    instance = voice()
    execute = AsyncMock()
    instance.skills = NS(declarations=[{'name': 'system_control'}], execute=execute)
    session = NS(send_client_content=AsyncMock(), send_tool_response=AsyncMock())
    await instance.handle(completed(), session)
    await instance.handle_tools(NS(function_calls=[
        NS(id='recovery-action', name='system_control', args={})]), session)
    execute.assert_not_awaited()
    assert not session.send_tool_response.call_args.kwargs['function_responses'][0].response['ok']
    await instance.handle(NS(server_content=NS(model_turn=NS(parts=[
        NS(inline_data=NS(data=b'\x01\x00' * 480))]))), session)
    await instance.handle(completed(), session)
    assert instance.player.queued_bytes == 960
    assert not instance._reply_authorized
    assert instance.last_error == ''


@pytest.mark.asyncio
async def test_recovery_send_failure_records_failure_and_plays_notice():
    instance = voice()
    await instance.handle(completed(), NS(send_client_content=AsyncMock(side_effect=OSError)))
    assert instance.player.queued_bytes == len(instance._reply_notices['reply_unavailable'])
    assert not instance._reply_authorized

@pytest.mark.asyncio
async def test_spoken_preamble_does_not_hide_missing_task_result():
    instance = voice()
    instance._reply_started = True  # e.g. "I'll check that."
    instance.skills = NS(declarations=[{'name': 'test_action'}],
                         execute=AsyncMock(return_value={'ok': True}))
    session = NS(send_tool_response=AsyncMock(), send_client_content=AsyncMock())
    await instance.handle_tools(NS(function_calls=[
        NS(id='task', name='test_action', args={})]), session)
    await instance.handle(completed(), session)  # Intermediate tool boundary
    await instance.handle(completed(), session)  # No spoken result followed
    session.send_client_content.assert_awaited_once()
    instance.skills.execute.assert_awaited_once()
    assert instance._reply_authorized


@pytest.mark.asyncio
async def test_new_speech_wins_over_an_old_recovery_waiting_for_send_lock():
    instance = voice()
    session = NS(send_client_content=AsyncMock())
    await instance.send_lock.acquire()
    worker = asyncio.create_task(instance.handle(completed(), session))
    await asyncio.sleep(0)
    instance._start_reply_watch()
    instance.gate.active = True
    instance.send_lock.release()
    await worker
    session.send_client_content.assert_not_awaited()
    assert instance._reply_authorized
    assert not instance._reply_recovery_active
    assert instance.player.queued_bytes == 0


@pytest.mark.asyncio
async def test_wait_feedback_is_once_per_turn_and_does_not_reset_watchdog(monkeypatch):
    instance = voice()
    instance._request_contextual_update = AsyncMock(return_value=True)
    instance._last_progress = 10
    cycles = 0

    async def cycle(_):
        nonlocal cycles
        cycles += 1
        if cycles > 3:
            raise asyncio.CancelledError

    monkeypatch.setattr('voice.daemon.asyncio.sleep', cycle)
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 26)
    with pytest.raises(asyncio.CancelledError):
        await instance.monitor_response()
    assert instance.player.queued_bytes == 0
    instance._request_contextual_update.assert_not_awaited()
    assert instance._last_progress == 10
    assert instance.response_delayed
    assert not instance._reply_started


@pytest.mark.asyncio
@pytest.mark.parametrize('blocked', ['muted', 'speech', 'standby'])
async def test_feedback_and_recovery_respect_private_or_active_input(blocked):
    instance = voice()
    if blocked == 'muted':
        instance.muted = True
    elif blocked == 'speech':
        instance.gate.active = True
    else:
        instance.standby._requested.set()
    session = NS(send_client_content=AsyncMock())
    assert not instance._play_reply_notice('reply_waiting')
    assert not await instance._recover_empty_reply(session)
    await instance.announce_reply_failure()
    session.send_client_content.assert_not_awaited()
    assert instance.player.queued_bytes == 0


@pytest.mark.asyncio
async def test_offline_failure_uses_local_player_without_cloud():
    instance = voice()
    instance.connected = False

    async def playback():
        while True:
            _, data = await instance.player.queue.get()
            instance.player.queued_bytes -= len(data)

    instance.player.run = playback
    await asyncio.wait_for(instance.announce_reply_failure(), 1)
    assert instance.player.queued_bytes == 0
    assert instance.player.queue.empty()


@pytest.mark.asyncio
async def test_connection_timeout_only_bounds_setup(monkeypatch):
    monkeypatch.setattr('voice.daemon.CONNECT_TIMEOUT_SECONDS', .01)

    class Connection:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            pass

    client = NS(live=NS(connect=lambda **_: Connection()))
    async with connect_session(client):
        await asyncio.sleep(.02)

    class Stalled(Connection):
        async def __aenter__(self):
            await asyncio.Event().wait()

    client.live.connect = lambda **_: Stalled()
    with pytest.raises(TimeoutError):
        async with connect_session(client):
            pytest.fail('Stalled setup must not connect')


@pytest.mark.asyncio
async def test_tool_circuit_breaker_terminates_loop():
    instance = voice()
    session = NS(send_tool_response=AsyncMock())
    instance._user_text = 'Open the browser'  # PC request, no phone

    # First attempt: phone_control should be intercepted by NLU Gate
    tool_call1 = NS(function_calls=[NS(id='c1', name='phone_control', args={'action': 'status'})])
    await instance.handle_tools(tool_call1, session)
    res1 = session.send_tool_response.call_args.kwargs['function_responses'][0].response
    assert not res1['ok']
    assert res1['status'] == 'conversational_intent_required'
    assert instance._turn_rejected_tools == 1
    assert 'phone_control' in instance._turn_blocked_tools

    # Second attempt to call the same blocked tool: circuit breaker blocks it immediately
    tool_call2 = NS(function_calls=[NS(id='c2', name='phone_control', args={'action': 'status'})])
    await instance.handle_tools(tool_call2, session)
    res2 = session.send_tool_response.call_args.kwargs['function_responses'][0].response
    assert not res2['ok']
    assert res2['status'] == 'blocked'
    assert 'already rejected' in res2['error']

    # Third attempt with another tool: circuit breaker trips due to limit
    tool_call3 = NS(function_calls=[NS(id='c3', name='enter_standby', args={})])
    await instance.handle_tools(tool_call3, session)
    res3 = session.send_tool_response.call_args.kwargs['function_responses'][0].response
    assert not res3['ok']
    assert res3['status'] == 'stopped'
    assert 'Action limit reached' in res3['error']


@pytest.mark.asyncio
async def test_rejected_tool_suppresses_reply_waiting(monkeypatch):
    instance = voice()
    instance._start_reply_watch()
    instance._turn_rejected_tools = 1  # Tool was rejected
    instance._last_progress = 10
    instance._session = NS(send_client_content=AsyncMock())

    cycles = 0

    async def cycle(_):
        nonlocal cycles
        cycles += 1
        if cycles > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr('voice.daemon.asyncio.sleep', cycle)
    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 16)
    with pytest.raises(asyncio.CancelledError):
        await instance.monitor_response()

    # "reply_waiting" audio clip MUST NOT be queued!
    assert instance.player.queue.empty()
    assert not instance._waiting_notice_played


@pytest.mark.asyncio
@pytest.mark.parametrize('combined', [False, True])
async def test_recovery_interruption_consumes_only_the_old_boundary(combined):
    instance = voice()
    session = NS(send_client_content=AsyncMock())
    instance._user_text = 'Search the web for the latest release.'
    instance._tool_answer_pending = instance._tool_intermediate_received = True
    assert await instance._recover_empty_reply(session, stalled=True)
    await instance.handle(NS(server_content=NS(interrupted=True, turn_complete=combined)), session)
    pcm = NS(server_content=NS(model_turn=NS(parts=[NS(inline_data=NS(data=b'\x01\x00' * 480))])))
    if not combined:
        await instance.handle(pcm, session)
        assert instance.player.queue.empty()
        await instance.handle(completed(), session)
    assert instance._reply_authorized and not instance._tool_turn_authorized()
    await instance.handle(pcm, session)
    await instance.handle(completed(), session)
    assert instance.player.queued_bytes == 960
    assert not instance.last_error and not instance._reply_authorized
    session.send_client_content.assert_awaited_once()


@pytest.mark.asyncio
async def test_slow_first_audio_is_not_interrupted_by_premature_recovery(monkeypatch):
    instance = voice()
    instance._user_text = 'Explain the difference.'
    instance._reply_wait_started_at = instance._last_progress = 10
    instance._session = NS(send_client_content=AsyncMock())
    monkeypatch.setattr('voice.daemon.time', NS(monotonic=lambda: 13))
    monkeypatch.setattr('voice.daemon.asyncio.sleep', AsyncMock(side_effect=[None, asyncio.CancelledError]))
    with pytest.raises(asyncio.CancelledError):
        await instance.monitor_response()
    instance._session.send_client_content.assert_not_awaited()
