import hashlib
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from harness.durable_hermes import DurableHermes, GoalWorker
from harness.hermes_bridge import HermesBridge


class Supervisor:
    def __init__(self): self.calls=[]
    def start(self, root, job): self.calls.append(job['id'])


class Bridge:
    def __init__(self):
        self.submits=[]
        self.value={'status':'started'}
        self.cancelled=[]
    async def create_session(self, **kw): return 'native-owned'
    async def admit(self, session_id, prompt, submission_id):
        self.submits.append(submission_id)
        return {'admission_id':'admission-one','status':'started'}
    async def receipt(self, *args): return self.value
    async def cancel_admission(self,*args): return {'status':'started','execution_generation':1}
    async def cancel(self, session, **kwargs):
        self.cancelled.append(session);return {'acknowledged':True}
    async def close(self): pass


@pytest.mark.asyncio
async def test_voice_restart_does_not_cancel_or_replay_native_work(tmp_path):
    bridge=Bridge();supervisor=Supervisor()
    client=DurableHermes(tmp_path,bridge=bridge,supervisor=supervisor)
    item=client.start('Write report', request_key='voice-turn-one')
    worker=GoalWorker(tmp_path,item['id'],bridge=bridge)
    assert not await worker.step()
    assert len(bridge.submits)==1
    await client.close()
    assert not bridge.cancelled
    returning=DurableHermes(tmp_path,bridge=bridge,supervisor=supervisor)
    same=returning.start('Write report',request_key='voice-turn-one')
    assert same['id']==item['id'] and len(supervisor.calls)==1
    assert not await worker.step()
    assert len(bridge.submits)==1
    bridge.value={'status':'terminal','outcome':'completed','result':{'final_response':'Report summary.'}}
    assert await worker.step()
    await returning.refresh()
    assert returning.status(item['id'])['state']=='completed'
    assert returning.status(item['id'])['output']=='Report summary.'
    assert not returning.status(item['id'])['verified']
    with pytest.raises(ValueError,match='different goal'):
        returning.start('A different report',request_key='voice-turn-one')


@pytest.mark.asyncio
async def test_missing_required_artifact_fails_after_successful_native_exit(tmp_path):
    bridge=Bridge();client=DurableHermes(tmp_path,bridge=bridge,supervisor=Supervisor())
    job=client.start('Create result',acceptance_checks=[{'path':'result.txt','sha256':hashlib.sha256(b'42').hexdigest()}])
    worker=GoalWorker(tmp_path,job['id'],bridge=bridge)
    await worker.step()
    bridge.value={'status':'terminal','outcome':'completed','result':{'final_response':'Done'}}
    assert await worker.step()
    client._recover()
    assert client.status(job['id'])['state']=='failed'
    assert client.status(job['id'])['acceptance']['status']=='failed'



@pytest.mark.asyncio
async def test_unverified_workspace_stays_unknown_through_refresh(tmp_path, monkeypatch):
    bridge = Bridge()
    supervisor = Supervisor()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=supervisor)
    job = client.start('Read a document', request_key='verify-uncertain')
    worker = GoalWorker(tmp_path, job['id'], bridge=bridge)
    await worker.step()
    bridge.value = {'status': 'terminal', 'outcome': 'completed',
                    'result': {'final_response': 'Document read.'}}

    async def inconclusive(*_):
        return {'status': 'unverified', 'reason': 'TimeoutError', 'functional_verified': False}

    monkeypatch.setattr('harness.durable_hermes.verify_workspace_changes', inconclusive)
    assert await worker.step()
    result = worker.load()
    assert result['state'] == 'interrupted'
    assert result['execution'] == 'unknown'
    assert result['reconciliation_required'] is True
    await client.refresh(job['id'])
    result = client.status(job['id'])
    assert result['state'] == 'interrupted'
    assert result['execution'] == 'unknown'
    assert len(bridge.submits) == 1
    await client.close()
    returning = DurableHermes(tmp_path, bridge=bridge, supervisor=supervisor)
    same = returning.start('Read a document', request_key='verify-uncertain')
    assert same['id'] == job['id']
    assert len(supervisor.calls) == 1
    await returning.cancel(job['id'])
    restarted_worker = GoalWorker(tmp_path, job['id'], bridge=bridge)
    assert await restarted_worker.step()
    result = restarted_worker.load()
    assert result['state'] == 'interrupted'
    assert result['execution'] == 'unknown'
    assert result['reconciliation_required'] is True
    assert result['cancellation_acknowledged'] is True
    await returning.refresh(job['id'])
    assert returning.status(job['id'])['execution'] == 'unknown'
    assert returning.start('Read a document', request_key='verify-uncertain')['id'] == job['id']
    assert len(bridge.submits) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('replacement', [False, True])
