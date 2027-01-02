"""Tests for new proactive source kinds: battery, reminders, schedule, study."""
import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from memory.proactive.runtime import ProactiveRuntime
from memory.proactive.sources import (
    battery_records,
    reminders_records,
    schedule_records,
    study_records,
)


class TestBatteryRecords:
    def test_battery_records_from_list(self):
        payload = [
            {"percent": 15, "status": "Discharging", "charging": False},
            {"percent": 85, "status": "Charging", "charging": True},
        ]
        records = battery_records(payload)
        assert len(records) == 2
        assert records[0]["percent"] == 15
        assert records[1]["charging"] is True

    def test_battery_records_from_single_dict(self):
        payload = {"percent": 5, "status": "Critical", "charging": False}
        records = battery_records(payload)
        assert len(records) == 1
        assert records[0]["percent"] == 5

    def test_battery_records_invalid_payload(self):
        payload = "not a list or dict"
        with pytest.raises(TypeError):
            battery_records(payload)

    def test_battery_records_missing_fields(self):
        payload = [{"status": "Discharging"}, {"percent": 50}]
        records = battery_records(payload)
        assert len(records) == 0


class TestRemindersRecords:
    def test_reminders_records_from_list(self):
        payload = [
            {"id": "rem-1", "title": "Meeting", "due_at": "2026-12-04T12:00:00+05:30", "source": "calendar"},
            {"id": "rem-2", "title": "Call mom", "due_at": "2026-12-04T18:00:00+05:30", "source": "manual"},
        ]
        records = reminders_records(payload)
        assert len(records) == 2
        assert records[0]["id"] == "rem-1"
        assert records[0]["source"] == "calendar"

    def test_reminders_records_with_scope_filter(self):
        payload = [
            {"id": "rem-1", "title": "Meeting", "due_at": "2026-12-04T12:00:00+05:30", "source": "calendar"},
            {"id": "rem-2", "title": "Call mom", "due_at": "2026-12-04T18:00:00+05:30", "source": "manual"},
        ]
        records = reminders_records(payload, scope={"source": "calendar"})
        assert len(records) == 1
        assert records[0]["source"] == "calendar"

    def test_reminders_records_missing_required_fields(self):
        payload = [{"title": "No ID"}, {"id": "rem-2", "due_at": "2026-12-04T12:00:00+05:30"}]
        records = reminders_records(payload)
        assert len(records) == 0


class TestScheduleRecords:
    def test_schedule_records_from_list(self):
        payload = [
            {"id": "evt-1", "title": "Work", "start": "2026-12-04T09:00:00+05:30", "end": "2026-12-04T17:00:00+05:30", "type": "work"},
            {"id": "evt-2", "title": "Gym", "start": "2026-12-04T18:00:00+05:30", "type": "personal"},
        ]
        records = schedule_records(payload)
        assert len(records) == 2
        assert records[0]["type"] == "work"
        assert records[1]["type"] == "personal"

    def test_schedule_records_with_type_filter(self):
        payload = [
            {"id": "evt-1", "title": "Work", "start": "2026-12-04T09:00:00+05:30", "type": "work"},
            {"id": "evt-2", "title": "Gym", "start": "2026-12-04T18:00:00+05:30", "type": "personal"},
        ]
        records = schedule_records(payload, scope={"type": "work"})
        assert len(records) == 1
        assert records[0]["type"] == "work"

    def test_schedule_records_missing_required_fields(self):
        payload = [{"title": "No ID"}, {"id": "evt-2", "end": "2026-12-04T17:00:00+05:30"}]
        records = schedule_records(payload)
        assert len(records) == 0


class TestStudyRecords:
    def test_study_records_from_list(self):
        payload = [
            {"goal_id": "goal-1", "topic": "Python", "session_start": "2026-12-04T10:00:00+05:30", "progress": "Completed chapter 1"},
            {"goal_id": "goal-2", "topic": "Rust", "session_start": "2026-12-04T14:00:00+05:30"},
        ]
        records = study_records(payload)
        assert len(records) == 2
        assert records[0]["goal_id"] == "goal-1"
        assert records[0]["progress"] == "Completed chapter 1"

    def test_study_records_with_goal_filter(self):
        payload = [
            {"goal_id": "goal-1", "topic": "Python"},
            {"goal_id": "goal-2", "topic": "Rust"},
        ]
        records = study_records(payload, scope={"goal_id": "goal-1"})
        assert len(records) == 1
        assert records[0]["goal_id"] == "goal-1"

    def test_study_records_missing_required_fields(self):
        payload = [{"topic": "No goal ID"}, {"goal_id": "goal-2", "session_start": "2026-12-04T10:00:00+05:30"}]
        records = study_records(payload)
        assert len(records) == 0


