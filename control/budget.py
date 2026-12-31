"""Owner-approved, zero-INR routes. Reserve one attempt before each remote call."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .security import redact_text

_PROVIDERS = {
    'gemini', 'gemini-live', 'gemini-grounding', 'gemini-embedding', 'openai', 'nim',
    'groq', 'groq-transcription', 'brave', 'bing', 'duckduckgo', 'wikipedia',
}
_FIELDS = {'provider', 'model', 'verified_free', 'paid_overage', 'daily_calls'}
_INVALID = 'Zero-INR budget requires a valid private budget.json.'
_UNAVAILABLE = 'Zero-INR usage ledger unavailable.'


def _day() -> str:
    return datetime.now(UTC).date().isoformat()


def _directory(variable: str, default: str) -> Path:
    path = Path(os.environ.get(variable) or Path.home() / default) / 'jarvis'
    if not path.is_absolute():
        raise ValueError
    if path.exists():
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError
    return path


def _private(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError


def _unique_object(items):
    data = dict(items)
    if len(data) != len(items):
        raise ValueError
    return data


def _routes() -> dict[tuple[str, str], int]:
    path = _directory('XDG_CONFIG_HOME', '.config') / 'budget.json'
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        _private(os.fstat(fd))
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
    if not isinstance(data, dict) or data.keys() != {'routes'} or not isinstance(data['routes'], list):
        raise ValueError
    limits = {}
    for route in data['routes']:
        if not isinstance(route, dict) or route.keys() != _FIELDS:
            raise ValueError
        provider, model, cap = route['provider'], route['model'], route['daily_calls']
        if (not isinstance(provider, str)
                or not (provider in _PROVIDERS or re.fullmatch(r'agent-[a-z][a-z0-9_-]{0,63}', provider))
                or not isinstance(model, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,199}', model)
                or redact_text(model) != model or redact_text(provider) != provider
                or route['verified_free'] is not True or route['paid_overage'] is not False
                or type(cap) is not int or not 1 <= cap <= 1_000_000 or (provider, model) in limits):
            raise ValueError
        limits[provider, model] = cap
    return limits


def _ledger(*, create: bool) -> Path | None:
    directory = _directory('XDG_STATE_HOME', '.local/state')
    path = directory / 'budget.sqlite'
    try:
        info = path.lstat()
    except FileNotFoundError:
        if not create:
            return None
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Publish a complete database once. Never recreate a truncated ledger or reset a competing writer.
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            new = Path(temp) / path.name
            new.touch(mode=0o600)
            with closing(sqlite3.connect(new)) as db:
                db.execute('CREATE TABLE usage (provider TEXT, model TEXT, day_utc TEXT, '
                           'calls INTEGER NOT NULL CHECK(calls > 0), PRIMARY KEY(provider, model, day_utc))')
                db.commit()
            try:
                os.link(new, path)
            except FileExistsError:
                pass
        info = path.lstat()
    _private(info)
    return path


def reserve(provider: str, model: str) -> None:
    """Commit one attempt across all keys and processes, or deny before dispatch."""
    try:
        limits = _routes()
    except (OSError, ValueError, RuntimeError):
        raise PermissionError(_INVALID) from None
    if not isinstance(provider, str) or not isinstance(model, str) or (provider, model) not in limits:
        raise PermissionError('Route not approved for zero-INR use.')
    try:
        path = _ledger(create=True)
        assert path is not None
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=1)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute(
                'INSERT INTO usage(provider, model, day_utc, calls) VALUES (?, ?, ?, 1) '
                'ON CONFLICT(provider, model, day_utc) DO UPDATE SET calls = calls + 1 '
                "WHERE typeof(calls) = 'integer' AND calls BETWEEN 1 AND ?",
                (provider, model, _day(), limits[provider, model] - 1),
            ).rowcount
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        raise PermissionError(_UNAVAILABLE) from None
    if changed != 1:
        raise PermissionError('Daily zero-INR call limit reached.')


def status() -> dict:
    """Read current UTC usage without initializing storage or exposing raw configuration."""
    day = _day()
    report: dict[str, Any] = {'day_utc': day, 'limit_inr': 0, 'estimated_cost_inr': 0,
                              'configured': False, 'error': '', 'routes': []}
    try:
        limits = _routes()
    except (OSError, ValueError, RuntimeError):
        return {**report, 'error': _INVALID}
    try:
        path = _ledger(create=False)
        used = {}
        if path is not None:
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
                for provider, model, count in db.execute(
                        'SELECT provider, model, calls FROM usage WHERE day_utc=?', (day,)):
                    if type(count) is not int or count < 1:
                        raise ValueError
                    used[provider, model] = count
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        return {**report, 'error': _UNAVAILABLE}
    for (provider, model), cap in limits.items():
        count = used.get((provider, model), 0)
        report['routes'].append({'provider': provider, 'model': model, 'daily_calls': cap,
                                 'used': count, 'remaining': max(0, cap - count)})
    report['configured'] = bool(limits)
    return report