async def test_refresh_preserves_failed_assignment_and_successful_replacement(tmp_path, monkeypatch, replacement):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Run required assignment')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    children = [{'id': 'failed', 'state': 'failed', 'execution': 'response_received',
                 'assignment_hash': 'assignment'}]
    if replacement:
        children.append({'id': 'replacement', 'state': 'completed', 'execution': 'response_received',
                         'assignment_hash': 'assignment'})
    monkeypatch.setattr(GoalWorker, 'children', lambda self, job: children)
    worker.update(consumed_children=[child['id'] for child in children])
    bridge.value = {'status': 'terminal', 'outcome': 'completed', 'result': {'final_response': 'Done'}}
    verifier = AsyncMock(return_value={'status': 'unverified', 'reason': 'TimeoutError'})
    monkeypatch.setattr('harness.durable_hermes.verify_workspace_changes', verifier)
    assert await worker.step()
    assert worker.load()['execution'] == 'unknown'
    verifier.return_value = {'status': 'not_applicable'}
    await client.refresh(item['id'])
    result = client.status(item['id'])
    assert result['state'] == ('completed' if replacement else 'failed')
    assert result['execution'] == 'response_received'
    assert result['reconciliation_required'] is False
    assert len(bridge.submits) == 1


@pytest.mark.asyncio
async def test_unknown_child_keeps_parent_unknown_after_bounded_review_and_refresh(tmp_path, monkeypatch):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Inspect uncertain worker effects')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    child = {'id': 'uncertain', 'state': 'interrupted', 'execution': 'unknown'}
    monkeypatch.setattr(GoalWorker, 'children', lambda self, job: [child])
    bridge.value = {'status': 'terminal', 'outcome': 'completed', 'result': {'final_response': 'Reviewed'}}
    assert not await worker.step()
    assert await worker.step()
    assert len(bridge.submits) == 2
    await client.refresh(item['id'])
    result = client.status(item['id'])
    assert result['state'] == 'interrupted'
    assert result['execution'] == 'unknown'
    assert result['reconciliation_required'] is True
    assert result['verified'] is False
    assert result['announcement_state'] != 'completed'
    assert len(bridge.submits) == 2


@pytest.mark.asyncio
async def test_failed_required_digest_survives_unknown_workspace_and_refresh(tmp_path):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Write exact result', acceptance_checks=[
        {'path': 'result.txt', 'sha256': hashlib.sha256(b'42').hexdigest()}])
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    workspace = Path(worker.load()['workspace'])
    (workspace / 'result.txt').write_text('wrong')
    unsupported = workspace / 'unchecked.ts'
    unsupported.write_text('const answer = 42;')
    bridge.value = {'status': 'terminal', 'outcome': 'completed', 'result': {'final_response': 'Done'}}
    assert await worker.step()
    result = worker.load()
    assert result['state'] == 'failed'
    assert result['acceptance']['status'] == 'failed'
    assert result['verification']['status'] == 'unverified'
    assert result['execution'] == 'unknown'
    assert result['reconciliation_required'] is True
    unsupported.unlink()
    await client.refresh(item['id'])
    result = client.status(item['id'])
    assert result['state'] == 'failed'
    assert result['acceptance']['status'] == 'failed'
    assert result['verified'] is False
    assert result['announcement_state'] != 'completed'


