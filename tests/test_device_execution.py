import asyncio
from unittest.mock import AsyncMock

import pytest

from control.device_execution import SharedToolExecutor


@pytest.mark.asyncio
async def test_same_action_is_never_executed_twice_even_after_restart(tmp_path):
    skills = type('Skills', (), {'declarations': [{'name': 'system_query'}], 'execute': AsyncMock(return_value='ok')})()
    ledger = tmp_path / 'calls.sqlite'
    router = SharedToolExecutor(skills, ledger)
    request = {'request_id': 'phone:1', 'name': 'system_query', 'args': {'topic': 'time'}}
    first, second = await asyncio.gather(router.call(request), router.call(request))
    assert first == second
    assert skills.execute.await_count == 1
    router.close()
    router = SharedToolExecutor(skills, ledger)
    assert await router.call(request) == first
    assert skills.execute.await_count == 1
    assert 'error' in await router.call({**request, 'args': {'topic': 'os'}})
    router.close()


@pytest.mark.asyncio
async def test_uncertain_call_is_not_replayed(tmp_path):
    skills = type('Skills', (), {'declarations': [{'name': 'action'}], 'execute': AsyncMock(side_effect=RuntimeError)})()
    router = SharedToolExecutor(skills, tmp_path / 'ledger')
    request = {'request_id': 'phone:2', 'name': 'action', 'args': {}}
    assert (await router.call(request))['status'] == 'unknown'
    assert (await router.call(request))['status'] == 'unknown'
    assert skills.execute.await_count == 1
    assert 'error' in await router.call({**request, 'name': 'not_enabled'})
    router.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('output,status', [
    ('ERROR: action did not run', 'failed'),
    ('{"status":"blocked","verified":false}', 'blocked'),
    ('{"status":"unverified_effect","verified":false}', 'unverified'),
    ('{"status":"queued","id":"fixture"}', 'queued'),
    ('{"task":{"status":"running","id":"fixture"}}', 'running'),
])
async def test_shared_executor_does_not_promote_incomplete_results(tmp_path, output, status):
    skills = type('Skills', (), {'declarations': [{'name': 'action'}],
                                'execute': AsyncMock(return_value=output)})()
    router = SharedToolExecutor(skills, tmp_path / 'calls.sqlite')
    try:
        request = {'request_id': 'fixture:incomplete', 'name': 'action', 'args': {}}
        result = await router.call(request)
        assert result['status'] == status
        assert result['completed'] is False
        assert await router.call(request) == result
        skills.execute.assert_awaited_once()
    finally:
        router.close()


