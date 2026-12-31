"""Deterministic retry decisions for voice-session recovery.

Fixes from 30 Oct 2026 audit:
- Fix 1: 429 enforces minimum 60s delay.
- Fix 2: Setup timeouts retain resume handle; fresh after 2 consecutive failures
  with non-zero backoff.
- Fix 3: 400 on resumed session = resume rejection (fresh, delay=0 within budget);
  400 without resume = fatal.
- Bounded transient recovery: sustained outages beyond retry_budget transition
  to degraded/offline probing at a capped slow interval instead of looping at
  fast backoff indefinitely.
"""
import math
import os
import random
import re
from dataclasses import dataclass
from typing import ClassVar

from kernel.env import is_placeholder


def live_api_keys(primary, environ=None):
    environ = os.environ if environ is None else environ
    numbered = sorted(
        (name for name in environ if re.fullmatch(r'GEMINI_API_KEY_[0-9]+', name)),
        key=lambda name: int(name.rsplit('_', 1)[1]),
    )
    candidates = [primary, environ.get('GEMINI_API_KEY'),
                  environ.get('GOOGLE_API_KEY'), *(environ[name] for name in numbered)]
    return tuple(dict.fromkeys(key.strip() for key in candidates if not is_placeholder(key)))


@dataclass(frozen=True)
class RecoveryDecision:
    delay: float
    fresh_session: bool
    fatal: bool
    code: int | None
    degraded: bool = False


