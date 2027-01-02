"""Synthetic voice-turn reliability checks; no provider or desktop is used."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from skills.input_bar import TestBar as InputBar
from voice.daemon import LiveVoice
from voice.playback import Playback


def event_for_tools(*calls):
    return NS(
        session_resumption_update=None,
        server_content=None,
        tool_call=NS(function_calls=list(calls)),
    )


def accepted_result():
    return {'ok': True, 'status': 'completed', 'completed': True}


@pytest.mark.asyncio
@pytest.mark.parametrize('source', ['send_text', 'send_input', 'input_bar'])
async def test_correction_between_tool_calls_stops_stale_target_batch(monkeypatch, source):
    monkeypatch.setattr('control.nlu.NLUEngine.validate_tool_intent', lambda *args, **kwargs: (True, ''))
    voice = LiveVoice(Playback('test'))
    voice._reply_authorized = True
    voice._user_text = 'Apply the original target'
    calls = []
    bar = InputBar()
    received = asyncio.Event()
    input_worker = None

    async def send(**kwargs):
        received.set()

    session = NS(send_tool_response=AsyncMock(), send_client_content=send)

    async def execute(name, arguments):
        nonlocal input_worker
        calls.append((name, dict(arguments)))
        if name == 'prepare_target':
            correction = 'Correction: apply the revised target'
            if source == 'send_text':
                voice.send_text(correction)
            elif source == 'send_input':
                voice.send_input({'text': correction})
            else:
                bar.items.put_nowait({'text': correction})
            input_worker = asyncio.create_task(voice.send_inputs(session))
            await asyncio.wait_for(received.wait(), 1)
        return accepted_result()

    voice.skills = NS(
        declarations=[{'name': 'prepare_target'}, {'name': 'apply_target'}],
        execute=AsyncMock(side_effect=execute),
        test_bar=bar,
    )

    try:
        await voice.handle(event_for_tools(
            NS(id='prepare', name='prepare_target', args={}),
            NS(id='stale-apply', name='apply_target', args={'target': 'original'}),
        ), session)
    finally:
        if input_worker:
            input_worker.cancel()
            await asyncio.gather(input_worker, return_exceptions=True)

    assert calls == [('prepare_target', {})]
    assert session.send_tool_response.await_args.kwargs['function_responses'][1].response['status'] == 'not_run'
    assert voice._user_text == 'Correction: apply the revised target'

    voice._reply_authorized = True
    await voice.handle(event_for_tools(
        NS(id='corrected-apply', name='apply_target', args={'target': 'revised'}),
    ), session)
    assert calls[-1] == ('apply_target', {'target': 'revised'})
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_queued_correction_fences_actions_before_input_forwarding():
    calls = []
    voice = LiveVoice(Playback('test'))
    voice._reply_authorized = True

    async def execute(name, arguments):
        calls.append(name)
        voice.send_text('Use the revised target instead')
        return accepted_result()

    voice.skills = NS(declarations=[{'name': 'prepare'}, {'name': 'apply'}], execute=execute)
    session = NS(send_tool_response=AsyncMock())
    await voice.handle(event_for_tools(
        NS(id='prepare-queued', name='prepare', args={}),
        NS(id='stale-queued', name='apply', args={'target': 'original'}),
    ), session)
    assert calls == ['prepare']
    assert session.send_tool_response.await_args.kwargs['function_responses'][1].response['status'] == 'not_run'
    assert not voice._reply_authorized


@pytest.mark.asyncio
async def test_queued_inputs_have_distinct_fences_during_tool_execution():
    voice = LiveVoice(Playback('test'))
    voice.send_text('Apply the original target')
    voice.send_text('Correction: apply the revised target')
    started, corrected = asyncio.Event(), asyncio.Event()
    calls = []

    async def execute(name, arguments):
        calls.append(name)
        started.set()
        await corrected.wait()
        return accepted_result()

    voice.skills = NS(declarations=[{'name': 'prepare'}, {'name': 'apply'}], execute=execute)
    tool_worker = None

    async def send(**kwargs):
        nonlocal tool_worker
        text = kwargs['turns'][0].parts[0].text
        if text == 'Apply the original target':
            tool_worker = asyncio.create_task(voice.handle(event_for_tools(
                NS(id='first-prepare', name='prepare', args={}),
                NS(id='first-stale', name='apply', args={'target': 'original'}),
            ), session))
            await started.wait()
        else:
            corrected.set()

    session = NS(send_client_content=send, send_tool_response=AsyncMock())
    input_worker = asyncio.create_task(voice.send_inputs(session))
    try:
        await asyncio.wait_for(corrected.wait(), 1)
        await asyncio.wait_for(tool_worker, 1)
    finally:
        corrected.set()
        input_worker.cancel()
        await asyncio.gather(input_worker, return_exceptions=True)
        if tool_worker and not tool_worker.done():
            tool_worker.cancel()
            await asyncio.gather(tool_worker, return_exceptions=True)
    assert calls == ['prepare']
    assert session.send_tool_response.await_args.kwargs['function_responses'][1].response['status'] == 'not_run'


@pytest.mark.asyncio
async def test_replayed_provider_tool_event_has_one_effect(monkeypatch):
    monkeypatch.setattr('control.nlu.NLUEngine.validate_tool_intent', lambda *args, **kwargs: (True, ''))
    execute = AsyncMock(return_value=accepted_result())
    voice = LiveVoice(Playback('test'), skills=NS(
        declarations=[{'name': 'test_action'}], execute=execute,
    ))
    voice._reply_authorized = True
    session = NS(send_tool_response=AsyncMock())
    event = event_for_tools(NS(id='one-event', name='test_action', args={}))

    await voice.handle(event, session)
    await voice.handle(event, session)

    execute.assert_awaited_once_with('test_action', {})
    assert session.send_tool_response.await_count == 2
    repeated = session.send_tool_response.await_args.kwargs['function_responses'][0].response
    assert repeated['cached'] is True


@pytest.mark.asyncio
async def test_lost_tool_acknowledgement_is_retried_without_repeating_effect(monkeypatch):
    monkeypatch.setattr('control.nlu.NLUEngine.validate_tool_intent', lambda *args, **kwargs: (True, ''))
    execute = AsyncMock(return_value=accepted_result())
    voice = LiveVoice(Playback('test'), skills=NS(
        declarations=[{'name': 'test_action'}], execute=execute,
    ))
    voice._reply_authorized = True
    session = NS(send_tool_response=AsyncMock(side_effect=[ConnectionError('lost acknowledgement'), None]))
    event = event_for_tools(NS(id='lost-ack', name='test_action', args={}))

    with pytest.raises(ConnectionError, match='lost acknowledgement'):
        await voice.handle(event, session)
    await voice.handle(event, session)

    execute.assert_awaited_once_with('test_action', {})
    assert session.send_tool_response.await_count == 2
    repeated = session.send_tool_response.await_args.kwargs['function_responses'][0].response
    assert repeated['cached'] is True
    assert repeated['ok'] is True


@pytest.mark.asyncio
async def test_similar_wording_in_distinct_turns_is_not_suppressed(monkeypatch):
    monkeypatch.setattr('control.nlu.NLUEngine.validate_tool_intent', lambda *args, **kwargs: (True, ''))
    calls = []

    async def execute(name, arguments):
        calls.append(dict(arguments))
        return accepted_result()

    voice = LiveVoice(Playback('test'), skills=NS(
        declarations=[{'name': 'move_target'}], execute=execute,
    ))
    session = NS(send_tool_response=AsyncMock())
    for turn, target, text in (
        (1, 'North folder', 'Move the report to the North folder'),
        (2, 'Northeast folder', 'Move the report to the Northeast folder'),
    ):
        voice.gate.accepted_turns = turn
        voice.player.generation = turn
        voice._user_text = text
        voice._reply_authorized = True
        await voice.handle(event_for_tools(NS(
            id=f'turn-{turn}', name='move_target', args={'target': target},
        )), session)

    assert calls == [{'target': 'North folder'}, {'target': 'Northeast folder'}]
    assert session.send_tool_response.await_count == 2


@pytest.mark.asyncio
async def test_replayed_question_event_after_turn_completion_is_silent():
    voice = LiveVoice(Playback('test'))
    voice._reply_authorized = True
    enqueued = []
    voice.player.enqueue_response = enqueued.append
    event = NS(
        session_resumption_update=None,
        tool_call=None,
        server_content=NS(
            output_transcription=NS(text='Which folder should I use?'),
            model_turn=NS(parts=[NS(inline_data=NS(data=b'\x01\x00'))]),
            turn_complete=True,
        ),
    )

    await voice.handle(event)
    assert not voice._reply_authorized
    await voice.handle(event)

    assert enqueued == [b'\x01\x00']
    assert not voice._reply_authorized
