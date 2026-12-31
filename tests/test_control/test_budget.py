"""Quota admission and dispatch tests. No remote transport is used."""
import asyncio
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from connectors import internet_search as search
from control import Config, Result, budget, grounding, planner
from harness.model_routes import ROUTES, ModelJobs
from tests.budget_fixtures import budget_scope

PAIR = ('gemini', 'fixture-model')


def ledger():
    return Path(os.environ['XDG_STATE_HOME']) / 'jarvis/budget.sqlite'


def test_missing_policy_is_read_only_and_hides_arguments():
    with budget_scope() as path:
        with pytest.raises(PermissionError) as denied:
            budget.reserve('gemini', 'private-input')
        report = budget.status()
        assert not report['configured'] and report['error'] and report['routes'] == []
        assert 'private-input' not in str(denied.value) + json.dumps(report)
        assert not path.exists() and not ledger().exists()


@pytest.mark.parametrize('change', [
    {'provider': 'unregistered'}, {'provider': []}, {'model': '*'}, {'model': ' model'},
    {'verified_free': 1}, {'verified_free': False}, {'paid_overage': 0}, {'paid_overage': True},
    {'daily_calls': 0}, {'daily_calls': True}, {'daily_calls': 1.5}, {'daily_calls': 1_000_001},
    {'api_key': 'private-input'}, {'model': 'sk-' + 'x' * 40},
])
def test_invalid_policy_denies_even_otherwise_valid_route(change):
    with budget_scope(PAIR, ('nim', 'vendor/model')) as path:
        data = json.loads(path.read_text())
        data['routes'][1].update(change)
        path.write_text(json.dumps(data))
        with pytest.raises(PermissionError):
            budget.reserve(*PAIR)
        report = budget.status()
        assert report['routes'] == [] and 'private-input' not in json.dumps(report)
        assert not ledger().exists()


@pytest.mark.parametrize('problem', ['public', 'symlink', 'malformed', 'duplicate', 'duplicate_field', 'missing_flag'])
def test_untrusted_or_ambiguous_policy_denied(problem):
    with budget_scope(PAIR) as path:
        if problem == 'public':
            path.chmod(0o644)
        elif problem == 'symlink':
            path.symlink_to(path.rename(path.with_suffix('.other')))
        elif problem == 'malformed':
            path.write_text('[')
        elif problem == 'duplicate_field':
            path.write_text(path.read_text().replace('"routes":', '"routes": [], "routes":'))
        else:
            data = json.loads(path.read_text())
            if problem == 'duplicate':
                data['routes'] *= 2
            else:
                del data['routes'][0]['paid_overage']
            path.write_text(json.dumps(data))
        with pytest.raises(PermissionError):
            budget.reserve(*PAIR)
        assert not ledger().exists()


def test_atomic_daily_limit_and_persisted_state():
    def attempt(_):
        try:
            budget.reserve(*PAIR)
        except PermissionError:
            return False
        return True

    with budget_scope(PAIR, ('gemini-live', PAIR[1]), ('agent-codex', 'vendor/model:free'), cap=7):
        with patch.object(budget, '_day', return_value='2030-01-01'):
            assert budget.status()['routes'][0]['remaining'] == 7 and not ledger().exists()
            with ThreadPoolExecutor(max_workers=8) as pool:
                assert sum(pool.map(attempt, range(24))) == 7
            assert ledger().stat().st_mode & 0o077 == 0
            with pytest.raises(PermissionError):
                budget.reserve(*PAIR)
            with pytest.raises(PermissionError):
                budget.reserve('gemini', PAIR[1].upper())
            budget.reserve('gemini-live', PAIR[1])
            budget.reserve('agent-codex', 'vendor/model:free')
            report = budget.status()
            assert report['limit_inr'] == report['estimated_cost_inr'] == 0
            assert [(r['used'], r['remaining']) for r in report['routes']] == [(7, 0), (1, 6), (1, 6)]
        with patch.object(budget, '_day', return_value='2030-01-02'):
            budget.reserve(*PAIR)
            assert budget.status()['routes'][0]['used'] == 1
        with patch.object(budget, '_day', return_value='2030-01-01'), pytest.raises(PermissionError):
            budget.reserve(*PAIR)


@pytest.mark.parametrize('corruption', [b'', b'not a database'])
def test_damaged_ledger_never_resets_a_spent_allowance(corruption):
    with budget_scope(PAIR, cap=1):
        budget.reserve(*PAIR)
        ledger().write_bytes(corruption)
        with pytest.raises(PermissionError):
            budget.reserve(*PAIR)
        assert budget.status()['error'] and ledger().read_bytes() == corruption


