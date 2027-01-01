"""The plan review is not consent. Stopped or unapproved work cannot dispatch."""
import json
import os
import sys
import threading
import time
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

def test_stop_during_running_python_step_reports_unknown_effect(workflow):
    store, executor = workflow
    engine = dag.DAGEngine(store)
    started, release = threading.Event(), threading.Event()

    def blocking_action(topic):
        started.set()
        release.wait(3)
        return Result(True, 'completed after stop')

    executor._tool_system_query.side_effect = blocking_action
    plan = dag.create_plan([
        {'tool': 'system_query', 'args': {'topic': 'battery'}},
        {'tool': 'system_query', 'args': {'topic': 'disk'}, 'depends_on': ['a1']},
    ])
    result = {}
    worker = threading.Thread(
        target=lambda: result.update(engine.execute_plan(plan, executor, approval_digest=store.digest(plan))))
    worker.start()
    try:
        assert started.wait(2)
        store.emergency_stop()
        release.set()
        worker.join(3)
        assert not worker.is_alive()
        assert result['results'][0]['status'] == 'cancelled'
        assert result['results'][0]['effect_status'] == 'unknown'
        assert result['results'][1]['status'] == 'cancelled'
        executor._tool_system_query.assert_called_once_with(topic='battery')
    finally:
        release.set()
        worker.join(3)
        engine._pool.shutdown()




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
    assert result['results'][0]['effect_status'] == 'unknown'
    assert not result['ok']
    executor._tool_system_query.assert_called_once_with(topic='battery')


def test_deadline_returns_while_handler_is_blocked_and_keeps_resource_locked(workflow):
    store, executor = workflow
    engine = dag.DAGEngine(store)
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()

    def blocked(topic):
        entered.set()
        release.wait(3)
        finished.set()
        return Result(True, 'late')

    executor._tool_system_query.side_effect = blocked
    step = {'tool': 'system_query', 'args': {'topic': 'battery'}, 'resource_keys': ['meter'], 'timeout_ms': 150}
    plan = dag.create_plan([step, {'tool': 'system_query', 'args': {'topic': 'disk'}, 'depends_on': ['a1']}])
    try:
        result = engine.execute_plan(plan, executor, approval_digest=store.digest(plan))
        assert entered.is_set() and not finished.is_set()
        assert [r['status'] for r in result['results']] == ['timed_out', 'skipped_dependency']
        assert result['results'][0]['effect_status'] == 'unknown'
        next_plan = dag.create_plan([step])
        retry = engine.execute_plan(next_plan, executor, approval_digest=store.digest(next_plan))
        assert retry['results'][0]['status'] == 'timed_out'
        executor._tool_system_query.assert_called_once_with(topic='battery')
    finally:
        release.set()
        engine._pool.shutdown()
    assert engine.control('status', plan['task_id'])['results'][0]['status'] == 'timed_out'


def test_deadline_during_preparation_prevents_dispatch(workflow, monkeypatch):
    store, executor = workflow
    clock = [10.0]
    monkeypatch.setattr(dag.time, 'monotonic', lambda: clock[0])

    def expire(*_):
        clock[0] = 10.5

    executor.on_action = expire
    plan = dag.create_plan([{'tool': 'system_query', 'args': {'topic': 'disk'}, 'timeout_ms': 500}])
    result = dag.DAGEngine(store).execute_plan(plan, executor, approval_digest=store.digest(plan))
    assert result['results'][0]['status'] == 'timed_out'
    executor._tool_system_query.assert_not_called()


