"""Fail-closed records and the real background-task admission boundary."""
import asyncio
import json
import time
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from jsonschema import Draft202012Validator

from contracts import phase1_contracts as contracts
from filesystem.task_runner import TaskPlanError, TaskRunner


@pytest.fixture
def envelope():
    now = time.time()
    return {
        'task': {'id': 't1', 'user_goal': 'Inspect workspace metadata',
                 'approved_scope': 'user', 'dependencies': [], 'deadline': now + 60,
                 'budgets': {'retrieval_calls': 2, 'time_seconds': 2, 'model_calls': 0},
                 'required_evidence': ['c1'], 'acceptance_predicates': ['Report actual metadata']},
        'steps': [{'tool': 'workspace_awareness', 'args': {'action': 'status'}}],
        'observations': [{'id': 'o1', 'source': 'workspace_observer', 'schema_version': 1,
                          'scope': 'user', 'observed_at': now - 1, 'expiry': now + 30,
                          'availability': 'available', 'sensitivity': 'internal',
                          'evidence_refs': [], 'data': {'available': True}}],
        'claims': [{'id': 'c1', 'claim_type': 'observation', 'scope': 'user',
                    'source': 'workspace_observer', 'evidence_refs': ['o1'],
                    'observed_at': now - 1, 'epistemic_status': 'supported',
                    'sensitivity': 'internal', 'revision': 1, 'text': 'Observer sampled'}],
        'gaps': [{'id': 'g1', 'task_id': 't1', 'claim_ids': ['c1'], 'gap_type': 'missing',
                  'reason': 'Collector evidence needed', 'priority': 'required',
                  'attempted_sources': ['workspace_observer'], 'deadline': now + 30,
                  'resolution_status': 'resolved'}],
        'intents': [{'id': 'i1', 'task_id': 't1', 'operation': 'workspace_awareness',
                     'normalized_arguments': {'action': 'status'}, 'target': 'workspace',
                     'preconditions': ['c1'], 'expected_postconditions': ['Return metadata'],
                     'recovery_limitations': 'Read-only', 'approval_ref': None}],
        'outcomes': [{'intent_id': 'i1', 'approval_ref': None, 'receipt': {},
                      'execution_state': 'not_started', 'verification_evidence': [],
                      'unresolved_uncertainties': []}],
    }


@pytest.fixture
def evidence_chain(envelope):
    observation = envelope['observations'][0]
    claim = envelope['claims'][0]
    envelope['observations'].append({**observation, 'id': 'o2', 'evidence_refs': ['o1']})
    envelope['claims'].extend([
        {**claim, 'id': 'old', 'superseded_by': 'c1'},
        {**claim, 'id': 'c2', 'evidence_refs': ['o2', 'c1']},
    ])
    return envelope


def test_schema_and_every_record_validate(envelope):
    Draft202012Validator.check_schema(contracts._SCHEMA)
    pairs = [('Task', envelope['task']), ('Observation', envelope['observations'][0]),
             ('KnowledgeClaim', envelope['claims'][0]), ('Gap', envelope['gaps'][0]),
             ('ActionIntent', envelope['intents'][0]), ('ExecutionOutcome', envelope['outcomes'][0])]
    for name, data in pairs:
        record = getattr(contracts, name)(**data)
        contracts.validate_record(name, record.to_dict())
        Draft202012Validator(contracts._SCHEMA).validate(record.to_dict())
        with pytest.raises(ValueError):
            contracts.validate_record(name, {**data, 'unknown_field': True})
    admitted = contracts.admit_task_plan(envelope, expected_scope='user')
    admitted['task']['budgets']['retrieval_calls'] = 0
    assert envelope['task']['budgets']['retrieval_calls'] == 2


@pytest.mark.parametrize('budget,value', [
    ('retrieval_calls', -1), ('retrieval_calls', True), ('model_calls', -1),
    ('time_seconds', 0), ('time_seconds', float('nan')),
    ('time_seconds', float('inf')), ('retrieval_calls', 129),
])
def test_task_constructor_rejects_invalid_budgets(envelope, budget, value):
    envelope['task']['budgets'][budget] = value
    with pytest.raises(ValueError):
        contracts.Task(**envelope['task'])


