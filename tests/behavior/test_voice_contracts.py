"""Deterministic behavior-gate checks for the active voice daemon."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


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
        'text': 'analyze this script',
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
    assert any('analyze this script' in t for t in parts1_text)
    assert any('Attached file: math_utils.py' in t for t in parts1_text)
    assert any('def add(a, b):' in t for t in parts1_text)

    # Verify image attachment turn
    turn2_content = sent_turns[1][0][0]
    assert any('screenshot.png' in getattr(p, 'text', '') for p in turn2_content.parts)
    assert any(getattr(getattr(p, 'inline_data', None), 'mime_type', '') == 'image/png' for p in turn2_content.parts)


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
async def test_spoken_confirmation_needs_real_new_turn():
    from voice.daemon import LiveVoice
    from voice.playback import Playback
    skills = SimpleNamespace(declarations=[{'name': 'confirm_last'}], execute=AsyncMock(return_value='done'))
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    session = SimpleNamespace(send_tool_response=AsyncMock())
    voice._user_text = 'confirm'
    voice._confirmation_gate_turn = voice.gate.accepted_turns
    await voice.handle_tools(SimpleNamespace(function_calls=[SimpleNamespace(id='blocked', name='confirm_last', args={'heard_phrase': 'confirm'})]), session)
    skills.execute.assert_not_awaited()
    voice.gate.accepted_turns += 1
    await voice.handle_tools(SimpleNamespace(function_calls=[SimpleNamespace(id='new-turn', name='confirm_last', args={'heard_phrase': 'confirm'})]), session)
    skills.execute.assert_awaited_once()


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
    skills.execute.assert_awaited_once()
    assert session.send_tool_response.await_count == 2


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
