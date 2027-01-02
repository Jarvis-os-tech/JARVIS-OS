"""Background search grounding using Google Gemini Search Grounding."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import time
from html import unescape
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx

from connectors import internet_search as web_search

log = logging.getLogger(__name__)

SearchProviderError = web_search.SearchProviderError
SearchBudgetError = web_search.SearchBudgetError
_search_key_cooldown: dict = {}


def get_key_cooldown(key: str) -> float:
    return _search_key_cooldown.get(key, 0.0)


def set_key_cooldown(key: str, cooldown_seconds: float = 300.0) -> None:
    _search_key_cooldown[key] = time.monotonic() + cooldown_seconds


def clear_cooldowns() -> None:
    _search_key_cooldown.clear()


def _public_url(value: object) -> bool:
    if not isinstance(value, str) or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
    except ValueError:
        return False
    if parsed.scheme not in ("https", "http") or not hostname or parsed.username:
        return False
    host = hostname.rstrip(".").casefold()
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return True
    return address.is_global


def _clean_text(text: str, max_chars: int = 4000) -> str:
    cleaned = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()
    return cleaned[:max_chars]


async def _get_json(url: str, *, headers: dict[str, str], timeout: float = 9.0) -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        # Prevent unmocked network calls during tests
        raise SearchProviderError("unmocked network call prohibited during test", retryable=False)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client, client.stream("GET", url, headers=headers) as response:
            status = response.status_code
            if status == 429:
                raise SearchProviderError("search provider quota is exhausted")
            if status in (401, 403):
                raise SearchProviderError("search provider credentials were rejected", retryable=False)
            if status >= 400:
                raise SearchProviderError("search provider is unavailable")
            payload = bytearray()
            async for chunk in response.aiter_bytes():
                payload.extend(chunk)
                if len(payload) > 1_000_000:
                    raise SearchProviderError("search provider returned too much data")
    except httpx.TimeoutException:
        raise SearchProviderError("search provider timed out or is unreachable") from None
    except httpx.RequestError:
        raise SearchProviderError("search provider timed out or is unreachable") from None
    try:
        data = json.loads(payload.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError):
        raise SearchProviderError("search provider returned invalid data") from None
    if not isinstance(data, dict):
        raise SearchProviderError("search provider returned invalid data")
    return data


def brave_available(api_key: str | None = None) -> bool:
    key = api_key or os.environ.get("BRAVE_SEARCH_API_KEY")
    return bool(key)


async def brave_search(query: str, *, api_key: str | None = None) -> dict[str, Any]:
    """Search using Brave's Web Search API."""
    key = api_key or os.environ.get("BRAVE_SEARCH_API_KEY")
    if not key:
        raise SearchProviderError("Brave Search API key is not configured", retryable=False)
    await web_search.reserve_search("brave")
    url = "https://api.search.brave.com/res/v1/web/search?" + urlencode({"q": query, "count": 5})
    try:
        data = await asyncio.wait_for(
            _get_json(url, headers={"Accept": "application/json", "X-Subscription-Token": key}),
            timeout=11.0,
        )
    except TimeoutError:
        raise SearchProviderError("Brave Search timed out") from None
    results = []
    seen = set()
    for item in (data.get("web") or {}).get("results") or []:
        if not isinstance(item, dict) or not _public_url(item.get("url")):
            continue
        url_val = item["url"]
        if url_val in seen:
            continue
        seen.add(url_val)
        results.append({
            "title": _clean_text(str(item.get("title") or url_val), 200),
            "url": url_val,
            "snippet": _clean_text(str(item.get("description") or ""), 500),
        })
        if len(results) == 5:
            break
    if not results:
        raise SearchProviderError("Brave Search returned no usable results")
    return {
        "ok": True,
        "answer": f"Search results for: {query[:200]}",
        "sources": results,
        "search_queries": [query],
        "provider": "Brave Search",
        "model": "brave",
    }


def encyclopedia_eligible(query: str) -> bool:
    """Wikipedia is useful for stable background, never for live/current facts."""
    return web_search.encyclopedia_eligible(query)


