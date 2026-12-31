"""Background Groq reasoning provider with WHEN_IDLE support and 429 cooldowns."""
from __future__ import annotations

import asyncio
import math
import os
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic

import httpx

from kernel.env import is_placeholder

REASON_TOOL_DECLARATION = {
    'name': 'reason',
    'behavior': 'NON_BLOCKING',
    'description': 'Work out one complex question in the background. A new call replaces the previous one.',
    'parameters': {
        'type': 'OBJECT',
        'required': ['question'],
        'properties': {
            'question': {
                'type': 'STRING',
                'description': 'Self-contained question, at most 2048 characters.',
            },
        },
    },
}


def groq_api_keys(primary: str | None = None, environ=None) -> tuple[str, ...]:
    """Return deduplicated, non-placeholder Groq API keys in priority order."""
    env = os.environ if environ is None else environ
    numbered = sorted(
        (name for name in env if re.fullmatch(r'GROQ_API_KEY_[0-9]+', name)),
        key=lambda name: int(name.rsplit('_', 1)[1]),
    )
    candidates = [primary, env.get('GROQ_API_KEY'), *(env[name] for name in numbered)]
    return tuple(dict.fromkeys(key.strip() for key in candidates if key is not None and not is_placeholder(key)))


def retry_delay(header: str | None) -> float:
    """Parse HTTP Retry-After seconds or date header, clamped to [1, 300] seconds."""
    if not header:
        return 60.0
    text = header.strip()
    try:
        delay = float(text)
    except ValueError:
        try:
            target = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return 60.0
        if target.tzinfo is None:
            target = target.replace(tzinfo=UTC)
        delay = (target - datetime.now(UTC)).total_seconds()
    if not math.isfinite(delay):
        return 60.0
    return min(300.0, max(1.0, delay))


class GroqReasoner:
    """Asynchronous background reasoner backed by Groq with per-key 429 cooldowns."""

    def __init__(self, keys: tuple[str, ...] | list[str], client: httpx.AsyncClient | None = None,
                 context_provider=None):
        self._keys = tuple(k for k in keys if not is_placeholder(k))
        self.ready: dict[str, float] = dict.fromkeys(self._keys, 0.0)
        self._client = client
        self._owns_client = client is None
        self._context_provider = context_provider
        self.calls = 0
        self.rate_limits = 0
        self.errors = 0

    @property
    def available(self) -> bool:
        return bool(self.ready) and not self.unauthorized

    @property
    def retry_at(self) -> float:
        if not self.ready:
            return math.inf
        return min(self.ready.values())

    @property
    def unauthorized(self) -> bool:
        return self.retry_at == math.inf

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=20, trust_env=False)
        return self._client

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _resolve_context(self, memory_context: str | None = None) -> str:
        if isinstance(memory_context, str) and memory_context.strip():
            return memory_context.strip()[:2000]
        if callable(self._context_provider):
            try:
                ctx = self._context_provider()
                if isinstance(ctx, str) and ctx.strip():
                    return ctx.strip()[:2000]
            except Exception:  # noqa: BLE001
                return ''
        return ''

    async def __call__(self, question: str, *, memory_context: str | None = None) -> dict[str, str]:
        if not isinstance(question, str) or not 0 < len(question.strip()) <= 2048:
            return {'error': 'Question must be a nonempty string up to 2048 characters.'}
        if not self.ready:
            return {'error': 'Reasoning unavailable'}
        self.calls += 1
        resolved_context = self._resolve_context(memory_context)
        now = monotonic()
        for key, ready_at in self.ready.items():
            if now < ready_at:
                continue
            result = await self._ask(key, question.strip(), memory_context=resolved_context)
            if result is not None:
                return result
        return {'error': 'Reasoning unavailable' if self.unauthorized else 'Reasoning rate limited'}

    async def _ask(self, key: str, question: str, memory_context: str = '') -> dict[str, str] | None:
        from control.budget import reserve
        try:
            await asyncio.to_thread(reserve, 'groq', 'openai/gpt-oss-20b')
        except PermissionError as exc:
            return {'error': str(exc)}
        client = self._http()
        system_prompt = 'Return concise, accurate notes for a spoken answer. No tools.'
        if memory_context:
            system_prompt = f"{system_prompt}\n\nRelevant memory context:\n{memory_context}"
        try:
            async with asyncio.timeout(25):
                reply = await client.post(
                    'https://api.groq.com/openai/v1/chat/completions',
                    headers={'Authorization': 'Bearer ' + key},
                    json={
                        'model': 'openai/gpt-oss-20b',
                        'max_completion_tokens': 2048,
                        'reasoning_effort': 'low',
                        'include_reasoning': False,
                        'messages': [
                            {'role': 'system', 'content': system_prompt},
                            {'role': 'user', 'content': question},
                        ],
                    },
                )
            if reply.status_code in (401, 403):
                self.ready[key] = math.inf
                self.errors += 1
                return None
            if reply.status_code == 429:
                self.ready[key] = monotonic() + retry_delay(reply.headers.get('retry-after'))
                self.rate_limits += 1
                return None
            if reply.status_code in (500, 502, 503, 504):
                self.ready[key] = monotonic() + 10.0
                self.errors += 1
                return None
            reply.raise_for_status()
            answer = reply.json()['choices'][0]['message']['content']
            if isinstance(answer, str) and answer.strip():
                return {'output': answer.strip()[:4096]}
        except (httpx.TransportError, TimeoutError):
            self.ready[key] = monotonic() + 10.0
            self.errors += 1
            return None
        except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
            self.errors += 1
        return {'error': 'Reasoning unavailable'}
