"""Synthetic reliability fixtures: late outcomes cannot replace terminal evidence."""

from harness.task_events import TaskEventStore


def test_late_success_after_cancellation_does_not_report_again(tmp_path):
    store = TaskEventStore(tmp_path / 'events.sqlite')
    event = {
        'task_id': 'agent:cancelled-task', 'source': 'agent', 'generation': 1,
        'state': 'running', 'terminal': False, 'title': 'Synthetic task',
        'message': 'Running', 'evidence': {'verified': False, 'scope': 'none'},
        'progress': None,
    }
    store.publish(event, source_revision=1)
    event.update(state='cancelled', terminal=True, message='Cancelled')
    cancelled = store.publish(event, source_revision=2)
    assert store.notices({'agent'}) == [cancelled]
    store.acknowledge(cancelled['sequence'])

    event.update(state='completed', message='Worker claims success',
                 evidence={'verified': True, 'scope': 'workspace_checks'})
    assert store.publish(event, source_revision=3) is None
    assert store.publish(event, source_revision=3) is None
    reopened = TaskEventStore(store.path)
    assert reopened.lookup(event['task_id']) == cancelled
    assert reopened.notices({'agent'}) == []
    assert reopened.replay(cancelled['sequence'])['events'] == []

