"""Regression coverage for silent tool replies and blocked provider reception."""
import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from voice.daemon import LiveVoice
from voice.downstream import DownstreamRouter
from voice.engine import NativeAudioEngine
from voice.playback import Playback


def content(**kwargs):
    return NS(server_content=NS(**kwargs))


@pytest.mark.asyncio
async def test_local_filler_does_not_complete_real_tool_answer(tmp_path):
    pcm = b'\x01\x00' * 480
    (tmp_path / 'thinking.pcm').write_bytes(pcm)
    config = NS(fillers=NS(enable_local_fillers=True, filler_audio_dir=str(tmp_path),
                           phrases=[{'context': 'test', 'file': 'thinking.pcm'}]))
    voice = LiveVoice(Playback('test'), config=config)
    # Legacy custom files must not replace the matching short voice cache.
    voice._reply_notices['ack_short_sure'] = pcm
    voice._reply_authorized = voice._waiting = True
    voice._play_filler_reflex('test')
    assert voice.player.queued_bytes == len(pcm)
    assert not voice._reply_started
    voice._tool_response_pending = True
    await voice.handle(content(turn_complete=True))
    assert voice._reply_authorized
    await voice.handle(content(model_turn=NS(parts=[NS(inline_data=NS(data=pcm))])))
    assert voice.player.queued_bytes == len(pcm)  # Real speech replaces queued filler.
    await voice.handle(content(turn_complete=True))
    assert not voice._reply_authorized


@pytest.mark.asyncio
async def test_tool_boundary_after_pre_tool_audio_keeps_answer_authorized():
    voice = LiveVoice(Playback('test'))
    voice._reply_authorized = voice._reply_started = True
    voice._tool_response_pending = True
    await voice.handle(content(turn_complete=True))
    assert voice._reply_authorized
    assert voice._tool_intermediate_received


