"""Deterministic prioritization: relate observations to open goals and stay quiet."""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Decision:
    action: str
    urgency: str
    usefulness: str
    uncertainty: str
    reason: str

    def as_dict(self) -> dict:
        return asdict(self)


SILENT = Decision("silent", "none", "none", "low", "no relevant change")
ASK = Decision("ask", "normal", "high", "open", "missing checkpoint needed to progress")
NOTIFY = Decision("notify", "normal", "high", "low", "fresh checkpoint relates to an open goal")


def classify_checkpoint(goal: dict | None, *, previous: str, current: str, has_question: bool) -> Decision:
    if not goal or goal.get("status") != "open":
        return Decision("silent", "none", "none", "low", "no open goal")
    current = " ".join((current or "").split())
    if not current:
        if has_question:
            return Decision("silent", "none", "none", "open", "same unresolved checkpoint already asked")
        return ASK
    if current == " ".join((previous or "").split()):
        return SILENT
    if len(current) < 2:
        return Decision("silent", "low", "low", "high", "checkpoint is not meaningful")
    return NOTIFY


def classify_calendar(goal: dict | None, *, minutes_until: int | None, active: bool = True) -> Decision:
    if not goal or goal.get("status") != "open":
        return Decision("silent", "none", "none", "low", "no open goal")
    if not active:
        return SILENT
    if minutes_until is None or minutes_until <= 0 or minutes_until > 10:
        return SILENT
    return Decision("notify", "high", "high", "low", f"event starts in {minutes_until} min")


def classify_explicit(goal: dict | None) -> Decision:
    if not goal or goal.get("status") != "open":
        return Decision("silent", "none", "none", "low", "no open goal")
    return Decision("notify", "high", "high", "low", "explicit scheduled prompt")
