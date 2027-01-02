"""Owner-local routine. Only an explicit, recent owner report can indicate distraction."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfoNotFoundError

from foundation.timezones import default_timezone

from .attention import QuietHours

DEFAULTS = {
    "owner_timezone": "",
    "personal_time": "13:00-15:00",
    "work_preparation_time": "14:50",
    "work_start": "15:00",
    "focus_review_time": "15:10",
    "discipline_mode": "disabled",
}
DISCIPLINE_MODES = ("disabled", "gentle", "contextual", "authorized-enforcement")
PROTECTED = (
    "research", "recording", "meeting", "break", "rendering", "download", "unsaved",
    "emergency", "quiet", "dnd", "gaming", "privacy",
)
ACTIVITIES = ("unknown", "work", "off-task", *PROTECTED)


def routine_settings(saved: dict) -> dict:
    settings = {**DEFAULTS, **saved}
    if "owner_timezone" not in saved:
        settings["owner_timezone"] = default_timezone()
    return settings


@dataclass(frozen=True)
class Routine:
    personal: QuietHours
    preparation: time
    start: time
    review: time
    discipline: str

    @classmethod
    def parse(cls, settings: dict) -> Routine:
        if settings.keys() != DEFAULTS.keys() or not all(isinstance(v, str) for v in settings.values()):
            raise ValueError("invalid routine settings")
        try:
            personal = QuietHours.parse(settings["personal_time"], settings["owner_timezone"])
        except ZoneInfoNotFoundError:
            raise ValueError("unknown owner timezone") from None
        times = []
        for field in ("work_preparation_time", "work_start", "focus_review_time"):
            if not re.fullmatch(r"[0-9]{2}:[0-9]{2}", settings[field]):
                raise ValueError(f"{field} must be HH:MM")
            times.append(time.fromisoformat(settings[field]))
        preparation, start, review = times
        if not preparation < start < review or personal.end > start:
            raise ValueError("preparation must precede work, then focus review; personal time must end by work")
        if personal.start > personal.end and review >= personal.start:
            raise ValueError("focus review overlaps personal time")
        if settings["discipline_mode"] not in DISCIPLINE_MODES:
            raise ValueError("unknown discipline mode")
        return cls(personal, preparation, start, review, settings["discipline_mode"])

    def phase(self, local: datetime, activity) -> tuple[str, float, float] | None:
        """Return kind, release and expiry; never replay missed reviews later in the day."""
        review = datetime.combine(local.date(), self.review, local.tzinfo).timestamp()
        if self.preparation <= local.time() < self.review:
            start = datetime.combine(local.date(), self.start, local.tzinfo).timestamp()
            return "daily_briefing", start, review
        if self.discipline == "disabled" or activity["activity"] != "off-task" or not activity["application"]:
            return None
        now = local.timestamp()
        if review <= now < review + 300 and 0 <= now - activity["observed_at"] < 300:
            return "focus_review", review, min(review, activity["observed_at"]) + 300
        return None


def priority(db, local: datetime, *, focus: bool):
    """Follow-up times are not project deadlines. Only the owner can mark a slot urgent."""
    now = local.timestamp()
    tomorrow = datetime.combine(local.date() + timedelta(days=1), time.min, local.tzinfo).timestamp()
    return db.execute(
        "SELECT s.id, s.goal_id, s.due_at, s.urgent, g.title, "
        "COALESCE(NULLIF(s.checkpoint, ''), g.checkpoint) AS checkpoint "
        "FROM slots s JOIN goals g ON g.id=s.goal_id "
        "WHERE s.status='pending' AND g.status='open' AND s.due_at>? AND s.due_at<? "
        "AND (?=0 OR (s.urgent=1 AND s.due_at<=?)) ORDER BY s.urgent DESC, s.due_at, s.id LIMIT 1",
        (now, tomorrow, focus, now + 3600),
    ).fetchone()