@pytest.mark.asyncio
async def test_slow_tool_does_not_block_receive_and_is_cancelled_on_disconnect():
    started, interrupted, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
    voice = LiveVoice(Playback('test'))
    voice._reply_authorized = True

    async def slow_tool(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    voice.handle_tools = slow_tool
    voice.player.interrupt = AsyncMock(side_effect=interrupted.set)

    class Session:
        async def receive(self):
            yield NS(tool_call=NS(function_calls=[]))
            await started.wait()
            yield content(interrupted=True)
            await asyncio.Event().wait()

    worker = asyncio.create_task(voice.receive(Session()))
    try:
        await asyncio.wait_for(interrupted.wait(), .5)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_queued_action_from_ended_turn_is_not_executed():
    from google.genai import types

    started, release, rejected = asyncio.Event(), asyncio.Event(), asyncio.Event()
    voice = LiveVoice(Playback('test'))
    voice._reply_authorized = True
    calls = []

    async def execute(call, session):
        calls.append(call.function_calls[0].id)
        started.set()
        await release.wait()

    voice.handle_tools = execute

    class Session:
        async def send_tool_response(self, function_responses):
            assert function_responses[0].response['status'] == 'not_run'
            rejected.set()

        async def receive(self):
            for name in ['first', 'stale']:
                yield types.LiveServerMessage(tool_call=types.LiveServerToolCall(
                    function_calls=[types.FunctionCall(id=name, name='test_action', args={})]))
                await started.wait()
            voice.player.generation += 1
            release.set()
            await asyncio.Event().wait()

    worker = asyncio.create_task(voice.receive(Session()))
    try:
        await asyncio.wait_for(rejected.wait(), 1)
        assert calls == ['first']
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_receive_preserves_boundary_during_tool_and_plays_result():
    from google.genai import types

    started, release, answered = asyncio.Event(), asyncio.Event(), asyncio.Event()
    pcm = b'\x01\x00' * 480
    skills = NS(declarations=[{'name': 'test_action'}])

    async def execute(*args):
        started.set()
        await release.wait()
        return {'done': True}

    skills.execute = execute
    voice = LiveVoice(Playback('test'), skills=skills)
    voice._reply_authorized = voice._waiting = True
    boundary_seen = asyncio.Event()
    original = voice.handle

    async def handle(event, session):
        await original(event, session)
        if getattr(getattr(event, 'server_content', None), 'turn_complete', False):
            boundary_seen.set()

    voice.handle = handle

    class Session:
        send_tool_response = AsyncMock(side_effect=lambda **_: answered.set())

        async def receive(self):
            yield types.LiveServerMessage(tool_call=types.LiveServerToolCall(
                function_calls=[types.FunctionCall(id='one', name='test_action', args={})]))
            await started.wait()
            yield content(turn_complete=True)
            release.set()
            await answered.wait()
            yield content(model_turn=NS(parts=[NS(inline_data=NS(data=pcm))]))
            yield content(turn_complete=True)
            await asyncio.Event().wait()

    worker = asyncio.create_task(voice.receive(Session()))
    try:
        await asyncio.wait_for(boundary_seen.wait(), 1)
        # Let the real response and final boundary pass through the receiver.
        async with asyncio.timeout(1):
            while voice._reply_authorized:
                await asyncio.sleep(0)
        assert voice.player.queued_bytes == len(pcm)
        assert voice._pending_tool_batches == 0
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


class BrokenStatus:
    def __bool__(self):
        raise RuntimeError("primary playback failure")


class BrokenFade:
    def __getitem__(self, _index):
        raise ValueError("secondary fade failure")


def test_output_callback_survives_both_failures(caplog):
    deferred = []
    loop = Mock()
    loop.call_soon_threadsafe.side_effect = lambda callback, *args: deferred.append((callback, args))
    engine = NativeAudioEngine(loop=loop)
    working_fade = engine._fade_out_edge
    engine._fade_out_edge = BrokenFade()
    engine._playback_primed = True
    engine._playback_need_fade_in = False
    engine._last_output_sample = np.int16(1000)
    samples = np.full((engine.output_block_size, 1), 1000, dtype=np.int16)

    with caplog.at_level(logging.WARNING, logger="jarvis.audio"):
        for count in range(1, 22):
            samples.fill(1000)
            engine._output_callback(samples, len(samples), None, BrokenStatus())
            assert not samples.any()
            assert not engine._playback_primed
            assert engine._playback_need_fade_in
            assert engine._last_output_sample == 0
            assert engine.output_callback_errors == count
            assert engine.playback_recoveries == count
        assert not caplog.records  # Audio callback must defer logging.
        assert len(deferred) == 2  # Existing warning cadence: first and every twentieth.
        for callback, args in deferred:
            callback(*args)

    assert len(caplog.records) == 2
    assert all("primary playback failure" in record.message for record in caplog.records)
    assert all("secondary fade failure" in record.message for record in caplog.records)

    engine._fade_out_edge = working_fade
    engine.enqueue_playback(np.full(len(samples), 1000, dtype=np.int16).tobytes())
    engine.mark_turn_complete()
    engine._output_callback(samples, len(samples), None, None)
    assert samples.any()
    assert engine.output_callback_errors == 21


def test_notification_errors_are_deferred_and_do_not_undo_barge_in(caplog):
    loop = Mock()
    loop.is_running.return_value = False
    on_state = Mock(side_effect=ValueError("state observer unavailable"))
    on_barge = Mock(side_effect=RuntimeError("barge observer unavailable"))
    engine = NativeAudioEngine(loop=loop, on_state_change=on_state, on_barge_in=on_barge)
    frame = np.full(engine.output_block_size, 1000, dtype=np.int16).tobytes()

    with caplog.at_level(logging.DEBUG, logger="jarvis.audio"):
        for generation in range(1, 11):
            engine.enqueue_playback(frame)
            engine.trigger_barge_in()
            assert engine.active_generation == generation
            assert engine.state == "barged_in"
            assert engine.c_output_queue.empty()
        assert len(loop.call_soon_threadsafe.call_args_list) == 2
        assert not caplog.records
        for call in loop.call_soon_threadsafe.call_args_list:
            call.args[0](*call.args[1:])
        before = on_barge.call_count
        engine.trigger_barge_in(notify_orchestrator=False)
        assert on_barge.call_count == before

    assert on_barge.call_count == 10
    assert {record.message for record in caplog.records} == {
        "State change notification failed", "Explicit barge-in notification failed",
    }
    assert all(record.exc_info for record in caplog.records)


def test_filler_read_failure_still_generates_fallback(tmp_path, monkeypatch, caplog):
    filename = "custom.pcm"
    (tmp_path / filename).write_bytes(b"\x01\x00")

    def blocked_read(_path):
        raise PermissionError("PCM not readable")

    monkeypatch.setattr(Path, "read_bytes", blocked_read)
    with caplog.at_level(logging.WARNING, logger="jarvis.audio.downstream"):
        router = DownstreamRouter(
            filler_audio_dir=tmp_path,
            phrase_definitions=[{"context": "falling_back", "file": filename, "duration_ms": 10}],
        )

    assert router._precharged_fillers["falling_back"] == router._generate_procedural_filler(10)
    assert len(caplog.records) == 1
    assert isinstance(caplog.records[0].exc_info[1], PermissionError)
