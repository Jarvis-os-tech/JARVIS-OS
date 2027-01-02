"""Provider-event control boundaries, without desktop or cloud operations."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from voice.daemon import LiveVoice
from voice.playback import Playback


def control_fixture(name='system_query', result='Current time retrieved'):
    skills = SimpleNamespace(
        declarations=[{'name': name}],
        execute=AsyncMock(return_value=result),
    )
    voice = LiveVoice(Playback('default'), skills=skills)
    voice._reply_authorized = True
    session = SimpleNamespace(send_tool_response=AsyncMock())
    return voice, skills, session


def tool_event(name='system_query', args=None, *, transcript=None):
    content = None if transcript is None else SimpleNamespace(
        input_transcription=SimpleNamespace(text=transcript))
    return SimpleNamespace(
        tool_call=SimpleNamespace(function_calls=[SimpleNamespace(
            name=name, id='boundary-call', args=args or {})]),
        server_content=content,
    )


def provider_result(session):
    responses = session.send_tool_response.call_args.kwargs['function_responses']
    assert len(responses) == 1
    assert responses[0].id == 'boundary-call'
    return responses[0].response


@pytest.mark.asyncio
@pytest.mark.parametrize('blocked_state', ['muted', 'dropped_response', 'unauthorized'])
async def test_control_never_executes_outside_an_authorized_voice_turn(blocked_state):
    voice, skills, session = control_fixture()
    if blocked_state == 'muted':
        voice.muted = True
    elif blocked_state == 'dropped_response':
        voice._drop_response = True
    else:
        voice._reply_authorized = False

    await voice.handle(tool_event(args={'topic': 'time'}), session)

    skills.execute.assert_not_awaited()
    response = provider_result(session)
    assert response['ok'] is False
    assert response['status'] == 'rejected'
    assert response['error']


@pytest.mark.asyncio
@pytest.mark.parametrize('transcript', [None, 'Show my selection.', 'Do not read my terminal output.'])
async def test_standalone_terminal_read_needs_current_matching_speech(transcript):
    voice, skills, session = control_fixture('read_terminal', result='private output')
    await voice.handle(tool_event('read_terminal', transcript=transcript), session)
    skills.execute.assert_not_awaited()
    response = provider_result(session)
    assert response['status'] == 'conversational_intent_required'
    assert 'private output' not in str(response)


@pytest.mark.asyncio
async def test_control_failure_is_sent_to_provider_as_failure():
    voice, skills, session = control_fixture(result='ERROR: no matching window')

    await voice.handle(tool_event(args={'topic': 'time'}), session)

    skills.execute.assert_awaited_once_with('system_query', {'topic': 'time'})
    response = provider_result(session)
    assert response['ok'] is False
    assert response['status'] == 'failed'
    assert response['error'] == 'no matching window'


@pytest.mark.asyncio
async def test_held_control_action_is_distinct_from_success_or_failure():
    held = 'ERROR: This action needs spoken confirmation. Stop here and ask the user to confirm out loud.'
    voice, _skills, session = control_fixture(name='omarchy_cli', result=held)

    await voice.handle(tool_event('omarchy_cli', {'command': 'held-fixture-action'}), session)

    response = provider_result(session)
    assert response['ok'] is False
    assert response['status'] == 'needs_confirmation'
    assert 'needs spoken confirmation' in response['error']
    assert voice._confirmation_gate_turn == voice.gate.accepted_turns


@pytest.mark.asyncio
@pytest.mark.parametrize("captured", [False, True])
async def test_confirmation_uses_transcript_and_original_receipt(captured):
    from control.config import Config
    from control.skills import ControlSkills, UnifiedSkills
    from control.tools import Result

    control = ControlSkills(Config())
    actuator = Mock(return_value=Result(True, "Confirmed fixture action"))
    control.executor._tool_omarchy_cli = actuator
    _, approval_id = await control.execute_with_approval("omarchy_cli", {"command": "reboot"})
    voice, _, session = control_fixture()
    voice.skills = UnifiedSkills(control_skills=control)
    voice.gate.accepted_turns = 2
    voice._confirmation_gate_turn = 1
    voice._confirmation_approval_id = approval_id if captured else None
    voice._user_text = ''
    try:
        await voice.handle(tool_event('confirm_last', {'heard_phrase': 'confirm'}, transcript='Confirm.'), session)
        response = provider_result(session)
        assert response['ok'] is captured
        assert voice._user_text == 'Confirm.'
        if captured:
            actuator.assert_called_once_with(command='reboot')
        else:
            assert "original approval receipt" in response['error']
            actuator.assert_not_called()
            assert control.executor.pending_approval()["id"] == approval_id
    finally:
        await control.close()


@pytest.mark.asyncio
async def test_audio_only_decision_uses_bound_control_confirmation():
    from control.config import Config
    from control.skills import ControlSkills, UnifiedSkills
    from control.tools import Result

    control = ControlSkills(Config(dry_run=False))
    actuator = Mock(return_value=Result(True, "Fixture action completed"))
    control.executor._tool_omarchy_cli = actuator
    voice, _, session = control_fixture()
    voice.skills = UnifiedSkills(control_skills=control)
    voice.gate.accepted_turns = 1
    voice._decision_confirmation_turn = 1
    try:
        await voice.handle(tool_event('omarchy_cli', {'command': 'reboot'}), session)
        assert provider_result(session)['status'] == 'needs_confirmation'
        assert control.executor.pending == ('omarchy_cli', {'command': 'reboot'})
        actuator.assert_not_called()
        voice.gate.accepted_turns = 2
        voice.decision_router.evaluate = AsyncMock()
        token = (voice.gate.accepted_turns, voice.player.generation)
        assert not await voice._handle_decision_gate(b'yes', token, [], asyncio.Queue(), session)
        voice.decision_router.evaluate.assert_not_awaited()
        confirmation = tool_event('confirm_last', {'heard_phrase': 'yes'}, transcript='Yes.')
        confirmation.tool_call.function_calls[0].id = 'boundary-confirm'
        await voice.handle(confirmation, session)
        actuator.assert_called_once_with(command='reboot')
    finally:
        await control.close()


@pytest.mark.asyncio
async def test_authorized_control_success_preserves_verified_result():
    result = 'workspace 2 is active; verified'
    voice, skills, session = control_fixture(name='hypr_dispatch', result=result)
    arguments = {'lua': 'synthetic-fixture-call'}

    await voice.handle(tool_event('hypr_dispatch', arguments), session)

    skills.execute.assert_awaited_once_with('hypr_dispatch', arguments)
    response = provider_result(session)
    assert response['ok'] is True
    assert response['result'] == result


@pytest.mark.asyncio
@pytest.mark.parametrize('first_result', [
    'ERROR: no matching fixture window',
    'ERROR: This action needs spoken confirmation. Stop here and ask the user to confirm out loud.',
])
async def test_failed_or_held_action_stops_remaining_batch(first_result):
    voice, skills, session = control_fixture(name='first_action', result=first_result)
    skills.declarations.append({'name': 'dependent_action'})
    batch = SimpleNamespace(function_calls=[
        SimpleNamespace(name='first_action', id='first', args={}),
        SimpleNamespace(name='dependent_action', id='dependent', args={}),
    ])

    await voice.handle_tools(batch, session)

    skills.execute.assert_awaited_once_with('first_action', {})
    responses = session.send_tool_response.call_args.kwargs['function_responses']
    assert len(responses) == 2
    assert responses[1].response['ok'] is False
    assert responses[1].response['status'] == 'not_run'


@pytest.mark.asyncio
@pytest.mark.parametrize('changed_token', ['speech_turn', 'playback_generation'])
async def test_stale_batch_cannot_continue_under_a_new_authorized_turn(changed_token):
    voice, skills, session = control_fixture(name='first_action')
    skills.declarations.append({'name': 'dependent_action'})

    async def change_turn_during_execution(name, arguments):
        if changed_token == 'speech_turn':
            voice.gate.accepted_turns += 1
        else:
            voice.player.generation += 1
        # A new user turn may already have authorization; a boolean alone is insufficient.
        voice._reply_authorized = True
        return 'First fixture action completed'

    skills.execute.side_effect = change_turn_during_execution
    batch = SimpleNamespace(function_calls=[
        SimpleNamespace(name='first_action', id='first', args={}),
        SimpleNamespace(name='dependent_action', id='dependent', args={}),
    ])

    await voice.handle_tools(batch, session)

    skills.execute.assert_awaited_once_with('first_action', {})
    responses = session.send_tool_response.call_args.kwargs['function_responses']
    assert responses[0].response['ok'] is True
    assert responses[1].response['ok'] is False
    assert responses[1].response['status'] in ('rejected', 'not_run')


@pytest.mark.asyncio
async def test_old_tool_event_cannot_complete_new_user_turn():
    voice, skills, session = control_fixture()
    async def new_turn(name, args):
        voice.gate.accepted_turns += 1
        voice._reply_authorized = True
        return 'Old action completed'
    skills.execute.side_effect = new_turn
    event = tool_event()
    event.server_content = SimpleNamespace(turn_complete=True)
    await voice.handle(event, session)
    assert voice._reply_authorized


@pytest.mark.asyncio
async def test_startup_greeting_cannot_initiate_desktop_actions():
    voice, skills, session = control_fixture()
    voice._greeting_active = True
    await voice.handle(tool_event(), session)
    skills.execute.assert_not_awaited()
    assert provider_result(session)['status'] == 'rejected'


@pytest.mark.asyncio
async def test_unacknowledged_interruption_rejects_old_tool_only_event():
    voice, skills, session = control_fixture()
    voice._barge_pending = True
    await voice.handle(tool_event(), session)
    skills.execute.assert_not_awaited()
    assert provider_result(session)['status'] == 'rejected'


@pytest.mark.asyncio
async def test_phone_cannot_execute_for_an_unqualified_pc_command():
    voice, skills, session = control_fixture(name='phone_control')
    await voice.handle(tool_event('phone_control', {'action': 'open_app', 'package_name': 'com.whatsapp'},
                                  transcript='Open WhatsApp'), session)
    skills.execute.assert_not_awaited()
    assert not provider_result(session)['ok']


@pytest.mark.asyncio
async def test_polite_desktop_action_executes_automatically():
    voice, skills, session = control_fixture(name='system_control_extension', result='Volume changed; verified')
    args = {'category': 'audio', 'action': 'volume_up'}
    await voice.handle(tool_event('system_control_extension', args,
                                  transcript='Could you increase the volume?'), session)
    skills.execute.assert_awaited_once_with('system_control_extension', args)
    assert provider_result(session)['ok']


@pytest.mark.asyncio
@pytest.mark.parametrize('result', [
    '{"status":"error","error":"Desktop unavailable"}',
    '{"success":false,"error":"Action failed"}',
    '{"ok":false,"error":"Target missing"}',
    '{"status":"unverified","message":"No matching window appeared"}',
])
async def test_structured_adapter_failure_is_not_reported_as_completed(result):
    voice, _skills, session = control_fixture(name='launch_app', result=result)
    await voice.handle(tool_event('launch_app', {'app': 'fixture'}, transcript='Open fixture'), session)
    response = provider_result(session)
    assert not response['ok']
    assert response['status'] != 'completed'


@pytest.mark.asyncio
async def test_uncertain_adapter_result_preserves_unknown_status():
    voice, _skills, session = control_fixture(result='{"status":"unknown","error":"Connection lost after dispatch"}')
    await voice.handle(tool_event(transcript='Check the time'), session)
    assert provider_result(session)['status'] == 'unknown'


@pytest.mark.asyncio
async def test_completed_phone_turn_does_not_select_phone_for_next_command():
    voice, skills, session = control_fixture(name='phone_control', result='Phone inspected')
    await voice.handle(tool_event('phone_control', {'action': 'status'},
                                  transcript='Check my phone'), session)
    assert provider_result(session)['ok']
    voice._reply_started = True
    await voice.handle(SimpleNamespace(server_content=SimpleNamespace(turn_complete=True)), session)
    voice._reply_authorized = True
    voice.gate.accepted_turns += 1
    await voice.handle(tool_event('phone_control', {'action': 'status'},
                                  transcript='Open the browser'), session)
    assert skills.execute.await_count == 1
    assert not provider_result(session)['ok']


@pytest.mark.asyncio
async def test_spoken_acknowledgement_cannot_end_an_in_flight_action_batch():
    import asyncio

    voice, skills, session = control_fixture(name='first_action')
    skills.declarations.append({'name': 'second_action'})
    started, release = asyncio.Event(), asyncio.Event()

    async def execute(name, args):
        if name == 'first_action':
            started.set()
            await release.wait()
        return 'Verified fixture result'

    skills.execute.side_effect = execute
    batch = SimpleNamespace(function_calls=[
        SimpleNamespace(name='first_action', id='first', args={}),
        SimpleNamespace(name='second_action', id='second', args={}),
    ])
    running = asyncio.create_task(voice.handle_tools(batch, session))
    try:
        await asyncio.wait_for(started.wait(), 1)
        # A spoken preamble is not the completion of the requested actions.
        await voice.handle(SimpleNamespace(server_content=SimpleNamespace(model_turn=SimpleNamespace(parts=[
            SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 480))]))), session)
        await voice.handle(SimpleNamespace(server_content=SimpleNamespace(turn_complete=True)), session)
        assert voice._reply_authorized
    finally:
        release.set()
        await running
    assert [call.args[0] for call in skills.execute.await_args_list] == ['first_action', 'second_action']


@pytest.mark.asyncio
@pytest.mark.parametrize('result', [
    '{"status":"blocked","reason":"Wrong window"}',
    '{"status":"unverified_effect","verified":false}',
    '{"status":"success","verified":false}',
    '{"status":"dispatched","reobserve_required":true}',
])
async def test_unverified_input_is_never_complete(result):
    voice, _skills, session = control_fixture(result=result)
    await voice.handle(tool_event(transcript='Check the current state'), session)
    assert not provider_result(session)['ok']
    assert provider_result(session)['status'] != 'completed'


@pytest.mark.asyncio
@pytest.mark.parametrize('words, expected, field', [
    ('Add the prompt to build a multi-step task.', 'build a multi-step task', None),
    ('Type building a website with a search bar', 'building a website with a search bar', None),
    ('Type Hyprland here.', 'Hyprland', None),
    ('Type exactly: I am here.', 'I am here.', None),
    ('Jarvis, please type “hello, world!” into the search box.', 'hello, world!', 'search box'),
    ('Type in the Subject field: Hello team', 'Hello team', 'Subject field'),
    ('Type "just me now, press Enter"', 'just me now, press Enter', None),
])
async def test_live_dictation_uses_transcript_once_without_speaking(monkeypatch, words, expected, field):
    import json

    from control import cap_access
    from control.skills import UnifiedSkills
    from control.tools import Result
    from skills import DesktopSkills, system_control

    window = {'class': 'editor', 'address': '0xabc', 'pid': 123}
    monkeypatch.setattr(system_control, '_query_active_window', AsyncMock(return_value=window))
    send = AsyncMock(return_value=(0, b'', b''))
    monkeypatch.setattr(system_control, '_subprocess_exec_bytes', send)
    focus = Mock(return_value=Result(True, json.dumps({'verified': True, 'control': '0.1:0123456789abcdef'})))
    monkeypatch.setattr(cap_access, 'execute', focus)
    skills = UnifiedSkills(desktop_skills=DesktopSkills())
    voice = LiveVoice(Playback('test'), skills=skills)
    voice._reply_authorized = voice.connected = True
    session = SimpleNamespace(send_tool_response=AsyncMock(), send_client_content=AsyncMock())
    try:
        event = tool_event('type_text', {'text': 'model rewrite', 'press_enter': True}, transcript=words)
        event.server_content.input_transcription.finished = True
        await voice.handle(event, session)
        assert provider_result(session)['status'] == 'unverified'
        await voice.handle(tool_event('type_text', {'text': expected}), session)
        await voice.handle(SimpleNamespace(server_content=SimpleNamespace(
            model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 480))]),
            turn_complete=True)), session)
        send.assert_awaited_once()
        assert send.await_args.kwargs['input_bytes'] == expected.encode()
        if field:
            assert focus.call_args_list[0].args[-1] == {'label': field}
            assert focus.call_args_list[-1].args[1] == 'window.verify_editable'
        else:
            focus.assert_not_called()
        assert not voice.player.queued_bytes and not voice._reply_authorized
        session.send_client_content.assert_not_awaited()
    finally:
        await skills.close_agent_jobs()


@pytest.mark.asyncio
@pytest.mark.parametrize('words, finished, expected', [
    ('Type "नमस्ते\nΩ /tmp/a.py"', True, 'नमस्ते\nΩ /tmp/a.py'),
    ('Type Halloween.', True, 'Halloween'),
    ('Type hello, but I changed my mind.', True, None),
    ('Type Halloween', False, None),
    ('building a website with a search bar', True, None),
    ('Hyprland here.', True, None),
    ('Type "yes", but do not type "no"', True, '"yes", but do not type "no"'),
    ('Add the prompt to build a multi-step task.', True, 'build a multi-step task'),
    ('Click that. You just type start typing.', True, 'start typing'),
    ('Do not type hello', True, None),
    ('How do I type hello?', True, None),
])
async def test_speech_only_response_cannot_replace_explicit_dictation(words, finished, expected):
    voice, skills, session = control_fixture('type_text', '{"status":"unverified_effect","dispatched":true}')
    voice._speech_closed_at = 1.0
    await voice.handle(SimpleNamespace(server_content=SimpleNamespace(
        input_transcription=SimpleNamespace(text=words, finished=finished),
        model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b'\x01\x00' * 480))]),
        turn_complete=True)), session)
    if expected is not None:
        skills.execute.assert_awaited_once_with('type_text', {'text': expected})
        assert not voice.player.queued_bytes
    else:
        skills.execute.assert_not_awaited()
    session.send_tool_response.assert_not_awaited()
