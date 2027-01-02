from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from control.evidence import requires_action_evidence
from voice.daemon import LiveVoice
from voice.playback import Playback


def fixture(result=None):
    skills=NS(declarations=[{'name':'launch_app'},{'name':'list_capabilities'}],execute=AsyncMock(return_value=result))
    voice=LiveVoice(Playback('test'),skills=skills)
    voice._start_reply_watch()
    voice._filler_played=True  # This test isolates provider speech from local admission acknowledgements.
    voice._reply_authorized=True
    voice.connected=True
    voice._user_text='Open the browser'
    voice.local_router.synthesize=AsyncMock(return_value=bytes(960))
    session=NS(send_tool_response=AsyncMock(),send_client_content=AsyncMock())
    return voice,skills,session


def audio(text='The browser is open.'):
    return NS(server_content=NS(output_transcription=NS(text=text),model_turn=NS(parts=[NS(inline_data=NS(data=b'\x01\x00' * 960))])))


def boundary():return NS(server_content=NS(turn_complete=True))


@pytest.mark.parametrize('text', ['Open the browser','Could you set brightness to 40 percent?','Send a WhatsApp message','Connect LinkedIn','Is GitHub connected?','What is the current volume?'])
def test_clear_operational_requests_require_receipts(text):
    assert requires_action_evidence(text)


@pytest.mark.parametrize('text', ['Jarvis, what is the current output volume?',
                                  'What is my battery level?', 'Check CPU usage', 'List my active workspaces',
                                  'How much free memory do I have?', 'Jarvis, is my microphone muted?'])
def test_live_questions_require_fresh_readings(text):
    assert requires_action_evidence(text)


@pytest.mark.asyncio
async def test_volume_question_requires_matching_uncached_read():
    voice, skills, session = fixture('Output volume is 35%.')
    skills.declarations = [{'name': 'system_control'}, {'name': 'system_query'}]
    voice._user_text = 'What is the current output volume?'
    await voice.handle(audio('It is 35%.'), session)
    assert voice.player.queue.empty()
    await voice.handle_tools(NS(function_calls=[NS(id='time', name='system_query', args={'topic': 'time'})]), session)
    assert voice._action_speech_blocked()
    call = NS(function_calls=[NS(id='volume', name='system_control', args={'action': 'volume_get'})])
    await voice.handle_tools(call, session)
    assert not voice._action_speech_blocked()
    voice._start_reply_watch()
    await voice.handle_tools(call, session)
    assert voice._action_speech_blocked()


@pytest.mark.parametrize('text',['Explain how browsers work','Start telling me a story','Why is volume not working?',
                                 'What is the volume of a sphere?', 'What is RAM?', 'What is the temperature in Paris?'])
def test_explanations_and_conversation_keep_normal_speech(text):
    assert not requires_action_evidence(text)


@pytest.mark.asyncio
async def test_spoken_success_without_any_tool_is_suppressed_and_not_saved_as_fact():
    voice,skills,session=fixture()
    await voice.handle(audio(),session)
    assert voice.player.queued_bytes==0 and voice._memory_assistant==''
    await voice.handle(boundary(),session)
    skills.execute.assert_not_awaited()
    session.send_client_content.assert_awaited_once()
    assert voice.player.queued_bytes==0
    await voice.handle(audio('I could not verify that action.'), session)
    assert voice.player.queued_bytes == 1920
    assert 'browser is open' not in voice._assistant_text


@pytest.mark.asyncio
@pytest.mark.parametrize('result',['ERROR: app unavailable',{'status':'queued'}, {'status':'dispatched','verified':False}])
async def test_failed_or_unverified_receipt_cannot_release_success_audio(result):
    voice,_,session=fixture(result)
    await voice.handle_tools(NS(function_calls=[NS(id='action',name='launch_app',args={'app':'browser'})]),session)
    await voice.handle(audio(),session)
    assert voice.player.queued_bytes==0
    await voice.handle(boundary(),session)
    await voice.handle(boundary(),session)
    assert voice.player.queued_bytes==0
    assert 'browser is open' not in voice._memory_assistant


@pytest.mark.asyncio
async def test_verified_result_allows_normal_model_speech_and_new_turn_resets_proof():
    voice,_,session=fixture({'status':'opened','verified':True})
    await voice.handle_tools(NS(function_calls=[NS(id='action',name='launch_app',args={'app':'browser'})]),session)
    await voice.handle(audio(),session)
    assert voice.player.queued_bytes==1920
    voice._start_reply_watch()
    assert voice._action_speech_blocked()


@pytest.mark.asyncio
async def test_capability_discovery_is_not_evidence_that_an_action_happened():
    voice,_,session=fixture({'status':'success','capabilities':[]})
    await voice.handle_tools(NS(function_calls=[NS(id='catalog',name='list_capabilities',args={})]),session)
    await voice.handle(audio(),session)
    assert voice.player.queued_bytes==0


@pytest.mark.asyncio
async def test_unverified_failure_uses_local_notice_when_provider_cannot_speak():
    voice, _, _ = fixture()
    assert await voice._finish_unverified_action()
    assert voice.player.queued_bytes == len(voice._reply_notices['reply_unavailable'])


@pytest.mark.asyncio
@pytest.mark.parametrize('status,phrase',[('needs_confirmation','Say confirm or cancel'),
                                        ('confirmation_required','waiting for your consent'),
                                        ('awaiting_authorization','not connected yet')])
async def test_grounded_feedback_preserves_required_confirmation_and_authorization(status,phrase):
    voice,_,_=fixture()
    voice._action_evidence_status=status
    assert await voice._finish_unverified_action()
    assert phrase in voice._memory_assistant


@pytest.mark.asyncio
async def test_clock_answer_without_tool_uses_fresh_reading_not_model_guess():
    voice, skills, session = fixture('Monday 5 January 2026, 15:35 JST')
    voice._user_text = 'What time is it in Tokyo?'
    await voice.handle(audio('It is midnight.'), session)
    assert voice.player.queue.empty()
    await voice.handle(boundary(), session)
    skills.execute.assert_awaited_once_with('system_query', {'topic': 'time', 'time_zone': 'Asia/Tokyo'})
    request = session.send_client_content.await_args.kwargs['turns'][0].parts[0].text
    assert '15:35 JST' in request and 'midnight' not in request
    assert not voice._tool_turn_authorized()


@pytest.mark.asyncio
@pytest.mark.parametrize('name,error,expected', [
    ('internet_search', 'No approved zero-cost search route is available.', 'budget'),
    ('internet_search', 'The daily zero-cost search limit has been reached.', 'daily search limit'),
    ('show_openui', "widget 'openui_root' not updated: dismissed", 'reopen the card'),
])
async def test_failed_tools_use_speakable_specific_recovery_without_replay(name, error, expected):
    voice, skills, session = fixture()
    voice._user_text = 'Search the web for python.' if name == 'internet_search' else 'Show a chart.'
    skills.declarations = [{'name': name}]
    skills.execute.side_effect = ValueError(error)
    await voice.handle_tools(NS(function_calls=[NS(id='call', name=name, args={})]), session)
    await voice.handle(audio('Done.'), session)
    assert voice.player.queue.empty()
    await voice.handle(boundary(), session)
    await voice.handle(boundary(), session)
    request = session.send_client_content.await_args.kwargs['turns'][0].parts[0].text
    assert expected in request and 'Done.' not in request
    skills.execute.assert_awaited_once()