def test_workflow_shell_deadline_kills_and_reaps_instead_of_reporting_started(workflow, tmp_path):
    store, executor = workflow
    engine = dag.DAGEngine(store)
    pid = tmp_path / 'pid'
    command = [sys.executable, '-I', '-c',
               'import os, pathlib, sys, time; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(3)',
               str(pid)]
    executor._tool_system_query.side_effect = lambda **_: executor._shell(command, grace=1.5)
    plan = dag.create_plan([{'tool': 'system_query', 'args': {'topic': 'disk'}, 'timeout_ms': 400}])
    result = engine.execute_plan(plan, executor, approval_digest=store.digest(plan))
    engine._pool.shutdown()
    assert result['results'][0]['status'] == 'timed_out'
    child = int(pid.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


def test_cancelled_result_is_terminal_only_for_failed_dispatch():
    assert Result(True, 'cancelled').as_tool_result() == 'cancelled'
    assert json.loads(Result(False, 'cancelled').as_tool_result()) == {'status': 'cancelled'}


def test_workflow_stop_kills_active_shell_and_skips_dependent(workflow, tmp_path):
    store, executor = workflow
    engine = dag.DAGEngine(store)
    pid = tmp_path / 'pid'
    command = [sys.executable, '-I', '-c',
               'import os, pathlib, sys, time; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)',
               str(pid)]
    executor._tool_system_query.side_effect = lambda **_: executor._shell(command, timeout=10)
    plan = dag.create_plan([
        {'tool': 'system_query', 'args': {'topic': 'battery'}},
        {'tool': 'system_query', 'args': {'topic': 'disk'}, 'depends_on': ['a1']},
    ])
    result = {}
    worker = threading.Thread(
        target=lambda: result.update(engine.execute_plan(
            plan, executor, approval_digest=store.digest(plan))))
    worker.start()
    try:
        deadline = time.monotonic() + 3
        while not pid.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pid.exists()
        child = int(pid.read_text())
        store.emergency_stop()
        worker.join(3)
        assert not worker.is_alive()
        assert [step['status'] for step in result['results']] == ['cancelled', 'cancelled']
        executor._tool_system_query.assert_called_once_with(topic='battery')
        with pytest.raises(ProcessLookupError):
            os.kill(child, 0)
    finally:
        if worker.is_alive():
            store.emergency_stop()
            worker.join(3)
        engine._pool.shutdown()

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
def test_scheduler_requires_review_and_dispatches_once(workflow):
    store, executor = workflow
    store.register_workflow('scheduled', [{'tool': 'system_query', 'args': {'topic': 'battery'}}],
                            {'kind': 'after', 'seconds': 1})
    review = store.review_workflow('scheduled')
    scheduler = dag.EventScheduler(store, dag.DAGEngine(store), lambda: executor)
    scheduler.arm('scheduled', review['plan'], review['digest'])
    with pytest.raises(dag.WorkflowError, match='already armed'):
        scheduler.arm('scheduled', review['plan'], review['digest'])
    thread = scheduler._threads['scheduled']
    thread.join(3)
    scheduler._dispatch('scheduled', review['plan'], review['digest'])
    scheduler._dispatch('scheduled', review['plan'], review['digest'])
    scheduler.stop_watchers()
    executor._tool_system_query.assert_called_once_with(topic='battery')
    assert store.get_workflow('scheduled')['last_status'] == 'succeeded'


@pytest.mark.parametrize('change', ['expired', 'disabled', 'changed'])
def test_scheduler_rejects_stale_review_before_arming(workflow, change):
    store, executor = workflow
    store.register_workflow('scheduled', [{'tool': 'system_query', 'args': {'topic': 'battery'}}],
                            {'kind': 'after', 'seconds': 1})
    review = store.review_workflow('scheduled')
    if change == 'expired':
        review['plan']['deadline_ms'] = dag._now_ms() - 1
    elif change == 'disabled':
        store.unschedule_workflow('scheduled')
    else:
        store.register_workflow('scheduled', [{'tool': 'system_query', 'args': {'topic': 'disk'}}],
                                {'kind': 'after', 'seconds': 1})
    scheduler = dag.EventScheduler(store, dag.DAGEngine(store), lambda: executor)
    with pytest.raises(dag.WorkflowError):
        scheduler.arm('scheduled', review['plan'], review['digest'])
    assert not scheduler._threads
    executor._tool_system_query.assert_not_called()


def test_scheduler_stop_prevents_dispatch(workflow):
    store, executor = workflow
    store.register_workflow('scheduled', [{'tool': 'system_query', 'args': {'topic': 'battery'}}],
                            {'kind': 'after', 'seconds': 1})
    review = store.review_workflow('scheduled')
    scheduler = dag.EventScheduler(store, dag.DAGEngine(store), lambda: executor)
    scheduler.arm('scheduled', review['plan'], review['digest'])
    scheduler.stop_watchers()
    executor._tool_system_query.assert_not_called()


def test_workflow_watch_cli_arms_saved_review(workflow, tmp_path, monkeypatch, capsys):
    store, executor = workflow
    import control.__main__ as cli

    store.register_workflow('scheduled', [{'tool': 'system_query', 'args': {'topic': 'battery'}}],
                            {'kind': 'after', 'seconds': 1})
    review = store.review_workflow('scheduled')
    plan_file = tmp_path / 'review.json'
    plan_file.write_text(json.dumps(review))
    monkeypatch.setattr(cli, 'load', lambda: object())
    monkeypatch.setattr(cli, 'control_config', lambda _: Config())
    monkeypatch.setattr(cli, 'load_env', lambda _: None)
    monkeypatch.setattr(cli, 'Executor', lambda _: executor)
    assert cli.main(['workflow', 'watch', 'scheduled', '--plan', str(plan_file),
                     '--digest', review['digest']]) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'succeeded'
    executor._tool_system_query.assert_called_once_with(topic='battery')

def test_watch_does_not_borrow_an_earlier_success(workflow, monkeypatch):
    store, executor = workflow
    store.register_workflow('scheduled', [{'tool': 'system_query', 'args': {'topic': 'battery'}}],
                            {'kind': 'window', 'class': 'test'})
    store.update_workflow_status('scheduled', 'succeeded')
    review = store.review_workflow('scheduled')
    monkeypatch.setattr(dag.hypr_native, 'hypr_socket_path', lambda _: None)
    scheduler = dag.EventScheduler(store, dag.DAGEngine(store), lambda: executor)
    with pytest.raises(dag.WorkflowError, match='event source unavailable'):
        scheduler.watch('scheduled', review['plan'], review['digest'])
    executor._tool_system_query.assert_not_called()


def test_reregister_does_not_reauthorize_disabled_watch(workflow):
    store, executor = workflow
    actions = [{'tool': 'system_query', 'args': {'topic': 'battery'}}]
    trigger = {'kind': 'after', 'seconds': 1}
    store.register_workflow('scheduled', actions, trigger)
    review = store.review_workflow('scheduled')
    store.unschedule_workflow('scheduled')
    store.register_workflow('scheduled', actions, trigger)
    scheduler = dag.EventScheduler(store, dag.DAGEngine(store), lambda: executor)
    with pytest.raises(dag.WorkflowError, match='changed_or_disabled'):
        scheduler.arm('scheduled', review['plan'], review['digest'])
    executor._tool_system_query.assert_not_called()



def test_calendar_trigger_rejected_at_registration(workflow):
    store, _ = workflow
    with pytest.raises(dag.WorkflowError, match='unsupported trigger'):
        store.register_workflow('calendar', [{'tool': 'system_query'}],
                                {'kind': 'calendar', 'expression': '* * * * *'})


def test_disable_after_arm_blocks_event_dispatch(workflow):
    store, executor = workflow
    store.register_workflow('scheduled', [{'tool': 'system_query', 'args': {'topic': 'battery'}}],
                            {'kind': 'after', 'seconds': 1})
    review = store.review_workflow('scheduled')
    scheduler = dag.EventScheduler(store, dag.DAGEngine(store), lambda: executor)
    scheduler.arm('scheduled', review['plan'], review['digest'])
    store.unschedule_workflow('scheduled')
    scheduler._threads['scheduled'].join(3)
    scheduler.stop_watchers()
    executor._tool_system_query.assert_not_called()
    assert not store.history()
