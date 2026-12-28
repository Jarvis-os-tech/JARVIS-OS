"""Automatic, truthful OpenUI summaries for completed voice actions."""
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from voice.daemon import LiveVoice
from voice.playback import Playback


def openui_skills():
    return NS(
        declarations=[{'name': 'show_openui'}],
        execute=AsyncMock(return_value=json.dumps({
            'ok': True, 'status': 'presented', 'id': 'voice_automatic_result',
        })),
    )


@pytest.mark.asyncio
async def test_routine_action_result_stays_spoken_without_visual_request():
    skills = openui_skills()
    voice = LiveVoice(Playback('test'), skills=skills)
    voice._reply_authorized = True
    voice._user_text = 'Open the browser and search for the project status.'
    voice._assistant_text = 'Opened the results. The project status is healthy.'
    voice._action_tool_attempted = True
    voice._action_evidence_verified = True
    voice._action_evidence_status = 'completed'

    await voice.handle(NS(server_content=NS(turn_complete=True)))

    skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_explicit_visual_request_shows_card_without_openui_word():
    skills = openui_skills()
    voice = LiveVoice(Playback('test'), skills=skills)
    voice._reply_authorized = True
    voice._user_text = 'Run the status check and show me the result live.'
    voice._assistant_text = 'The project status is healthy.'
    voice._action_tool_attempted = True
    voice._action_evidence_verified = True
    voice._action_evidence_status = 'completed'

    await voice.handle(NS(server_content=NS(turn_complete=True)))

    skills.execute.assert_awaited_once()
    name, args = skills.execute.await_args.args
    assert name == 'show_openui'
    assert args['widget_id'] == 'voice_automatic_result'
    assert args['reopen'] is False and args['expires_seconds'] == 0
    assert 'Status: Completed' in args['source']
    assert 'The project status is healthy.' in args['source']


@pytest.mark.asyncio
async def test_only_an_explicit_reopen_can_restore_a_dismissed_visual():
    voice = LiveVoice(Playback('test'), skills=openui_skills())
    voice._user_text = 'Reopen the result card.'
    assert await voice._show_automatic_action_card('completed', 'Result ready.')
    assert voice.skills.execute.await_args.args[1]['reopen'] is True


@pytest.mark.asyncio
async def test_pending_or_unverified_action_card_never_claims_completion():
    voice = LiveVoice(Playback('test'), skills=openui_skills())
    voice._user_text = 'Show the pending command status on screen.'

    assert await voice._show_automatic_action_card('pending', 'A command was dispatched.')
    _, args = voice.skills.execute.await_args.args
    assert 'Status: Still running' in args['source']
    assert 'not verified' in args['source']
    assert 'Status: Completed' not in args['source']


@pytest.mark.asyncio
@pytest.mark.parametrize('status', ['completed', 'pending'])
async def test_private_reads_never_get_copied_to_automatic_card(status):
    voice = LiveVoice(Playback('test'), skills=openui_skills())
    voice._user_text = 'Show my terminal result in a widget.'
    voice._private_action_turn = True

    assert not await voice._show_automatic_action_card(status, 'Private terminal text')
    voice.skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_explicit_openui_card_prevents_automatic_duplicate():
    voice = LiveVoice(Playback('test'), skills=openui_skills())
    voice._user_text = 'Show this result on screen.'
    voice._automatic_result_card_shown = True

    assert not await voice._show_automatic_action_card('completed', 'Done.')
    voice.skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_openui_registry_does_not_fail_the_action():
    voice = LiveVoice(Playback('test'), skills=NS(execute=AsyncMock()))

    assert not await voice._show_automatic_action_card('completed', 'Done.')
    voice.skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_ordinary_voice_answer_does_not_create_a_result_card():
    skills = openui_skills()
    voice = LiveVoice(Playback('test'), skills=skills)
    voice._reply_authorized = True
    voice._assistant_text = 'The answer is forty-two.'

    await voice.handle(NS(server_content=NS(turn_complete=True)))

    skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_action_card_reports_failure_not_success():
    voice = LiveVoice(Playback('test'), skills=openui_skills())
    voice._user_text = 'Show the failed action in a card.'

    assert await voice._show_automatic_action_card('failed', '')
    _, args = voice.skills.execute.await_args.args
    assert 'Status: Failed' in args['source']
    assert 'That action failed.' in args['source']
