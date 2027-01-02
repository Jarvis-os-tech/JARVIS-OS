#!/usr/bin/env python3
"""Generate feed files for JARVIS internal proactive sources.

This script reads system state and JARVIS memory (goals, checkpoints, study sessions,
reminders, schedule) and writes JSON feed files that the proactive memory system can ingest.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Ensure project root is in path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from kernel.system_monitor import ResourceProbe
from memory.proactive.routine import Routine
from memory.proactive.runtime import ProactiveRuntime, default_root
from proactive_daemon.config import load_config

PROACTIVE_DB = default_root() / "proactive.db"
STATE_HOME = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
RUNTIME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "jarvis-runtime/current"


def get_battery_status() -> list[dict]:
    """Get current battery status using ResourceProbe."""
    probe = ResourceProbe()
    config = load_config()
    result = probe.check_battery(low_threshold_percent=config.battery_low_threshold,
                                 critical_threshold_percent=config.battery_critical_threshold)
    if "percent" not in result.metrics:
        return []

    battery_data = {
        "percent": result.metrics["percent"],
        "status": result.metrics.get("status", "Unknown"),
        "charging": result.metrics.get("charging", False),
        "timestamp": datetime.now(UTC).isoformat(),
    }
    return [battery_data]


def get_system_reminders() -> list[dict]:
    """Get reminders from proactive memory slots, systemd timers, and JARVIS reminders."""
    reminders = []
    now = datetime.now(UTC)

    # 1. From proactive memory slots (explicit followups with prompts)
    if PROACTIVE_DB.exists():
        try:
            with sqlite3.connect(PROACTIVE_DB) as conn:
                conn.row_factory = sqlite3.Row
                # Explicit slots with prompts that are due soon
                slots = conn.execute("""
                    SELECT s.id, s.goal_id, s.prompt, s.due_at, s.grace_seconds, g.title as goal_title
                    FROM slots s
                    JOIN goals g ON g.id = s.goal_id
                    WHERE s.kind = 'explicit' AND s.status = 'pending' AND s.prompt != ''
                    AND s.due_at <= ? AND s.due_at > ?
                    ORDER BY s.due_at
                """, (now.timestamp() + 86400, now.timestamp() - 3600)).fetchall()  # next 24h, not past 1h

                for slot in slots:
                    due_at = datetime.fromtimestamp(slot["due_at"], UTC)
                    reminders.append({
                        "id": f"slot-{slot['id'][:8]}",
                        "title": slot["prompt"] or f"Check-in: {slot['goal_title']}",
                        "due_at": due_at.isoformat(),
                        "source": "proactive-slot",
                        "message": f"Goal: {slot['goal_title']}",
                    })
        except (sqlite3.Error, OSError):
            pass

    # 2. Check JARVIS reminder files if they exist
    jarvis_reminder_file = STATE_HOME / "jarvis/reminders.json"
    if jarvis_reminder_file.exists():
        try:
            with jarvis_reminder_file.open() as f:
                data = json.load(f)
                if isinstance(data, list):
                    reminders.extend(data)
        except (json.JSONDecodeError, OSError):
            pass

    # 3. systemd user timers (optional)
    try:
        result = subprocess.run(
            ["systemctl", "--user", "list-timers", "--all", "--no-legend", "--output=json"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            timers = json.loads(result.stdout)
            for timer in timers:
                next_activation = timer.get("NextActivation", "")
                if next_activation and next_activation != "n/a":
                    try:
                        # Parse systemd format: "Mon 2026-01-01 12:00:00 IST"
                        dt = datetime.strptime(next_activation.split(" ")[1], "%Y-%m-%d")
                        dt = dt.replace(hour=int(next_activation.split(" ")[2].split(":")[0]),
                                        minute=int(next_activation.split(" ")[2].split(":")[1]),
                                        tzinfo=UTC)
                        if dt > now and dt < now + timedelta(hours=24):
                            reminders.append({
                                "id": f"timer-{timer.get('Unit', 'unknown')}",
                                "title": f"Timer: {timer.get('Unit', 'unknown')}",
                                "due_at": dt.isoformat(),
                                "source": "systemd-timer",
                                "message": f"Activates at {next_activation}",
                            })
                    except (ValueError, TypeError, IndexError):
                        pass
    except (subprocess.SubprocessError, json.JSONDecodeError):
        pass

    return reminders


def get_daily_schedule() -> list[dict]:
    """Get schedule events from proactive routine, calendar, and proactive slots."""
    routine = Routine.parse(ProactiveRuntime(PROACTIVE_DB.parent).routine())
    zone = routine.personal.zone
    now = datetime.now(zone)
    today = now.date()
    end_day = today + timedelta(days=int(routine.personal.end < routine.personal.start))
    schedule = [
        {"id": name, "title": title, "start": datetime.combine(today, start, zone).isoformat(),
         "type": kind, "source": "proactive-routine"}
        for name, title, start, kind in (
            ("personal-time", "Personal Time", routine.personal.start, "personal"),
            ("work-preparation", "Work Preparation", routine.preparation, "preparation"),
            ("work-start", "Work Start", routine.start, "work"),
            ("focus-review", "Focus Review", routine.review, "focus_review"),
        )
    ]
    schedule[0]["end"] = datetime.combine(end_day, routine.personal.end, zone).isoformat()

    # 2. From proactive memory slots (checkpoint and explicit) due today
    if PROACTIVE_DB.exists():
        try:
            with sqlite3.connect(PROACTIVE_DB) as conn:
                conn.row_factory = sqlite3.Row
                tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                slots = conn.execute("""
                    SELECT s.id, s.goal_id, s.kind, s.due_at, s.grace_seconds, s.checkpoint, s.prompt, g.title as goal_title
                    FROM slots s
                    JOIN goals g ON g.id = s.goal_id
                    WHERE s.status = 'pending' AND s.due_at >= ? AND s.due_at < ?
                    ORDER BY s.due_at
                """, (now.timestamp(), tomorrow.timestamp())).fetchall()

                for slot in slots:
                    due_at = datetime.fromtimestamp(slot["due_at"], UTC)
                    slot_type = "checkpoint" if slot["kind"] == "checkpoint" else "explicit"
                    title = slot["prompt"] or slot["checkpoint"] or f"Check-in: {slot['goal_title']}"
                    schedule.append({
                        "id": f"slot-{slot['id'][:8]}",
                        "title": title,
                        "start": due_at.isoformat(),
                        "end": (due_at + timedelta(seconds=slot["grace_seconds"])).isoformat(),
                        "type": slot_type,
                        "source": "proactive-slot",
                    })
        except (sqlite3.Error, OSError):
            pass

    # 3. Calendar events if calendar source is configured
    calendar_file = RUNTIME / "calendar.json"
    if calendar_file.exists():
        try:
            with calendar_file.open() as f:
                data = json.load(f)
                if isinstance(data, dict) and "events" in data:
                    for event in data["events"]:
                        event["source"] = "calendar"
                        schedule.append(event)
        except (json.JSONDecodeError, OSError):
            pass

    return schedule


def get_study_sessions() -> list[dict]:
    """Get study sessions from proactive memory goals and checkpoints."""
    sessions = []

    # Read from proactive memory store
    if PROACTIVE_DB.exists():
        try:
            with sqlite3.connect(PROACTIVE_DB) as conn:
                conn.row_factory = sqlite3.Row
                # Get open goals with checkpoints
                goals = conn.execute("""
                    SELECT id, title, checkpoint, checkpoint_at, generation
                    FROM goals WHERE status='open' AND checkpoint != ''
                """).fetchall()
                for goal in goals:
                    sessions.append({
                        "goal_id": goal["id"],
                        "topic": goal["title"],
                        "session_start": datetime.fromtimestamp(goal["checkpoint_at"], UTC).isoformat() if goal["checkpoint_at"] else datetime.now(UTC).isoformat(),
                        "progress": goal["checkpoint"][:200],
                        "generation": goal["generation"],
                    })

                # Also get recent checkpoint records from slots that generated cards
                checkpoints = conn.execute("""
                    SELECT s.goal_id, s.checkpoint, s.due_at, g.title as goal_title
                    FROM slots s
                    JOIN goals g ON g.id = s.goal_id
                    WHERE s.kind = 'checkpoint' AND s.checkpoint != '' AND s.status IN ('done', 'completed')
                    ORDER BY s.due_at DESC
                    LIMIT 10
                """).fetchall()
                for cp in checkpoints:
                    sessions.append({
                        "goal_id": cp["goal_id"],
                        "topic": cp["goal_title"],
                        "session_start": datetime.fromtimestamp(cp["due_at"], UTC).isoformat(),
                        "progress": cp["checkpoint"][:200],
                    })
        except (sqlite3.Error, OSError):
            pass

    return sessions


def main():
    """Generate all feed files."""
    runtime_dir = RUNTIME
    runtime_dir.mkdir(parents=True, exist_ok=True)

    feeds = {
        "battery-status.json": get_battery_status(),
        "reminders.json": get_system_reminders(),
        "schedule.json": get_daily_schedule(),
        "study.json": get_study_sessions(),
    }

    for filename, data in feeds.items():
        filepath = runtime_dir / filename
        try:
            filepath.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            print(f"✓ Generated {filepath} ({len(data)} items)")
        except OSError as e:
            print(f"✗ Failed to write {filepath}: {e}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())