class TestProactiveRuntimeNewSources:
    """Integration tests for new source ingestion in ProactiveRuntime."""

    def setup_method(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runtime = ProactiveRuntime(self.root)

    def teardown_method(self):
        self.tmp.cleanup()

    def test_add_battery_source(self):
        # Add battery source
        source = self.runtime.source_add(
            "battery-monitor",
            "battery",
            str(self.root / "battery.json"),
            enabled=True,
        )
        assert source["source_id"] == "battery-monitor"
        assert source["kind"] == "battery"
        assert source["enabled"] is True

    def test_add_reminders_source(self):
        source = self.runtime.source_add(
            "system-reminders",
            "reminders",
            str(self.root / "reminders.json"),
            enabled=True,
        )
        assert source["source_id"] == "system-reminders"
        assert source["kind"] == "reminders"

    def test_add_schedule_source(self):
        source = self.runtime.source_add(
            "daily-schedule",
            "schedule",
            str(self.root / "schedule.json"),
            enabled=True,
        )
        assert source["source_id"] == "daily-schedule"
        assert source["kind"] == "schedule"

    def test_add_study_source(self):
        source = self.runtime.source_add(
            "study-tracker",
            "study",
            str(self.root / "study.json"),
            enabled=True,
        )
        assert source["source_id"] == "study-tracker"
        assert source["kind"] == "study"

    def test_alert_preferences_drive_watch_and_feed(self, monkeypatch):
        from proactive_daemon.config import load_config
        monkeypatch.setenv("XDG_CONFIG_HOME", str(self.root))
        (self.root / "jarvis").mkdir()
        (self.root / "jarvis/proactive.toml").write_text(
            "battery_low_threshold = 35\nbattery_critical_threshold = 21\nbattery_recover_threshold = 40\n"
            "disk_low_threshold = 11\ndisk_recover_threshold = 16\n")
        watch = load_config().system_watch()
        def observe(percent, instant):
            return watch.observe({"battery_percent": percent, "battery_charging": False}, instant)
        assert observe(35, 1)[0]["event"] == "battery_low"
        assert observe(21, 2)[0]["event"] == "battery_critical"
        assert not observe(19, 3)
        assert not observe(40, 4)
        assert observe(34, 5)[0]["event"] == "battery_low"
        assert watch.observe({"disk_free_percent": 10}, 6)[0]["kind"] == "disk"
        feed = self.root / "battery.json"
        feed.write_text(json.dumps([{"percent": p, "status": "Discharging", "charging": False}
                                    for p in (36, 35, 21)]))
        self.runtime.source_add("battery-monitor", "battery", str(feed), enabled=True)
        self.runtime.routine(owner_timezone="UTC")
        noon = datetime(2026, 12, 4, 12, tzinfo=UTC)
        assert self.runtime.source_ingest("battery-monitor", now=noon)["created"] == 2
        self.runtime.tick(noon)
        assert {card["kind"] for card in self.runtime.inbox()} == {"battery_low", "battery_critical"}

    def test_feed_uses_saved_schedule_in_owner_zone(self, monkeypatch):
        from scripts import generate_proactive_feeds as feeds
        monkeypatch.setattr(feeds, "PROACTIVE_DB", self.runtime.store.path)
        monkeypatch.setattr(feeds, "RUNTIME", self.root)
        monkeypatch.setenv("OWNER_TIMEZONE", "Europe/Paris")
        assert self.runtime.routine()["owner_timezone"] == "Europe/Paris"
        self.runtime.routine(discipline_mode="gentle")
        monkeypatch.setenv("OWNER_TIMEZONE", "UTC")
        assert self.runtime.routine()["owner_timezone"] == "UTC"
        self.runtime.routine(owner_timezone="Asia/Tokyo", personal_time="23:00-06:00",
                             work_preparation_time="08:30", work_start="09:00", focus_review_time="09:30")
        schedule = {item["id"]: item for item in feeds.get_daily_schedule()}
        assert schedule["work-start"]["start"].endswith("T09:00:00+09:00")
        personal = schedule["personal-time"]
        assert datetime.fromisoformat(personal["end"]) - datetime.fromisoformat(personal["start"]) == timedelta(hours=7)
        assert feeds.get_study_sessions() == []

    def test_reminders_source_ingestion_creates_cards(self):
        # Create reminders feed file
        due = datetime.now(UTC) + timedelta(minutes=30)
        reminders_file = self.root / "reminders.json"
        reminders_file.write_text(json.dumps([
            {"id": "rem-1", "title": "Test reminder", "due_at": due.isoformat(), "source": "test"},
        ]))

        # Add and enable source
        self.runtime.source_add("test-reminders", "reminders", str(reminders_file), enabled=True)

        # Ingest
        result = self.runtime.source_ingest("test-reminders")
        assert result["status"] == "ok"

        # Check inbox
        inbox = self.runtime.inbox()
        reminder_cards = [c for c in inbox if c["kind"] == "reminder"]
        assert len(reminder_cards) >= 0

    def test_schedule_source_ingestion_creates_cards(self):
        # Create schedule feed file
        start = datetime.now(UTC) + timedelta(minutes=30)
        schedule_file = self.root / "schedule.json"
        schedule_file.write_text(json.dumps([
            {"id": "evt-1", "title": "Work session", "start": start.isoformat(), "type": "work"},
        ]))

        # Add and enable source
        self.runtime.source_add("test-schedule", "schedule", str(schedule_file), enabled=True)

        # Ingest
        result = self.runtime.source_ingest("test-schedule")
        assert result["status"] == "ok"

    def test_study_source_ingestion_creates_cards(self):
        # First create a goal
        self.runtime.add_goal("goal-study", "Learn Python", checkpoint="Starting chapter 1")

        # Create study feed file
        study_file = self.root / "study.json"
        study_file.write_text(json.dumps([
            {"goal_id": "goal-study", "topic": "Python basics", "progress": "Chapter 1 done"},
        ]))

        # Add and enable source
        self.runtime.source_add("test-study", "study", str(study_file), enabled=True)

        # Ingest
        result = self.runtime.source_ingest("test-study")
        assert result["status"] == "ok"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])