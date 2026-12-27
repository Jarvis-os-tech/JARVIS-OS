"""Pure attention rules: quiet hours, cooldown, and bounded dedupe."""
from __future__ import annotations

import math
import re
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo


def _stamp(value: datetime) -> float:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("time must include a UTC offset")
    return value.timestamp()


@dataclass(frozen=True)
class QuietHours:
    start: time
    end: time
    zone: ZoneInfo

    @classmethod
    def parse(cls, value: str, zone: str) -> "QuietHours":
        if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}-\d{2}:\d{2}", value):
            raise ValueError("quiet hours must be HH:MM-HH:MM")
        start, end = map(time.fromisoformat, value.split("-"))
        if start == end:
            raise ValueError("quiet hours must have distinct start and end times")
        return cls(start, end, ZoneInfo(zone))

    def contains(self, instant: datetime) -> bool:
        _stamp(instant)
        current = instant.astimezone(self.zone).time()
        if self.start < self.end:
            return self.start <= current < self.end
        return current >= self.start or current < self.end


def _seconds(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite nonnegative number")
    return float(value)


class AttentionPolicy:
    """In-process notice cooldown and dedupe; durable keys live in SQLite."""

    def __init__(self, *, cooldown_seconds=30, dedupe_seconds=300, max_keys=128):
        self.cooldown_seconds = _seconds(cooldown_seconds, "cooldown_seconds")
        self.dedupe_seconds = _seconds(dedupe_seconds, "dedupe_seconds")
        if type(max_keys) is not int or max_keys < 1:
            raise ValueError("max_keys must be a positive integer")
        self.max_keys = max_keys
        self._last_delivery = None
        self._keys: OrderedDict[str, float] = OrderedDict()

    def can_deliver(self, now, *, busy=False, muted=False, standby=False) -> bool:
        now = _seconds(now, "now")
        if busy or muted or standby:
            return False
        if self._last_delivery is not None and now - self._last_delivery < self.cooldown_seconds:
            return False
        return True

    def delivered(self, now) -> None:
        now = _seconds(now, "now")
        self._last_delivery = now if self._last_delivery is None else max(self._last_delivery, now)

    def admit(self, key, now) -> bool:
        now = _seconds(now, "now")
        if key is None:
            return True
        if not isinstance(key, str) or not key.strip() or len(key.encode("utf-8")) > 512:
            raise ValueError("notice key must be a nonempty string of at most 512 bytes")
        for previous, admitted_at in tuple(self._keys.items()):
            if now - admitted_at >= self.dedupe_seconds:
                del self._keys[previous]
        if key in self._keys:
            return False
        if len(self._keys) >= self.max_keys:
            self._keys.popitem(last=False)
        self._keys[key] = now
        return True
