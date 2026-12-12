"""Shared release handoff, interruption, and approval acceptance without live effects."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import pytest

from control.config import Config
from control.skills import ControlSkills, UnifiedSkills
from control.tools import Result
from kernel.proactive.followups import Followups
from voice.daemon import LiveVoice
from voice.playback import Playback


async def until(predicate):
    async with asyncio.timeout(1):
        while not predicate():
            await asyncio.sleep(0)


def tool_event(name, args=None, *, identity='release-call', transcript=None):
    content = None if transcript is None else NS(input_transcription=NS(text=transcript))
    return NS(tool_call=NS(function_calls=[NS(name=name, id=identity, args=args or {})]),
              server_content=content)


@pytest.mark.asyncio
async def test_persisted_handoff_interrupt_fence_and_receipt_bound_approval(tmp_path):
    due = datetime.now(UTC) + timedelta(minutes=1)
    store = Followups(tmp_path / 'followups')
    followup = store.add('Study terminal commands', due, checkpoint='pwd')
    store.update(followup.id, checkpoint='practice chmod')

    # A fresh store is the process-restart boundary; only its current checkpoint is published.
    restarted = Followups(store.root)
    assert restarted.tick(due - timedelta(seconds=1)) == []
    assert restarted.tick(due) == [followup.id]
    assert Followups(store.root).tick(due) == []
    notice, = restarted.inbox()
    assert 'practice chmod' in notice.message
    assert 'pwd' not in notice.message

    correction_due = due + timedelta(minutes=5)
    restarted.update(followup.id, checkpoint='review shell pipelines', due=correction_due)
    assert restarted.inbox() == []
    restarted.close(followup.id, 'completed')
    assert restarted.tick(correction_due) == []
    assert restarted.inbox() == []

    # Both playback and the unrelated job are local doubles; no audio sink is opened.
    drain, slow_started, release_job = asyncio.Event(), asyncio.Event(), asyncio.Event()
    process = NS(returncode=None,
                 stdin=NS(write=Mock(), drain=AsyncMock(side_effect=drain.wait), close=Mock()),
                 wait=AsyncMock(return_value=0), terminate=Mock(), kill=Mock())

    async def slow_job():
        slow_started.set()
        await release_job.wait()

    player = Playback('test')
    voice = LiveVoice(player, skills=NS(declarations=[], execute=AsyncMock()))
    playback_task = job_task = None
    try:
        with patch('voice.playback.asyncio.create_subprocess_exec', AsyncMock(return_value=process)):
            playback_task = asyncio.create_task(player.run())
            player.enqueue(b'\x01\x00' * 480)
            player.enqueue(b'\x02\x00' * 480)
            await until(lambda: process.stdin.write.called)
            job_task = asyncio.create_task(slow_job())
            await asyncio.wait_for(slow_started.wait(), 1)

            await voice.handle(NS(server_content=NS(interrupted=True)))
            assert not player.busy
            assert not job_task.done()
            drain.set()
            await until(lambda: not player._writing)
            assert process.stdin.write.call_args_list == [((b'\x01\x00' * 480,),)]
            assert player.playback_until == 0
            assert not job_task.done()
    finally:
        release_job.set()
        drain.set()
        if job_task is not None:
            await asyncio.gather(job_task, return_exceptions=True)
        if playback_task is not None:
            playback_task.cancel()
            await asyncio.gather(playback_task, return_exceptions=True)

    # A held external action uses a mock actuator; missing/stale receipts cannot invoke it.
    control = ControlSkills(Config())
    actuator = Mock(return_value=Result(True, 'Confirmed fixture action'))
    control.executor._tool_omarchy_cli = actuator
    approval_voice = LiveVoice(Playback('test'), skills=UnifiedSkills(control_skills=control))
    approval_voice._reply_authorized = True
    approval_voice.gate.accepted_turns = 1
    approval_voice._decision_confirmation_turn = 1
    session = NS(send_tool_response=AsyncMock())
    try:
        await approval_voice.handle(tool_event('omarchy_cli', {'command': 'reboot'}, identity='hold'), session)
        held = session.send_tool_response.await_args.kwargs['function_responses'][0].response
        assert held['status'] == 'needs_confirmation'
        receipt = approval_voice._confirmation_approval_id
        assert receipt
        actuator.assert_not_called()

        approval_voice.gate.accepted_turns = 2
        approval_voice._user_text = ''
        approval_voice._confirmation_approval_id = None
        await approval_voice.handle(tool_event('confirm_last', {'heard_phrase': 'confirm'},
                                               identity='missing-receipt', transcript='Confirm.'), session)
        denied = session.send_tool_response.await_args.kwargs['function_responses'][0].response
        assert not denied['ok']
        actuator.assert_not_called()

        approval_voice._user_text = ''
        approval_voice._confirmation_approval_id = receipt
        await approval_voice.handle(tool_event('confirm_last', {'heard_phrase': 'confirm'},
                                               identity='approve', transcript='Confirm.'), session)
        approved = session.send_tool_response.await_args.kwargs['function_responses'][0].response
        assert approved['ok']
        actuator.assert_called_once_with(command='reboot')

        approval_voice.gate.accepted_turns = 3
        approval_voice._user_text = ''
        await approval_voice.handle(tool_event('confirm_last', {'heard_phrase': 'confirm'},
                                               identity='replay', transcript='Confirm.'), session)
        replay = session.send_tool_response.await_args.kwargs['function_responses'][0].response
        assert not replay['ok']
        actuator.assert_called_once_with(command='reboot')
    finally:
        await control.close()
