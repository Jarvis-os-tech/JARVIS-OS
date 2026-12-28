"""Offline regressions for bounded, source-backed search and caller failures."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

import skills.skills as desktop_module
from connectors import internet_search as search
from control import grounding
from control.config import Config
from control.skills import ControlSkills
from skills import DesktopSkills, SkillError
from tests.budget_fixtures import budget_scope

SOURCE = {'answer': 'Fresh report', 'sources': [
    {'title': 'Official report', 'url': 'https://example.org/report'}],
    'provider': 'Bing Search'}


class StatusError(Exception):
    def __init__(self, code):
        self.code = code


@pytest.fixture
def providers(monkeypatch):
    grounding.clear_cooldowns()
    monkeypatch.setattr(search.credentials, 'get', lambda name: '')
    monkeypatch.setattr(search, 'brave_available', lambda: False)
    monkeypatch.setattr(grounding, 'brave_available', lambda: False)
    for name in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'GEMINI_API_KEY_1',
                 'GEMINI_API_KEY_4', 'GEMINI_API_KEY_3', 'GEMINI_API_KEY_5'):
        monkeypatch.delenv(name, raising=False)
    ddg = AsyncMock(side_effect=search.SearchProviderError('CAPTCHA challenge', retryable=False))
    bing = AsyncMock(return_value=SOURCE)
    wiki = AsyncMock(side_effect=AssertionError('current searches must not use Wikipedia'))
    monkeypatch.setattr(search, 'duckduckgo_lite_search', ddg)
    monkeypatch.setattr(search, 'bing_search', bing)
    monkeypatch.setattr(search, 'wikipedia_search', wiki)
    monkeypatch.setattr(grounding, 'wikipedia_search', wiki)
    with budget_scope(('gemini-grounding', search.GROUNDING_MODEL)):
        yield ddg, bing, wiki
    grounding.clear_cooldowns()


def mock_google(monkeypatch, generate):
    client = MagicMock()
    client.models.generate_content = generate
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=client)
    context.__aexit__ = AsyncMock(return_value=None)
    monkeypatch.setattr('google.genai.Client', MagicMock(return_value=SimpleNamespace(aio=context)))


@pytest.mark.asyncio
@pytest.mark.parametrize('api', ['desktop', 'control'])
async def test_quota_does_not_retry_another_model_before_live_fallback(monkeypatch, providers, api):
    ddg, bing, wiki = providers
    attempts = []

    async def generate(**kwargs):
        attempts.append(kwargs['model'])
        raise StatusError(429 if kwargs['model'].startswith('gemini-3.') else 404)

    mock_google(monkeypatch, generate)
    desktop = DesktopSkills(api_key='key')

    async def request(query):
        if api == 'desktop':
            return await desktop.execute('internet_search', {'query': query})
        return await grounding.background_google_grounding(query, api_key='key')

    first = await request('current report')
    second = await request('latest report')
    assert first['sources'] == SOURCE['sources']
    assert second['provider'] == 'Bing Search'
    assert attempts == [search.GROUNDING_MODEL]
    ddg.assert_awaited_once()
    assert bing.await_count == 2
    wiki.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('api', ['desktop', 'control'])
async def test_failure_after_success_never_returns_previous_answer(monkeypatch, providers, api):
    ddg, bing, _ = providers
    desktop = DesktopSkills()

    async def request():
        if api == 'desktop':
            return await desktop.execute('internet_search', {'query': 'current report'})
        return await grounding.background_google_grounding('current report')

    assert (await request())['answer'] == 'Fresh report'
    bing.side_effect = search.SearchProviderError('unavailable')
    if api == 'desktop':
        with pytest.raises(SkillError):
            await request()
        with pytest.raises(SkillError):
            await request()
    else:
        for _ in range(2):
            result = await request()
            assert result['ok'] is False
            assert result['sources'] == []
            assert 'Fresh report' not in result['answer']
    assert bing.await_count == 2  # Success, failure, then cooldown (no stale result).
    ddg.assert_awaited_once()


@pytest.mark.asyncio
async def test_missing_model_cooldown_expires_without_caching_answers(monkeypatch, providers):
    clock = [0.0]
    monkeypatch.setattr(search, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    result = SimpleNamespace(text='Verified', candidates=[SimpleNamespace(
        grounding_metadata=SimpleNamespace(grounding_chunks=[SimpleNamespace(
            web=SimpleNamespace(title='Source', uri='https://example.org/fact'))]))])
    generate = AsyncMock(side_effect=[StatusError(404), result])
    mock_google(monkeypatch, generate)
    state = {}
    with pytest.raises(search.SearchProviderError, match='unavailable'):
        await search.gemini_search('current fact', ['key'], state, 10)
    clock[0] = 1
    with pytest.raises(search.SearchProviderError, match='cooling down'):
        await search.gemini_search('another current fact', ['key'], state, 10)
    clock[0] = 3601
    fresh = await search.gemini_search('new fact', ['key'], state, 3610)
    assert fresh['answer'] == 'Verified'
    assert [call.kwargs['model'] for call in generate.await_args_list] == [search.GROUNDING_MODEL] * 2


@pytest.mark.asyncio
@pytest.mark.parametrize('api,budget', [('desktop', 30), ('control', 12)])
async def test_request_deadline_includes_all_provider_attempts(monkeypatch, providers, api, budget):
    clock = [0.0]
    fake_time = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr(search, 'time', fake_time)
    monkeypatch.setattr(grounding, 'time', fake_time)
    monkeypatch.setattr(desktop_module, 'time', fake_time)
    wait_for = asyncio.wait_for
    timeouts = []

    async def timeout_request(coro, *, timeout):
        timeouts.append(timeout)
        clock[0] += timeout
        return await wait_for(coro, timeout=0)

    mock_google(monkeypatch, AsyncMock())
    monkeypatch.setattr(asyncio, 'wait_for', timeout_request)
    if api == 'desktop':
        with pytest.raises(SkillError):
            await DesktopSkills(api_key='key')._adapter_internet_search('current report')
    else:
        result = await grounding.background_google_grounding('current report', api_key='key')
        assert result['ok'] is False
    assert len(timeouts) == 3  # Google, DDG and Bing all get a bounded opportunity.
    assert sum(timeouts) <= budget


@pytest.mark.asyncio
async def test_unbacked_or_private_grounding_is_not_success(monkeypatch, providers):
    result = SimpleNamespace(text='Unsupported claim', candidates=[SimpleNamespace(
        grounding_metadata=SimpleNamespace(grounding_chunks=[SimpleNamespace(
            web=SimpleNamespace(title='Private', uri='http://127.0.0.1/fact'))]))])
    mock_google(monkeypatch, AsyncMock(return_value=result))
    output = await grounding.background_google_grounding('current report', api_key='key')
    assert output['answer'] == 'Fresh report'
    assert output['sources'] == SOURCE['sources']


@pytest.mark.asyncio
async def test_ddg_202_preserves_nonretryable_challenge(monkeypatch):
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    client_type = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(202, text='challenge'))
    monkeypatch.setattr(search.httpx, 'AsyncClient', lambda **kwargs: client_type(transport=transport, **kwargs))
    with budget_scope(('duckduckgo', 'search')), pytest.raises(search.SearchProviderError) as error:
        await search.duckduckgo_lite_search('current report')
    assert error.value.retryable is False
    assert 'CAPTCHA' in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize('args', [{'query': 'current report'},
                                 {'query': 'current report', 'background': True}])
async def test_control_skill_failure_is_one_background_attempt(monkeypatch, args):
    client = ControlSkills(Config())
    search_call = AsyncMock(return_value={'ok': False, 'answer': 'Unavailable', 'sources': []})
    monkeypatch.setattr(grounding, 'background_google_grounding', search_call)
    browser = MagicMock(side_effect=AssertionError('must not open a browser'))
    monkeypatch.setattr(client.executor, '_open_web_window', browser)
    try:
        output = await client.execute('web_search', args)
    finally:
        await client.close()
    assert output.startswith('ERROR:')
    assert 'Unavailable' in output
    search_call.assert_awaited_once_with('current report')
    browser.assert_not_called()


@pytest.mark.asyncio
async def test_bing_pairs_results_and_decodes_public_redirects(monkeypatch):
    import base64

    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    target = 'https://example.org/current-report'
    encoded = base64.urlsafe_b64encode(target.encode()).decode().rstrip('=')
    private = base64.urlsafe_b64encode(b'http://127.0.0.1/private').decode().rstrip('=')
    html = (
        '<li class=\"b_algo\"><h2><a href=\"https://example.org/no-snippet\">First</a></h2></li>'
        f'<li class=\"b_algo\"><h2><a href=\"/ck/a?!&amp;u=a1{encoded}\">Second</a></h2>'
        '<div class=\"b_caption\"><p>Second summary</p></div></li>'
        f'<li class=\"b_algo\"><h2><a href=\"/ck/a?!&amp;u=a1{private}\">Private</a></h2></li>'
    )
    client_type = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=html))
    monkeypatch.setattr(search.httpx, 'AsyncClient', lambda **kwargs: client_type(transport=transport, **kwargs))
    with budget_scope(('bing', 'search')):
        result = await search.bing_search('current report')
    assert result['sources'] == [
        {'title': 'First', 'url': 'https://example.org/no-snippet', 'snippet': ''},
        {'title': 'Second', 'url': target, 'snippet': 'Second summary'}]


@pytest.mark.parametrize('query', ['who won last night', 'events this week',
                                 'next month schedule', 'breaking updates'])
def test_relative_current_requests_do_not_use_encyclopedia(query):
    assert not search.encyclopedia_eligible(query)
    assert not grounding.encyclopedia_eligible(query)