@pytest.mark.parametrize('section,field,value', [
    ('observations', 'availability', 'invented'),
    ('observations', 'schema_version', True),
    ('observations', 'observed_at', float('nan')),
    ('claims', 'revision', 0), ('claims', 'epistemic_status', 'guaranteed'),
    ('gaps', 'priority', 'eventually'), ('gaps', 'resolution_status', 'ignored'),
    ('intents', 'expected_postconditions', []), ('outcomes', 'execution_state', 'approved'),
])
def test_record_constructors_reject_invalid_fields(envelope, section, field, value):
    names = {'observations': 'Observation', 'claims': 'KnowledgeClaim', 'gaps': 'Gap',
             'intents': 'ActionIntent', 'outcomes': 'ExecutionOutcome'}
    record = envelope[section][0]
    record[field] = value
    with pytest.raises(ValueError):
        getattr(contracts, names[section])(**record)


@pytest.mark.parametrize('change', [
    lambda e: e['task'].update(approved_scope='project:other'),
    lambda e: e['observations'][0].update(scope='project:other'),
    lambda e: e['claims'][0].update(scope='project:other'),
    lambda e: e['task'].update(deadline=1),
    lambda e: e['task'].update(dependencies=['unknown']),
    lambda e: e['task'].update(required_evidence=['missing']),
    lambda e: e['task'].update(acceptance_predicates=[]),
    lambda e: e['task']['budgets'].update(retrieval_calls=0),
    lambda e: e['observations'][0].update(id='c1'),
    lambda e: e['observations'][0].update(expiry=1),
    lambda e: e['observations'][0].update(observed_at=time.time() + 100),
    lambda e: e['observations'][0].update(sensitivity='secret-forbidden'),
    lambda e: e['claims'][0].update(evidence_refs=['missing']),
    lambda e: e['claims'][0].update(evidence_refs=['c1']),
    lambda e: e['claims'][0].update(superseded_by='missing'),
    lambda e: e['claims'][0].update(epistemic_status='verified'),
    lambda e: e['gaps'][0].update(task_id='another-task'),
    lambda e: e['gaps'][0].update(claim_ids=['missing']),
    lambda e: e['gaps'][0].update(resolution_status='open'),
    lambda e: e['intents'][0].update(operation='run_shell'),
    lambda e: e['intents'][0].update(preconditions=['missing']),
    lambda e: e['intents'][0].update(expires_at=1),
    lambda e: e['intents'][0].update(approval_ref='forged-approval'),
    lambda e: e['outcomes'][0].update(intent_id='missing'),
    lambda e: e['outcomes'][0].update(approval_ref='forged-approval'),
    lambda e: e['outcomes'].append(deepcopy(e['outcomes'][0])),
    lambda e: e.update(unknown_field=True),
])
def test_admission_rejects_malformed_cross_scope_or_authority_claims(envelope, change):
    change(envelope)
    with pytest.raises(ValueError):
        contracts.admit_task_plan(envelope, expected_scope='user')


@pytest.mark.parametrize('raw', ['{"x":1,"x":2}', '{"x":NaN}', '{"x":1e999}',
                                  '{"x":Infinity}', '[' * 2000 + ']' * 2000, '"' + 'x' * 30001 + '"'])
def test_plan_parser_rejects_ambiguous_or_unbounded_json(raw):
    with pytest.raises(ValueError):
        contracts.decode_plan(raw)


