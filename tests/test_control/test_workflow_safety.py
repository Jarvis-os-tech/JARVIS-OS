"""The plan review is not consent. Stopped or unapproved work cannot dispatch."""
import json
from unittest.mock import Mock

import pytest

from control import dag_workflows as dag
from control.config import Config
from control.tools import Executor, Result


@pytest.fixture
def workflow(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path))
    store = dag.WorkflowStore()
    store.register_workflow('health', [{'tool': 'system_query', 'args': {'topic': 'battery'}}], {'kind': 'manual'})
    executor = Executor(Config())
    executor._tool_system_query = Mock(return_value=Result(True, 'battery read'))
    return store, executor


def test_named_workflow_requires_owner_receipt_and_cannot_replay(workflow):
    store, executor = workflow
    review = json.loads(executor.call('workflow_dag', {'action': 'review', 'name': 'health'}).output)
    request = {'action': 'run', 'name': 'health', 'plan': review['plan'], 'approval_digest': review['digest']}
    result, receipt = executor.call_with_approval('workflow_dag', request)
    assert not result.ok and receipt
    assert not executor.resolve_approval('wrong', True).ok
    executor._tool_system_query.assert_not_called()
    assert executor.resolve_approval(receipt, True).ok
    assert not executor.resolve_approval(receipt, True).ok
    assert store.history()[0]['status'] == 'succeeded'
    assert store.get_workflow('health')['last_status'] == 'succeeded'
    executor._tool_system_query.assert_called_once_with(topic='battery')


@pytest.mark.parametrize('change', ['disabled', 'modified', 'other_name', 'restart', 'stopped'])
def test_review_invalidated_before_dispatch(workflow, change):
    store, executor = workflow
    review = store.review_workflow('health')
    name = 'health'
    if change == 'disabled':
        store.unschedule_workflow(name)
    elif change == 'modified':
        store.register_workflow(name, [{'tool': 'system_query', 'args': {'topic': 'disk'}}], {'kind': 'manual'})
    elif change == 'other_name':
        name = 'other'
    else:
        store.emergency_stop()
        if change == 'restart':
            store.emergency_stop(False)
    scheduler = dag.EventScheduler(store, dag.DAGEngine(store), lambda: executor)
    with pytest.raises(dag.WorkflowError, match='approval_required|workflow_changed_or_disabled|emergency_stop'):
        scheduler.fire(name, review['digest'], plan=review['plan'])
    executor._tool_system_query.assert_not_called()
    assert not store.history()


def test_stop_resume_while_step_running_blocks_followup(workflow):
    store, executor = workflow
    other = dag.WorkflowStore()

    def stop_then_resume(topic):
        other.emergency_stop()
        other.emergency_stop(False)
        return Result(True, 'already dispatched')

    executor._tool_system_query.side_effect = stop_then_resume
    plan = dag.create_plan([{'tool': 'system_query', 'args': {'topic': 'battery'}},
                            {'tool': 'system_query', 'args': {'topic': 'disk'}, 'depends_on': ['a1']}])
    result = dag.DAGEngine(store).execute_plan(plan, executor, approval_digest=store.digest(plan))
    assert result['status'] == 'cancelled'
    assert result['results'][1]['status'] == 'cancelled'
    executor._tool_system_query.assert_called_once_with(topic='battery')


def test_approval_of_workflow_does_not_authorize_or_leave_pending_send(workflow):
    store, executor = workflow
    executor._tool_gmail_send_draft = Mock(return_value=Result(True, 'sent'))
    plan = dag.create_plan([{'tool': 'gmail_send_draft', 'args': {'draft_id': 'd1'}}])
    result = dag.DAGEngine(store).execute_plan(plan, executor, approval_digest=store.digest(plan))
    assert not result['ok'] and 'confirmation' in result['results'][0]['output']
    assert not executor.pending_approval()
    executor._tool_gmail_send_draft.assert_not_called()


@pytest.mark.parametrize('field,value', [('timeout_ms', True), ('depends_on', ''), ('resource_keys', None)])
def test_invalid_step_parameters_fail_before_review(field, value):
    with pytest.raises(dag.WorkflowError):
        dag.create_plan([{'tool': 'system_query', field: value}])


def test_late_result_does_not_start_dependent_action(workflow, monkeypatch):
    store, executor = workflow
    clock = [10.0]
    monkeypatch.setattr(dag.time, 'monotonic', lambda: clock[0])

    def late_result(topic):
        clock[0] += 1
        return Result(True, 'late')

    executor._tool_system_query.side_effect = late_result
    plan = dag.create_plan([{'tool': 'system_query', 'args': {'topic': 'battery'}, 'timeout_ms': 500},
                            {'tool': 'system_query', 'args': {'topic': 'disk'}, 'depends_on': ['a1']}])
    result = dag.DAGEngine(store).execute_plan(plan, executor, approval_digest=store.digest(plan))
    assert [r['status'] for r in result['results']] == ['timed_out', 'skipped_dependency']
    executor._tool_system_query.assert_called_once_with(topic='battery')


@pytest.mark.parametrize('status', ['dispatched_unverified', 'running', 'unknown'])
def test_unverified_receipt_never_unlocks_dependent_action(workflow, status):
    store, executor = workflow
    executor._tool_system_query.return_value = Result(True, json.dumps({'status': status}))
    plan = dag.create_plan([{'tool': 'system_query', 'args': {'topic': 'battery'}},
                            {'tool': 'system_query', 'args': {'topic': 'disk'}, 'depends_on': ['a1']}])
    result = dag.DAGEngine(store).execute_plan(plan, executor, approval_digest=store.digest(plan))
    assert not result['ok']
    assert result['results'][1]['status'] == 'skipped_dependency'
    executor._tool_system_query.assert_called_once_with(topic='battery')
