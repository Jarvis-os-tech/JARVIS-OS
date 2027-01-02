import pytest

from connectors.calendar_time import calendar_datetime, calendar_zone
from foundation.timezones import default_timezone
from memory.config import MemoryConfig


def test_owner_timezone_overrides_system_and_config_defaults(monkeypatch):
    monkeypatch.setenv('OWNER_TIMEZONE', 'America/New_York')

    assert default_timezone() == 'America/New_York'
    assert MemoryConfig().obsidian_timezone == 'America/New_York'
    assert calendar_zone().key == 'America/New_York'


def test_invalid_owner_timezone_fails_instead_of_falling_back(monkeypatch):
    monkeypatch.setenv('OWNER_TIMEZONE', 'Invalid/Nowhere')

    with pytest.raises(ValueError, match='OWNER_TIMEZONE'):
        default_timezone()
    with pytest.raises(ValueError, match='OWNER_TIMEZONE'):
        MemoryConfig()


def test_calendar_wall_times_reject_dst_gaps_and_folds(monkeypatch):
    monkeypatch.setenv('OWNER_TIMEZONE', 'America/New_York')
    zone = calendar_zone()

    with pytest.raises(ValueError, match='ambiguous or nonexistent'):
        calendar_datetime('2026-03-08T02:30:00', zone)
    with pytest.raises(ValueError, match='ambiguous or nonexistent'):
        calendar_datetime('2026-11-01T01:30:00', zone)
    assert calendar_datetime('2026-11-01T01:30:00-05:00', zone).utcoffset().total_seconds() == -18000


def test_calendar_default_timezone_is_resolved_per_call(monkeypatch):
    monkeypatch.setenv('OWNER_TIMEZONE', 'Europe/Paris')
    assert calendar_zone().key == 'Europe/Paris'
    monkeypatch.setenv('OWNER_TIMEZONE', 'America/Los_Angeles')
    assert calendar_zone().key == 'America/Los_Angeles'