@pytest.mark.asyncio
async def test_jobs_reserve_before_dispatch_and_do_not_retry_failed_attempts():
    events = asyncio.Queue()
    model = ROUTES['fast'][0]
    with budget_scope(('gemini', model), ('gemini', 'gemini-3.1-flash-lite'), cap=1), \
            patch('google.genai.Client') as client:
        generate = AsyncMock(side_effect=TimeoutError())
        client.return_value.aio.__aenter__.return_value.models.generate_content = generate
        for key in ('first', 'different'):
            jobs = ModelJobs([key], events)
            jobs.start('question', 'fast')
            event = await asyncio.wait_for(events.get(), timeout=3)
            await jobs.close()
            assert event['status'] == 'failed'
            assert event['error'] == ('TimeoutError' if key == 'first' else 'PermissionError')
        client.assert_called_once()
        assert client.call_args.kwargs['http_options']['retry_options'] == {'attempts': 1}
        generate.assert_awaited_once()
        assert [r['used'] for r in budget.status()['routes']] == [1, 0]


@pytest.mark.parametrize('provider, key_name', [
    ('openai', 'OPENAI_API_KEY'), ('nim', 'NVIDIA_NIM_API_KEY'), ('gemini', 'GEMINI_API_KEY'),
])
def test_planner_reserves_each_tool_round(monkeypatch, provider, key_name):
    config = Config(provider=provider, planner_model='fixture', gemini_planner_model='fixture')
    executor = Mock(pending=False)
    executor.call.return_value = Result(True, 'local result')
    monkeypatch.setenv(key_name, 'fixture-value')
    monkeypatch.setattr(planner, '_system_prompt', lambda _: '')
    message = {'tool_calls': [{'id': 'one', 'function': {'name': 'system_query', 'arguments': '{}'}}]}
    post = Mock(return_value=httpx.Response(200, json={'choices': [{'message': message}]}))
    monkeypatch.setattr(planner.httpx, 'post', post)
    with budget_scope((provider, 'fixture'), cap=1):
        turn = planner.Planner(config, executor).think('Explain the weather')
        assert 'limit reached' in turn.error and 'action status' in turn.reply
        post.assert_called_once()
        assert post.call_args.kwargs['follow_redirects'] is False
        executor.call.assert_called_once()


def test_planner_rejects_mismatched_endpoint_before_spending(monkeypatch):
    config = Config(base_url='https://other.example/v1')
    monkeypatch.setenv(config.api_key_env, 'fixture-value')
    with budget_scope(('openai', config.planner_model)), patch.object(planner.httpx, 'post') as post:
        turn = planner.Planner(config, Mock()).think('Explain the weather')
        assert 'endpoint' in turn.error
        post.assert_not_called()
        assert not ledger().exists()


@pytest.mark.asyncio
async def test_text_approval_does_not_authorize_any_search_transport(monkeypatch):
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.setenv('BRAVE_SEARCH_API_KEY', 'fixture-value')
    grounding.clear_cooldowns()
    with budget_scope(('gemini', search.GROUNDING_MODEL)), patch('google.genai.Client') as google, \
            patch('httpx.AsyncClient') as http:
        result = await grounding.background_google_grounding('history of stars', api_key='first')
        assert not result['ok'] and not result['sources']
        for call in (search.brave_search('query', api_key='second'), search.wikipedia_search('query')):
            with pytest.raises(search.SearchBudgetError):
                await call
        google.assert_not_called()
        http.assert_not_called()
        assert not ledger().exists()


@pytest.mark.asyncio
async def test_search_denial_is_shared_between_entrypoints_and_keys():
    with budget_scope(('brave', 'search'), cap=1), patch.object(search, '_get_json', new_callable=AsyncMock) as get, \
            patch.object(grounding, '_get_json', new_callable=AsyncMock) as fallback:
        get.side_effect = search.SearchProviderError('provider failed')
        with pytest.raises(search.SearchProviderError, match='provider failed'):
            await search.brave_search('query', api_key='first')
        with pytest.raises(search.SearchBudgetError):
            await grounding.brave_search('query', api_key='second')
        get.assert_awaited_once()
        fallback.assert_not_awaited()
        assert budget.status()['routes'][0]['remaining'] == 0


@pytest.mark.asyncio
async def test_grounding_quota_survives_account_and_cooldown_changes():
    with budget_scope(('gemini-grounding', search.GROUNDING_MODEL), cap=1), patch('google.genai.Client') as client:
        generate = AsyncMock(side_effect=TimeoutError())
        client.return_value.aio.__aenter__.return_value.models.generate_content = generate
        with pytest.raises(search.SearchProviderError, match='timed out'):
            await search.gemini_search('query', ['first', 'second'], {}, time.monotonic() + 5)
        with pytest.raises(search.SearchBudgetError):
            await search.gemini_search('query', ['second'], {}, time.monotonic() + 5)
        generate.assert_awaited_once()