@pytest.mark.asyncio
@pytest.mark.parametrize('correct', [False, True])
async def test_refresh_runs_required_digest_checks_before_completing(tmp_path, correct):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Recover exact result', acceptance_checks=[
        {'path': 'result.txt', 'sha256': hashlib.sha256(b'42').hexdigest()}])
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    Path(worker.load()['workspace'], 'result.txt').write_text('42' if correct else 'wrong')
    worker.update(state='interrupted', execution='unknown', reconciliation_required=True)
    bridge.value = {'status': 'terminal', 'outcome': 'completed', 'result': {'final_response': 'Recovered'}}
    await client.refresh(item['id'])
    result = client.status(item['id'])
    assert result['state'] == ('completed' if correct else 'failed')
    assert result['acceptance']['status'] == ('passed' if correct else 'failed')
    assert result['verified'] is correct
    assert (result['announcement_state'] == 'completed') is correct
    assert result['reconciliation_required'] is False
    assert len(bridge.submits) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('outcome, flags', [
    ('failed', {}), ('interrupted', {}), ('completed', {'failed': True}),
    ('completed', {'interrupted': True}),
])
async def test_failed_native_receipt_cannot_announce_incidental_bytes_as_success(tmp_path, outcome, flags):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Recover failed result')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    Path(worker.load()['workspace'], 'incidental.txt').write_text('valid incidental bytes')
    worker.update(state='interrupted', execution='unknown', reconciliation_required=True)
    bridge.value = {'status': 'terminal', 'outcome': outcome,
                    'result': {'final_response': 'Incomplete', **flags}}
    await client.refresh(item['id'])
    result = client.status(item['id'])
    assert result['verification']['status'] == 'passed'
    assert result['state'] == 'failed'
    assert result['verified'] is False
    assert result['announcement_state'] != 'completed'
    assert len(bridge.submits) == 1

@pytest.mark.asyncio
async def test_unknown_receipt_is_not_replayed(tmp_path):
    bridge=Bridge();client=DurableHermes(tmp_path,bridge=bridge,supervisor=Supervisor())
    job=client.start('Read a document');worker=GoalWorker(tmp_path,job['id'],bridge=bridge)
    await worker.step()
    bridge.value={'status':'unknown'}
    assert await worker.step()
    assert len(bridge.submits)==1
    assert worker.load()['execution']=='unknown'
    await client.cancel(job['id'])
    assert await worker.step()
    assert worker.load()['execution'] == 'unknown'
    assert worker.load()['reconciliation_required'] is True
    assert worker.load()['cancellation_acknowledged'] is True
    assert len(bridge.submits) == 1


@pytest.mark.asyncio
async def test_cancel_waits_for_native_and_descendant_receipts(tmp_path, monkeypatch):
    bridge=Bridge();client=DurableHermes(tmp_path,bridge=bridge,supervisor=Supervisor())
    job=client.start('Research');worker=GoalWorker(tmp_path,job['id'],bridge=bridge)
    await worker.step();await client.cancel(job['id'])
    monkeypatch.setattr(worker,'cancel_children',AsyncMock(return_value=False))
    assert await worker.step()
    assert worker.load()['execution']=='unknown'
    assert bridge.cancelled==['native-owned']


@pytest.mark.asyncio
async def test_handoff_is_generation_fenced_and_preserves_saved_work(tmp_path):
    bridge=Bridge();client=DurableHermes(tmp_path,bridge=bridge,supervisor=Supervisor())
    item=client.start('Prepare a plan');worker=GoalWorker(tmp_path,item['id'],bridge=bridge)
    await worker.step()
    r=await client.handoff(item['id'],'jarvis',1)
    assert r['coordinator_owner']=='jarvis' and r['owner_generation']==2
    assert r['session_id']=='native-owned'
    with pytest.raises(ValueError,match='Stale'):
        await client.handoff(item['id'],'hermes',1)
    assert await worker.step()


