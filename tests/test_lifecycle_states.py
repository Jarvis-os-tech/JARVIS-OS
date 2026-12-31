"""Action receipts survive restarts; a stop revokes authority, not history."""
import asyncio
import json
import subprocess
import sys
from unittest.mock import Mock

import pytest

from control import guardian, lifecycle, security
from control.config import Config
from control.dag_workflows import DAGEngine, WorkflowStore, create_plan
from control.outcomes import classify_result
from control.tools import Executor, Result
from kernel.background_tasks import BackgroundTaskManager


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path))
    monkeypatch.setenv('AUTONOMY_MODE', 'Balanced')


def test_journal_correlates_threads_and_survives_restart():
    store = WorkflowStore()
    executor = Executor(Config())
    executor._tool_system_query = Mock(return_value=Result(True, 'confidential response'))
    plan = create_plan([{'tool': 'system_query', 'args': {'topic': 'battery'}}])
    result = DAGEngine(store).execute_plan(plan, executor, approval_digest=store.digest(plan))
    assert result['ok']
    text = subprocess.check_output([sys.executable, '-m', 'control', 'history', '--correlation-id',
                                    result['correlation_id']], text=True)
    assert 'confidential' not in text and 'battery' not in text
    events = json.loads(text)
    for source in ('workflow', 'workflow_step'):
        assert [row['state'] for row in events if row['source'] == source] == [
            'queued', 'planned', 'running', 'verifying', 'succeeded']
    assert {row['correlation_id'] for row in events} == {result['correlation_id']}


def test_no_success_on_pending_or_unverified_result():
    for status in ('planned', 'verifying', 'executing', 'waiting_for_approval', 'waiting_confirmation'):
        assert not classify_result({'status': status}).completed
    task = lifecycle.TaskEnvelope('control', 'test')
    task.record(lifecycle.State.RUNNING)
    with pytest.raises(ValueError):
        task.record(lifecycle.State.SUCCEEDED)
    task.finish({'status': 'completed', 'verified': False})
    assert lifecycle.history()[-1]['state'] == 'blocked'
    with pytest.raises(ValueError):
        task.record(lifecycle.State.RUNNING)


def test_memory_consent_waits_in_action_history():
    task = lifecycle.TaskEnvelope('skill', 'remember_memory')
    task.record(lifecycle.State.RUNNING)
    task.finish({'status': 'confirmation_required', 'recallable': False})
    assert lifecycle.history()[-1]['state'] == 'waiting_for_approval'


def test_stop_resume_fences_held_approval_and_new_work():
    executor = Executor(Config())
    executor._tool_gmail_send_draft = Mock(return_value=Result(True, 'sent'))
    args = {'draft_id': 'private-id'}
    _, receipt = executor.call_with_approval('gmail_send_draft', args)
    assert receipt and lifecycle.history()[-1]['state'] == 'waiting_for_approval'
    store = WorkflowStore()
    store.emergency_stop()
    assert not executor.call('system_query', {'topic': 'battery'}).ok
    store.emergency_stop(False)
    assert not executor.resolve_approval(receipt, True).ok
    executor._tool_gmail_send_draft.assert_not_called()
    _, fresh = executor.call_with_approval('gmail_send_draft', args)
    assert fresh and fresh != receipt and executor.resolve_approval(fresh, True).ok
    executor._tool_gmail_send_draft.assert_called_once_with(**args)
    assert 'private-id' not in json.dumps(lifecycle.history())


@pytest.mark.parametrize('mode', ['Observer', 'invalid'])
def test_observer_limits_dispatch(monkeypatch, mode):
    monkeypatch.setenv('AUTONOMY_MODE', mode)
    executor = Executor(Config())
    executor._tool_system_control = Mock(return_value=Result(True, '42'))
    assert executor.call('system_control', {'action': 'volume_get'}).ok
    for name in ('volume_set', 'unregistered_get'):
        assert not executor.call('system_control', {'action': name}).ok
    executor._tool_system_control.assert_called_once_with(action='volume_get')
    guardian.check_action('cancel_last', {})


def test_nested_or_ambiguous_admin_arguments_fail_closed():
    args = {'tool_name': 'execute_system_command', 'arguments_json': '{"requires_sudo":true}'}
    for case in (args, {**args, 'args': {}}, {'tool_name': 'execute_domain_tool'},
                 {'tool_name': 'manage_system_service', 'arguments_json': '[]'}):
        assert security.get_admin_tier('execute_domain_tool', case) == security.TIER_FORBIDDEN
    assert security.get_admin_tier('admin.unknown') == security.TIER_FORBIDDEN


@pytest.mark.asyncio
async def test_stop_resume_cancels_running_background_work():
    entered = asyncio.Event()
    effects = []

    async def work():
        entered.set()
        await asyncio.sleep(10)
        effects.append('late')

    manager = BackgroundTaskManager()
    task = manager.submit('bounded', 'wait', work)
    await asyncio.wait_for(entered.wait(), 2)
    store = WorkflowStore()
    store.emergency_stop()
    store.emergency_stop(False)
    done, _ = await asyncio.wait({task._asyncio_task}, timeout=2)
    assert done and task.status == 'cancelled' and not effects
    assert lifecycle.history()[-1]['state'] == 'cancelled'
