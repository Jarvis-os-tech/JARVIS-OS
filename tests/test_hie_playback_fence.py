"""Playback cancellation fences in-flight audio without resetting a live turn."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from voice.playback import Playback


async def until(predicate):
    async with asyncio.timeout(1):
        while not predicate():
            await asyncio.sleep(0)


def process(*, drain=None):
    return NS(returncode=None, stdin=NS(write=Mock(), drain=drain or AsyncMock(), close=Mock()),
              wait=AsyncMock(return_value=0), terminate=Mock(), kill=Mock())


@pytest.mark.asyncio
async def test_orbit_mic_toggle_keeps_streaming_the_same_reply(tmp_path, monkeypatch):
    from kernel.ipc import start_control_server
    from voice.__main__ import main
    from voice.daemon import LiveVoice
    from voice.ipc import ControlServer

    player = Playback('test')
    sink = process()
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', AsyncMock(return_value=sink))
    monkeypatch.setattr('voice.playback.time', NS(monotonic=lambda: 100.0))
    voice = LiveVoice(player, barge_in=True)
    voice.connected = voice._reply_authorized = True
    path = tmp_path / 'mic.sock'
    monkeypatch.setattr('voice.config.SOCKET_PATH', path)
    server = ControlServer(status_provider=voice.status, toggle_mute_cb=lambda: voice.change_mute(not voice.muted))
    async with await start_control_server(server._handle_client, path):
        worker = asyncio.create_task(player.run())
        try:
            for index, muted in enumerate((False, True, False, True)):
                if index:
                    assert await asyncio.to_thread(main, ['listen', 'toggle-mic']) == 0
                assert voice.muted is muted
                chunk = bytes([index + 1, 0]) * 480
                content = NS(model_turn=NS(parts=[NS(inline_data=NS(data=chunk))]))
                if muted:
                    content.input_transcription = NS(text='ignore this')
                    assert not voice.status()['listening']
                    assert voice.status()['state'] == 'speaking'
                await voice.handle(NS(server_content=content))
                expected = (index + 1) * len(chunk)
                await until(lambda target=expected: player.drained_bytes == target)
                sink.stdin.write.assert_called_with(chunk)
            await voice.handle(NS(server_content=NS(turn_complete=True)))
            assert player.reply_complete and not voice._reply_authorized
            assert voice.recognized_input_events == 0
            sink.terminate.assert_not_called()
            assert sink.stdin.write.call_count == 4

            reader = asyncio.StreamReader()
            reader.feed_data(bytes(640))
            reader.feed_eof()
            capture = asyncio.Queue()
            await voice._capture_audio(reader, capture)
            assert capture.empty()
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_preserving_cancel_during_prime_discards_old_chunk():
    player = Playback('test')
    spawned = process()
    spawn = AsyncMock(return_value=spawned)
    from unittest.mock import patch

    worker = None
    with patch('voice.playback.asyncio.create_subprocess_exec', spawn):
        worker = asyncio.create_task(player.run())
        try:
            player.enqueue(b'\x01\x00')
            await until(lambda: player._writing)
            generation = player.generation
            assert player.cancel_pending(preserve_generation=True) is None
            assert player.generation == generation
            assert not player.busy
            player.enqueue(b'\x02\x00')
            player.finish_reply()
            await until(lambda: spawned.stdin.write.called)
            assert spawned.stdin.write.call_args_list == [((b'\x02\x00',),)]
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_preserving_cancel_during_spawn_stops_unpublished_process():
    player = Playback('test')
    started, release = asyncio.Event(), asyncio.Event()
    spawned = process()

    async def spawn(*args, **kwargs):
        started.set()
        await release.wait()
        return spawned

    from unittest.mock import patch
    with patch('voice.playback.asyncio.create_subprocess_exec', spawn):
        preparing = asyncio.create_task(player.prepare())
        await started.wait()
        generation = player.generation
        assert player.cancel_pending(preserve_generation=True) is None
        release.set()
        assert not await preparing
    assert player.generation == generation
    assert player.process is None
    spawned.terminate.assert_called_once()
    spawned.wait.assert_awaited_once()


@pytest.mark.asyncio
async def test_preserving_cancel_during_drain_fences_old_audio_and_accounting():
    player = Playback('test')
    drain_old, drain_new = asyncio.Event(), asyncio.Event()
    old_process, new_process = process(drain=AsyncMock(side_effect=drain_old.wait)), process(
        drain=AsyncMock(side_effect=drain_new.wait))
    spawned = iter((old_process, new_process))

    from unittest.mock import patch
    with patch('voice.playback.asyncio.create_subprocess_exec',
               AsyncMock(side_effect=lambda *args, **kwargs: next(spawned))):
        worker = asyncio.create_task(player.run())
        try:
            player.enqueue(b'\x01\x00' * 480)
            await until(lambda: old_process.stdin.write.called)
            generation = player.generation
            assert player.cancel_pending(preserve_generation=True) is old_process
            assert player.generation == generation
            assert player.playback_until == 0
            assert not player.busy

            drain_old.set()
            player.enqueue(b'\x02\x00' * 480)
            player.finish_reply()
            await until(lambda: new_process.stdin.write.called)
            assert player.playback_until == 0  # Old drain completion added no playback time.
            assert old_process.stdin.write.call_args_list == [((b'\x01\x00' * 480,),)]
            assert new_process.stdin.write.call_args_list == [((b'\x02\x00' * 480,),)]
            drain_new.set()
            await until(lambda: player.playback_until > 0)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize('sample,expected', [(b'\x00\x00', 'thinking'), (b'\x00\x01', 'speaking')])
async def test_speaking_requires_nonzero_pcm_drained_to_live_player(monkeypatch, sample, expected):
    from voice.daemon import LiveVoice

    player = Playback('test')
    voice = LiveVoice(player)
    voice.connected = True
    drain = asyncio.Event()
    sink = process(drain=AsyncMock(side_effect=drain.wait))
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', AsyncMock(return_value=sink))
    monkeypatch.setattr('voice.playback.time', NS(monotonic=lambda: 100.0))
    player.enqueue(sample * 480)
    assert voice.status()['state'] == 'thinking'
    worker = asyncio.create_task(player.run())
    try:
        await until(lambda: sink.stdin.drain.called)
        status = voice.status()
        assert status['state'] == status['connection_state'] == 'thinking'
        assert not status['listening']
        drain.set()
        await until(lambda: player.first_write_at is not None)
        status = voice.status()
        assert status['state'] == status['connection_state'] == expected
        sink.returncode = 1
        assert voice.status()['state'] != 'speaking'
        player.cancel_pending()
        assert voice.status()['listening']
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@pytest.mark.asyncio
async def test_sink_exit_during_drain_reaches_supervisor_and_allows_recovery(monkeypatch):
    player = Playback('test')
    broken, healthy = process(), process()
    broken.stdin.drain.side_effect = lambda: setattr(broken, 'returncode', 1)
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', AsyncMock(side_effect=[broken, healthy]))
    player.enqueue(b'\x01\x00' * 480)
    with pytest.raises(RuntimeError, match='Audio output process exited'):
        await asyncio.wait_for(player.run(), 1)
    assert not player.speaking and not player.busy
    player.enqueue(b'\x02\x00' * 480)
    worker = asyncio.create_task(player.run())
    try:
        await until(lambda: player.first_write_at is not None)
        healthy.stdin.write.assert_called_once_with(b'\x02\x00' * 480)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


def test_ordinary_cancel_still_advances_generation_and_epoch():
    player = Playback('test')
    player.enqueue(b'\x01\x00')
    assert player.cancel_pending() is None
    assert player.generation == 1
    assert player._epoch == 1
    assert player.queue.empty()