@pytest.mark.asyncio
async def test_worker_completion_wakes_hermes_once_with_same_event_identity(tmp_path, monkeypatch):
    bridge=Bridge();client=DurableHermes(tmp_path,bridge=bridge,supervisor=Supervisor())
    item=client.start('Implement and review');worker=GoalWorker(tmp_path,item['id'],bridge=bridge)
    await worker.step()
    bridge.value={'status':'terminal','outcome':'completed','result':{'final_response':'Worker started'}}
    child={'id':'child-one','state':'completed','name':'Write implementation'}
    monkeypatch.setattr(worker,'children',lambda j:[child])
    assert not await worker.step()
    assert worker.load()['review_round']==1
    assert worker.load()['submission_id'].startswith('review-')
    assert await worker.step()  # admits review, reads its completion; no repeated child event
    assert len(bridge.submits)==2


@pytest.mark.asyncio
async def test_resumed_child_requires_new_review_before_parent_completion(tmp_path, monkeypatch):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Review both attempts')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    worker.update(consumed_children=['child'])
    bridge.value = {'status': 'terminal', 'outcome': 'completed', 'result': {'final_response': 'Reviewed'}}
    child = {'id': 'child', 'state': 'running', 'native_attempt': 2}
    monkeypatch.setattr(worker, 'children', lambda _: [child])
    assert not await worker.step()
    assert worker.load()['execution'] == 'waiting_children'
    child['state'] = 'completed'
    assert not await worker.step()
    assert worker.load()['consumed_children'] == ['child', 'child:2']
    assert await worker.step()
    assert worker.load()['state'] == 'completed'
    assert len(bridge.submits) == 2


@pytest.mark.asyncio
async def test_parent_cannot_acknowledge_missing_child_receipt(tmp_path, monkeypatch):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Inspect missing worker')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    worker.update(consumed_children=['missing:2'])
    monkeypatch.setattr(worker, 'children', lambda _: [])
    await client.cancel(item['id'])
    assert await worker.step()
    assert worker.load()['cancellation_acknowledged'] is False
    assert worker.load()['execution'] == 'unknown'


@pytest.mark.asyncio
async def test_private_session_registry_survives_client_restart(tmp_path):
    (tmp_path / '.git').mkdir()
    first=HermesBridge(python='python',ownership_path=tmp_path/'owned.json')
    first._request=AsyncMock(return_value={'session_id':'mine'})
    await first.create_session(workspace=tmp_path)
    second=HermesBridge(python='python',ownership_path=tmp_path/'owned.json')
    second._owned('mine')
    with pytest.raises(ValueError,match='Only sessions'):
        second._owned('foreign')
    assert (tmp_path/'owned.json').stat().st_mode & 0o777==0o600


@pytest.mark.asyncio
async def test_worktree_failure_does_not_submit_a_native_prompt(tmp_path, monkeypatch):
    bridge=Bridge();client=DurableHermes(tmp_path,bridge=bridge,supervisor=Supervisor())
    item=client.start('Implement a feature');worker=GoalWorker(tmp_path,item['id'],bridge=bridge)
    monkeypatch.setattr(worker.client,'_workspace',lambda job: (_ for _ in ()).throw(OSError('No worktree')))
    assert await worker.step()
    assert worker.load()['state']=='failed' and worker.load()['execution']=='not_started'
    assert bridge.submits==[]


@pytest.mark.asyncio
async def test_old_owner_cannot_finalize_after_generation_handoff(tmp_path):
    from harness.durable_hermes import OwnershipChanged
    bridge=Bridge();client=DurableHermes(tmp_path,bridge=bridge,supervisor=Supervisor())
    item=client.start('Review the task');worker=GoalWorker(tmp_path,item['id'],bridge=bridge)
    await worker.step()
    await client.handoff(item['id'],'jarvis',1)
    with pytest.raises(OwnershipChanged):
        worker.update(state='completed',output='stale completion')
    assert worker.load()['coordinator_owner']=='jarvis'