@pytest.mark.asyncio
@pytest.mark.parametrize('required,preconditions,change', [
    (['o1'], [], lambda e: e['observations'][0].update(availability='unavailable')),
    ([], ['o1'], lambda e: e['observations'][0].update(availability='paused')),
    (['c2'], [], lambda e: e['observations'][1].update(availability='stale')),
    ([], ['c2'], lambda e: e['observations'][0].update(availability='locked')),
    (['c2'], [], lambda e: e['claims'][2].update(superseded_by='c1')),
    ([], ['c2'], lambda e: e['claims'][2].update(evidence_refs=['o2', 'old'])),
    (['c2'], [], lambda e: e['claims'][0].update(evidence_refs=[])),
    ([], ['c2'], lambda e: e['claims'][0].update(epistemic_status='unknown')),
    (['c2'], [], lambda e: e['claims'][0].update(epistemic_status='disputed')),
    (['c2'], [], lambda e: e['observations'][0].update(evidence_refs=['c2'])),
    ([], [], lambda e: e['claims'][0].update(evidence_refs=['c2'])),
    ([], [], lambda e: e['claims'][0].update(superseded_by='old')),
    ([], [], lambda e: e['claims'][0].update(superseded_by='o1')),
])
async def test_invalid_evidence_rejected_before_dispatch(evidence_chain, required, preconditions, change):
    evidence_chain['task']['required_evidence'] = required
    evidence_chain['intents'][0]['preconditions'] = preconditions
    change(evidence_chain)
    execute = AsyncMock()
    runner = TaskRunner(execute, lambda tool, args: True)
    try:
        with pytest.raises(TaskPlanError):
            runner.start('Inspect metadata', json.dumps(evidence_chain))
        assert runner.list_tasks() == {'tasks': []}
        execute.assert_not_awaited()
    finally:
        await runner.close()


@pytest.mark.asyncio
async def test_scoped_contract_executes_through_task_runner(evidence_chain):
    envelope = evidence_chain
    envelope['task']['required_evidence'] = ['c2']
    envelope['intents'][0]['preconditions'] = ['o2']
    envelope['observations'].append({**envelope['observations'][0], 'id': 'optional',
                                     'availability': 'locked', 'data': {}})
    execute = AsyncMock(return_value={'status': 'done', 'context': 'metadata only'})
    runner = TaskRunner(execute, lambda tool, args: True)
    try:
        job = runner.start('Inspect metadata', json.dumps(envelope))
        await runner._workers[job['id']]
        assert runner.status(job['id'])['status'] == 'completed'
        execute.assert_awaited_once_with('workspace_awareness', {'action': 'status'})
    finally:
        await runner.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('tool,args', [
    ('workspace_awareness', {'action': 'read_selection'}),
    ('workspace_awareness', {'action': 'read_terminal'}),
    ('run_shell', {'command': 'echo test'}), ('manage_packages', {'action': 'remove'}),
    ('execute_domain_tool', {'domain': 'desktop', 'tool_name': 'workspace_awareness',
                             'arguments_json': '{"action":"read_selection"}'}),
])
async def test_contract_cannot_grant_execution_or_private_content(envelope, tool, args):
    execute = AsyncMock()
    runner = TaskRunner(execute, lambda tool, args: True)
    envelope['steps'] = [{'tool': tool, 'args': args}]
    try:
        with pytest.raises(TaskPlanError):
            runner.start('Unsafe contract', json.dumps(envelope))
        execute.assert_not_awaited()
        assert runner.list_tasks() == {'tasks': []}
    finally:
        await runner.close()


@pytest.mark.asyncio
async def test_contract_rechecks_deadline_before_dispatch(envelope, monkeypatch):
    execute = AsyncMock()
    runner = TaskRunner(execute, lambda tool, args: True)
    job = runner.start('Inspect metadata', json.dumps(envelope))
    monkeypatch.setattr('filesystem.task_runner.time.time', lambda: envelope['task']['deadline'] + 1)
    try:
        await runner._workers[job['id']]
        assert runner.status(job['id'])['status'] == 'failed'
        execute.assert_not_awaited()
    finally:
        await runner.close()


@pytest.mark.asyncio
async def test_contract_cancels_a_read_that_exhausts_its_time_budget(envelope):
    cancelled = asyncio.Event()

    async def blocked(tool, args):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    envelope['task']['budgets']['time_seconds'] = .02
    runner = TaskRunner(blocked, lambda tool, args: True)
    try:
        job = runner.start('Bounded read', json.dumps(envelope))
        await runner._workers[job['id']]
        assert runner.status(job['id'])['status'] == 'failed'
        assert cancelled.is_set()
    finally:
        await runner.close()
