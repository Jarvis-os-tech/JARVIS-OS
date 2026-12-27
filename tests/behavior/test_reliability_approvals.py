"""Detached approval presentation uses the original receipt, never global rebinding."""
import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from control.config import Config
from control.skills import ControlSkills, UnifiedSkills
from control.tools import Result
from kernel.background_tasks import BackgroundTaskManager
from skills.skills import DesktopSkills
from voice.daemon import LiveVoice
from voice.playback import Playback


@pytest.mark.asyncio
@pytest.mark.parametrize('domain_routed', [False, True])
async def test_explicit_task_inspection_presents_detached_approval_without_execution(monkeypatch, domain_routed):
    control = ControlSkills(Config())
    actuator = Mock(return_value=Result(True, 'Confirmed fixture action'))
    control.executor._tool_omarchy_cli = actuator
    manager = BackgroundTaskManager()

    async def held_action():
        result, receipt = await control.execute_with_approval('omarchy_cli', {'command': 'reboot'})
        return {'status': 'needs_confirmation', 'result': result, 'approval_id': receipt}

    worker = asyncio.create_task(held_action())
    background = manager.register_in_flight('omarchy_cli', {'command': 'reboot'}, worker)
    desktop = DesktopSkills()
    monkeypatch.setattr('kernel.background_tasks.get_background_task_manager', lambda: manager)
    skills = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    voice = LiveVoice(Playback('test'), skills=skills)
    voice.background_manager = manager
    voice._confirmation_approval_id = 'newer-unrelated-context'
    session = NS(send_tool_response=AsyncMock())

    async def call(identity, name, args):
        await voice.handle_tools(NS(function_calls=[NS(id=identity, name=name, args=args)]), session)
        return session.send_tool_response.await_args.kwargs['function_responses'][0].response

    try:
        await asyncio.wait_for(worker, 1)
        await asyncio.sleep(0)
        receipt = background.result['approval_id']
        assert background.status == 'needs_confirmation'
        assert voice._confirmation_approval_id == 'newer-unrelated-context'
        actuator.assert_not_called()

        voice._reply_authorized = True
        voice._user_text = 'Show the pending task'
        if domain_routed:
            assert 'task_status' not in {tool['name'] for tool in skills.live_declarations}
            inspected = await call('inspect', 'execute_domain_tool', {
                'domain': 'core', 'tool_name': 'task_status',
                'arguments_json': json.dumps({'task_id': background.id}),
            })
        else:
            inspected = await call('inspect', 'task_status', {'task_id': background.id})
        assert inspected['status'] == 'needs_confirmation'
        assert voice._confirmation_approval_id == receipt
        actuator.assert_not_called()

        voice.gate.accepted_turns += 1
        voice._user_text = ''
        await voice.handle(NS(server_content=NS(input_transcription=NS(text='yes', finished=True))), session)
        confirmed = await call('confirm-inspected', 'confirm_last', {'heard_phrase': 'yes'})
        assert confirmed['ok']
        actuator.assert_called_once_with(command='reboot')
        assert 'no longer pending' in await skills.confirm_approval('yes', receipt)
    finally:
        await skills.close_agent_jobs()