class ConnectionRecovery:
    """Choose whether to retry, resume, probe offline, or start a fresh session."""

    _TRANSIENT_CODES: ClassVar[set[int]] = {1006, 1008, 429, 500, 502, 503, 504}
    _FATAL_CODES: ClassVar[set[int]] = {400, 401, 403, 404}
    _MAX_BACKOFF_DELAY: ClassVar[float] = 300.0

    def __init__(
        self,
        retry_budget: int = 5,
        *,
        max_delay: float = 30.0,
        offline_probe_delay: float = 60.0,
        jitter_ratio: float = 0.0,
    ):
        self.retry_budget = max(0, int(retry_budget))
        self.max_delay = max(1.0, min(self._MAX_BACKOFF_DELAY, float(max_delay)))
        self.offline_probe_delay = max(
            self.max_delay,
            min(self._MAX_BACKOFF_DELAY, float(offline_probe_delay)),
        )
        self.jitter_ratio = max(0.0, min(0.5, float(jitter_ratio)))
        self._failures = 0
        self._failed_resume_attempts = 0

    @property
    def degraded(self) -> bool:
        return self._failures > self.retry_budget

    @staticmethod
    def _retry_after_seconds(error) -> float | None:
        raw = None
        try:
            raw = getattr(error, 'retry_after', None)
        except (AttributeError, RuntimeError, ValueError, TypeError):
            raw = None
        if raw is None:
            try:
                headers = getattr(error, 'headers', None)
                if headers is not None and hasattr(headers, 'get'):
                    raw = headers.get('Retry-After')
                    if raw is None:
                        raw = headers.get('retry-after')
            except (AttributeError, RuntimeError, ValueError, TypeError):
                raw = None
        if raw is None or isinstance(raw, bool):
            return None
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(value) or value < 0:
            return None
        return min(ConnectionRecovery._MAX_BACKOFF_DELAY, value)

    def _next_delay(self, floor: float = 0.0, retry_after: float | None = None) -> tuple[float, bool]:
        degraded = self._failures > self.retry_budget
        if degraded:
            delay = self.offline_probe_delay
        else:
            delay = min(self.max_delay, float(2 ** min(self._failures - 1, 5)))
        min_delay = max(floor, retry_after or 0.0)
        delay = max(min_delay, delay)
        delay = min(self._MAX_BACKOFF_DELAY, delay)
        if self.jitter_ratio > 0 and delay > 0:
            low = max(min_delay, delay * (1.0 - self.jitter_ratio))
            high = min(self._MAX_BACKOFF_DELAY, delay * (1.0 + self.jitter_ratio))
            delay = random.uniform(low, high)
        return delay, degraded

    @staticmethod
    def _error_code(error) -> int | None:
        for attr in ('code', 'status_code'):
            try:
                value = getattr(error, attr, None)
            except (AttributeError, RuntimeError, ValueError, TypeError):
                value = None
            if isinstance(value, int) and not isinstance(value, bool):
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
        msg = str(error)
        m = re.search(r'\b(?:code\s*=\s*|status(?:\s*code)?\s*[:=]\s*|HTTP\s+)?(100[0-9]|429|50[0-4]|40[0-4])\b', msg)
        if m:
            return int(m.group(1))
        return None

    @staticmethod
    def _is_transient(error, code: int | None) -> bool:
        return (isinstance(error, (ConnectionError, TimeoutError, OSError, BufferError))
                or code in ConnectionRecovery._TRANSIENT_CODES
                or type(error).__name__ in ('APIError', 'ConnectionClosedError', 'ConnectionClosed'))

    def decide(
        self,
        error,
        attempted_resume=None,
        session_opened: bool = False,
        session_seconds: float = 0.0,
    ) -> RecoveryDecision:
        code = self._error_code(error)
        retry_after = self._retry_after_seconds(error)
        err_msg = str(error).lower()
        is_already_connected = ("already connected" in err_msg or "existing client" in err_msg)
        if is_already_connected and code is None:
            code = 1008

        if session_opened:
            self._failed_resume_attempts = 0
            if session_seconds >= 60.0:
                self._failures = 0

        resuming = bool(attempted_resume)
        if not resuming:
            self._failed_resume_attempts = 0

        # Fix 1008 / "session is already connected to an existing client":
        # Google's server takes several seconds to clear the previous socket connection.
        # Reconnection attempts < 6s fail in a loop. Enforce minimum 6s backoff and reset to fresh session.
        if code == 1008 or (is_already_connected and code != 429):
            self._failed_resume_attempts = 0
            self._failures += 1
            delay, degraded = self._next_delay(floor=6.0, retry_after=retry_after)
            return RecoveryDecision(delay, True, False, 1008, degraded=degraded)

        # Fix 3: 400 on a resumed session = resume rejection → fresh.
        # Bound repeated rejections past retry_budget so they transition to offline probing.
        if resuming and code == 400:
            self._failed_resume_attempts = 0
            self._failures += 1
            if self._failures > self.retry_budget:
                delay, degraded = self._next_delay(retry_after=retry_after)
                return RecoveryDecision(delay, True, False, code, degraded=degraded)
            delay = 0.0 if retry_after is None else min(self._MAX_BACKOFF_DELAY, retry_after)
            return RecoveryDecision(delay, True, False, code, degraded=False)

        transient = self._is_transient(error, code)

        # Fix 2: Setup timeouts retain resume; fresh after 2 consecutive failures
        # with non-zero exponential backoff (and degraded probing once budget is spent).
        if resuming and not session_opened and transient:
            self._failed_resume_attempts += 1
            if self._failed_resume_attempts >= 2:
                self._failed_resume_attempts = 0
                self._failures += 1
                floor = 60.0 if code == 429 else 0.0
                delay, degraded = self._next_delay(floor=floor, retry_after=retry_after)
                return RecoveryDecision(delay, True, False, code, degraded=degraded)

        # Fix 3: 400 without resume is fatal.
        if code in self._FATAL_CODES:
            return RecoveryDecision(0.0, False, True, code, degraded=False)

        if isinstance(error, BufferError) and code != 429:
            self._failures += 1
            delay, degraded = self._next_delay(retry_after=retry_after)
            return RecoveryDecision(delay, True, False, code, degraded=degraded)

        if transient:
            self._failures += 1
            # Fix 1: 429 enforces minimum 60s delay.
            floor = 60.0 if code == 429 else 0.0
            delay, degraded = self._next_delay(floor=floor, retry_after=retry_after)
            return RecoveryDecision(delay, False, False, code, degraded=degraded)

        self._failures += 1
        if self._failures > self.retry_budget:
            return RecoveryDecision(0.0, False, True, code, degraded=False)
        delay, degraded = self._next_delay(retry_after=retry_after)
        return RecoveryDecision(delay, False, False, code, degraded=degraded)