async def wikipedia_search(query: str) -> dict[str, Any]:
    """Search Wikimedia's public REST API for stable encyclopedic background."""
    if not encyclopedia_eligible(query):
        raise SearchProviderError("Wikipedia cannot verify current information", retryable=False)
    await web_search.reserve_search("wikipedia")
    url = "https://en.wikipedia.org/w/rest.php/v1/search/page?" + urlencode({"q": query, "limit": 5})
    try:
        data = await asyncio.wait_for(
            _get_json(
                url,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "JARVIS-OS/1.0 (local voice assistant)",
                },
            ),
            timeout=11.0,
        )
    except TimeoutError:
        raise SearchProviderError("Wikipedia search timed out") from None
    results = []
    snippets = []
    for page in data.get("pages") or []:
        if not isinstance(page, dict) or not isinstance(page.get("key"), str):
            continue
        title = _clean_text(str(page.get("title") or page["key"]), 200)
        desc = _clean_text(str(page.get("description") or page.get("excerpt") or ""), 500)
        link = "https://en.wikipedia.org/wiki/" + quote(page["key"], safe="")
        if desc:
            snippets.append(f"{title}: {desc}")
        else:
            snippets.append(title)
        results.append({"title": title, "url": link, "snippet": desc})
        if len(results) == 5:
            break
    if not results:
        raise SearchProviderError("Wikipedia returned no relevant pages")
    answer = "\n\n".join(snippets) if snippets else f"Encyclopedia background for: {query[:200]}"
    return {
        "ok": True,
        "answer": answer,
        "sources": results,
        "search_queries": [query],
        "provider": "Wikipedia",
        "model": "wikipedia",
    }




async def fallback_background_search(
    query: str, error: str = "", *, deadline: float | None = None,
) -> dict[str, Any]:
    """Try public providers under a single deadline without reusing old answers."""
    if deadline is None:
        deadline = time.monotonic() + 12
    providers: list[tuple[str, Any]] = []
    if brave_available():
        providers.append(('brave', brave_search))
    providers.extend([('duckduckgo', web_search.duckduckgo_lite_search),
                      ('bing', web_search.bing_search)])
    if encyclopedia_eligible(query):
        providers.append(('wikipedia', wikipedia_search))
    budget_reason = None
    for index, (name, provider) in enumerate(providers):
        remaining = deadline - time.monotonic()
        try:
            result = await web_search.run_provider(
                provider, query, _search_key_cooldown,
                time.monotonic() + max(0, remaining) / (len(providers) - index), name=name)
            return {**result, 'ok': True, 'search_queries': [query]}
        except SearchBudgetError as exc:
            budget_reason = exc.reason
        except SearchProviderError as exc:
            log.warning("%s fallback unavailable: %s", name, exc)

    failure = web_search.budget_failure('auto', budget_reason) if budget_reason else "Background grounding temporarily unavailable."
    note = "Google search quota cooling down" if ("429" in error or "RESOURCE_EXHAUSTED" in error) else (error[:100] if error else "")
    return {
        "ok": False,
        "answer": failure,
        "sources": [],
        "search_queries": [query],
        "provider": "None",
        "model": "none",
        "note": note,
    }


async def background_google_grounding(
    query: str,
    *,
    api_key: str | None = None,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """Execute background grounding using Google Search via Gemini API, with fallbacks.

    Returns a structured dictionary with 'ok', 'answer', 'sources', 'provider', and 'model'.
    Falls back to Brave Search or Wikipedia REST API if the API key is exhausted or unavailable.
    """
    configured_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    keys = [configured_key] if isinstance(configured_key, str) else list(configured_key or [])
    if not keys:
        for name in ('GEMINI_API_KEY_1', 'GEMINI_API_KEY_4', 'GEMINI_API_KEY_3', 'GEMINI_API_KEY_5'):
            key = os.environ.get(name)
            if key:
                keys.append(key)
                break
    error = "No GEMINI_API_KEY configured"
    deadline = time.monotonic() + timeout
    try:
        async with asyncio.timeout(timeout):
            if keys:
                try:
                    result = await web_search.gemini_search(
                        query, keys, _search_key_cooldown, time.monotonic() + timeout / 2)
                    return {**result, 'ok': True}
                except SearchProviderError as exc:
                    error = str(exc)
            return await fallback_background_search(query, error=error, deadline=deadline)
    except TimeoutError:
        return {'ok': False, 'answer': 'Background grounding timed out.',
                'sources': [], 'search_queries': [query], 'provider': 'None', 'model': 'none'}


async def selected_search(query: str, engine: str) -> dict[str, Any]:
    """An explicit engine never sends the query to another provider."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    try:
        result = await web_search.selected_search(query, engine, [key] if key else [], _search_key_cooldown)
        return {**result, 'ok': True}
    except SearchBudgetError as error:
        return {'ok': False, 'answer': web_search.budget_failure(error.provider, error.reason), 'sources': []}
    except SearchProviderError as error:
        return {'ok': False, 'answer': str(error), 'sources': []}


def format_grounding_result(res: dict[str, Any]) -> str:
    """Format structured grounding result as a clean text response for tools."""
    lines = [res.get("answer", "")]
    sources = res.get("sources", [])
    if sources:
        lines.append("\nSources:")
        for s in sources:
            lines.append(f"- {s.get('title', 'Link')}: {s.get('url', '')}")
    if res.get("note"):
        lines.append(f"\n[{res['note']}]")
    return "\n".join(lines).strip()