@pytest.mark.asyncio
@pytest.mark.parametrize('native_outcome, review_round', [('failed', 0), ('completed', 3)])
async def test_early_failure_does_not_hide_unknown_child_execution(tmp_path, monkeypatch, native_outcome, review_round):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Inspect unfinished child')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    worker.update(review_round=review_round)
    monkeypatch.setattr(GoalWorker, 'children', lambda self, job: [
        {'id': 'uncertain', 'state': 'interrupted', 'execution': 'unknown'}])
    bridge.value = {'status': 'terminal', 'outcome': native_outcome,
                    'result': {'final_response': 'Incomplete'}}
    assert await worker.step()
    result = worker.load()
    assert result['state'] == 'failed'
    assert result['execution'] == 'unknown'
    assert result['reconciliation_required'] is True
    assert result['verified'] is False
    assert len(bridge.submits) == 1


@pytest.mark.asyncio
async def test_repeated_unknown_refresh_does_not_reannounce_unchanged_result(tmp_path, monkeypatch):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Inspect uncertain result')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    monkeypatch.setattr('harness.durable_hermes.verify_workspace_changes',
                        AsyncMock(return_value={'status': 'unverified', 'reason': 'TimeoutError'}))
    bridge.value = {'status': 'terminal', 'outcome': 'completed', 'result': {'final_response': 'Uncertain'}}
    assert await worker.step()
    acknowledged = worker.update(notice_acknowledged=True)
    await client.refresh(item['id'])
    await client.refresh(item['id'])
    result = client.status(item['id'])
    assert result['event_sequence'] == acknowledged['event_sequence']
    assert result['notice_acknowledged'] is True
    assert result['execution'] == 'unknown'
    assert len(bridge.submits) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('running, uncertain', [(False, False), (True, False), (True, True)])
async def test_expired_goal_stops_without_new_admission(tmp_path, monkeypatch, running, uncertain):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Stop at the deadline')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    if running:
        assert not await worker.step()
    stopped_children = AsyncMock(return_value=True)
    monkeypatch.setattr(worker, 'cancel_children', stopped_children)
    worker.update(deadline=0, reconciliation_required=uncertain)
    assert await worker.step()
    result = worker.load()
    assert result['state'] == ('interrupted' if uncertain else 'cancelled')
    assert result['execution'] == ('unknown' if uncertain else 'cancel_acknowledged')
    assert result['reconciliation_required'] is uncertain
    assert result['cancellation_acknowledged'] is True
    assert bridge.cancelled == (['native-owned'] if running else [])
    assert len(bridge.submits) == (1 if running else 0)
    stopped_children.assert_awaited_once()
    if not running:
        assert result['session_id'] is None
        assert not result.get('workspace')


@pytest.mark.asyncio
async def test_refresh_cannot_bypass_exhausted_child_review(tmp_path, monkeypatch):
    bridge = Bridge()
    client = DurableHermes(tmp_path, bridge=bridge, supervisor=Supervisor())
    item = client.start('Review every assigned result')
    worker = GoalWorker(tmp_path, item['id'], bridge=bridge)
    await worker.step()
    worker.update(review_round=3)
    monkeypatch.setattr(GoalWorker, 'children', lambda self, job: [
        {'id': 'unreviewed', 'state': 'completed', 'execution': 'response_received'}])
    Path(worker.load()['workspace'], 'result.txt').write_text('valid bytes')
    bridge.value = {'status': 'terminal', 'outcome': 'completed', 'result': {'final_response': 'Done'}}
    assert await worker.step()
    failed = worker.load()
    assert failed['state'] == 'failed'
    await client.refresh(item['id'])
    result = client.status(item['id'])
    assert result['state'] == 'failed'
    assert result['execution'] == 'unknown'
    assert result['reconciliation_required'] is True
    assert result['verified'] is False
    assert result.get('announcement_state') != 'completed'
    assert result['summary'] == failed['summary']
    assert result['event_sequence'] == failed['event_sequence']
    assert len(bridge.submits) == 1
