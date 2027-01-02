"""AT-10: simulated clock and owner activity, real scheduler, SQLite and inbox."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

from memory.__main__ import main
from memory.proactive import ProactiveRuntime, QuietHours


@pytest.fixture(autouse=True)
def fixed_owner_timezone(monkeypatch):
    monkeypatch.setenv("OWNER_TIMEZONE", "Asia/Kolkata")

REVIEW = datetime.fromisoformat("2026-12-28T09:40:00+00:00")  # 15:10 IST
START = REVIEW - timedelta(minutes=10)
PREP = START - timedelta(minutes=10)
DUE = REVIEW + timedelta(minutes=20)


def worker(tmp_path, now=REVIEW):
    return ProactiveRuntime(tmp_path / "db", clock=lambda: now.timestamp(), runtime_dir=tmp_path / "run")


def schedule(rt, *, urgent=True, due=DUE):
    rt.add_goal("edit", "Edit episode", checkpoint="Check titles")
    return rt.add_slot("edit", due, urgent=urgent)


def test_preparation_is_private_revalidated_and_released_once(tmp_path, monkeypatch):
    rt = worker(tmp_path, PREP)
    slot = schedule(rt)
    monkeypatch.setattr(ProactiveRuntime, "_pulse", lambda *_: pytest.fail("routine must be inbox-only"))
    assert rt.tick(PREP - timedelta(seconds=1)) == []
    assert rt.history() == []
    assert rt.tick(desktop_notify=True) == []
    draft, = rt.history()
    assert draft["status"] == "pending" and "Check titles" in draft["prepared"]
    snapshot = tmp_path / "run" / "proactive.json"
    assert json.loads(snapshot.read_text())["ready"] == []
    rt.set_checkpoint("edit", "Review audio")
    assert rt.tick(START - timedelta(seconds=1)) == []
    restarted = worker(tmp_path, START)
    assert restarted.tick(desktop_notify=True) == [draft["id"]]
    card, = json.loads(snapshot.read_text())["ready"]
    assert card["kind"] == "daily_briefing"
    assert card["citations"][0]["slot_id"] == slot["id"]
    assert "Review audio" in card["prepared"] and "15:30" in card["what_changed"]
    assert restarted.tick() == []
    restarted.ack(card["id"])
    assert restarted.tick() == [] and restarted.inbox() == []


def test_no_synthetic_work_or_cancelled_preparation(tmp_path):
    rt = worker(tmp_path, PREP)
    rt.add_goal("someday", "Consider podcast")
    assert rt.tick() == [] and rt.history() == []
    slot = schedule(rt)
    rt.tick()
    rt.cancel(slot["id"])
    assert rt.tick(START) == [] and rt.inbox() == []
    assert rt.history()[0]["status"] == "suppressed"


@pytest.mark.parametrize("mode,title", [("gentle", "Focus reminder"), ("contextual", "Focus proposal"),
                                        ("authorized-enforcement", "Focus proposal")])
def test_focus_is_one_reversible_inbox_item_not_desktop_control(tmp_path, mode, title, monkeypatch):
    rt = worker(tmp_path)
    slot = schedule(rt)
    rt.routine(discipline_mode=mode)
    rt.activity("off-task", application="browser")
    monkeypatch.setattr(ProactiveRuntime, "_pulse", lambda *_: pytest.fail("focus must be inbox-only"))
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: worker(tmp_path).tick(desktop_notify=True), range(2)))
    card, = rt.inbox()
    assert [item for batch in results for item in batch] == [card["id"]]
    assert card["title"] == title and card["kind"] == "focus_review"
    assert card["entity_id"] == slot["id"] and "Edit episode" in card["what_changed"]
    assert (card["prepared"] is None) == (mode == "gentle")
    assert rt.show(slot["id"])["item"]["status"] == "pending"
    rt.cancel(card["id"])
    assert worker(tmp_path).tick() == [] and rt.inbox() == []
    assert rt.get_goal("edit")["status"] == "open"


@pytest.mark.parametrize("state", ["research", "meeting", "recording", "break", "work", "unknown", "privacy",
                                   "rendering", "download", "unsaved", "emergency", "quiet", "gaming", "dnd"])
def test_owner_context_overrides_prior_off_task_report(tmp_path, state):
    rt = worker(tmp_path)
    schedule(rt)
    rt.routine(discipline_mode="authorized-enforcement")
    rt.activity("off-task", application="youtube")
    rt.activity(state, application="youtube")
    assert worker(tmp_path).tick() == [] and rt.inbox() == []


def test_focus_requires_enabled_fresh_owner_evidence_and_current_urgent_work(tmp_path):
    rt = worker(tmp_path)
    slot = schedule(rt, urgent=False)
    rt.routine(discipline_mode="contextual")
    rt.activity("off-task", application="youtube")
    assert rt.tick() == []
    rt.add_slot("edit", DUE + timedelta(hours=2), urgent=True)
    assert rt.tick() == []
    rt.add_slot("edit", DUE, urgent=True)
    rt.routine(discipline_mode="disabled")
    assert rt.tick() == []
    rt.routine(discipline_mode="authorized-enforcement")
    worker(tmp_path, REVIEW - timedelta(minutes=5)).activity("off-task", application="browser")
    assert rt.tick() == []
    rt.activity("off-task", application="browser")
    rt.complete("edit")
    assert rt.tick() == [] and rt.inbox() == []
    assert rt.show(slot["id"])["item"]["status"] == "suppressed"


def test_personal_quiet_pause_stop_and_expired_review(tmp_path):
    rt = worker(tmp_path)
    schedule(rt)
    rt.routine(discipline_mode="authorized-enforcement")
    rt.activity("off-task", application="browser")
    assert rt.tick(START - timedelta(hours=2)) == []
    assert rt.tick(quiet=QuietHours.parse("15:00-16:00", "Asia/Kolkata")) == []
    rt.pause()
    assert rt.tick() == []
    rt.stop_all()
    assert rt.tick() == []
    rt.resume()
    assert rt.tick(REVIEW + timedelta(minutes=5)) == [] and rt.history() == []


def test_protected_activity_retracts_snoozed_focus_and_blocks_replay(tmp_path):
    rt = worker(tmp_path)
    schedule(rt)
    rt.routine(discipline_mode="contextual")
    rt.activity("off-task", application="browser")
    card_id, = rt.tick()
    later = REVIEW + timedelta(seconds=30)
    rt.snooze(card_id, later)
    rt.activity("recording")
    rt.activity("off-task", application="browser")
    assert rt.tick(later) == [] and rt.inbox() == []


def test_schedule_edit_after_preparation_moves_release_and_rechecks_work(tmp_path):
    rt = worker(tmp_path, PREP)
    slot = schedule(rt)
    rt.tick()
    rt.routine(work_start="15:15", focus_review_time="15:25")
    assert rt.tick(START) == []
    card_id, = rt.tick(START + timedelta(minutes=15))
    assert rt.show(card_id)["item"]["entity_id"] == slot["id"]
    rt.reschedule(slot["id"], DUE + timedelta(days=1))
    assert rt.inbox() == []


def test_existing_slots_survive_upgrade_without_implied_urgency(tmp_path):
    rt = worker(tmp_path)
    slot = schedule(rt, urgent=False)
    with rt.store.connect(write=True) as db:
        db.execute("ALTER TABLE slots DROP COLUMN urgent")
    upgraded = worker(tmp_path)
    upgraded.routine(discipline_mode="contextual")
    upgraded.activity("off-task", application="browser")
    assert upgraded.tick() == []
    assert upgraded.show(slot["id"])["item"]["urgent"] is False
    reminder, = upgraded.tick(DUE)
    assert upgraded.show(reminder)["item"]["kind"] == "next_step"


def test_urgent_check_in_survives_personal_time_without_a_desktop_pulse(tmp_path, monkeypatch):
    rt = worker(tmp_path, PREP)
    schedule(rt, due=PREP)
    monkeypatch.setattr(rt, "_pulse", lambda *_: pytest.fail("personal time interrupted"))
    card_id, = rt.tick(desktop_notify=True)
    assert rt.show(card_id)["item"]["urgency"] == "high"


def test_personal_time_defers_nonurgent_check_in_then_releases_once(tmp_path):
    rt = worker(tmp_path, PREP)
    rt.add_goal("call", "Call prep")
    rt.add_slot("call", PREP, grace_minutes=1)
    assert rt.tick() == [] and not rt.inbox()
    card_id, = rt.tick(START)
    assert rt.show(card_id)["item"]["kind"] == "question"
    assert rt.tick(START) == []


def test_cli_updates_validated_settings_for_existing_worker(tmp_path, capsys, monkeypatch):
    rt = worker(tmp_path)
    monkeypatch.delenv("JARVIS_PROACTIVE_QUIET_HOURS", raising=False)
    def invoke(*args):
        assert main(["proactive", "--root", str(rt.root), "--runtime-dir", str(rt.runtime_dir), *args]) == 0
        return json.loads(capsys.readouterr().out)
    assert invoke("routine")["discipline_mode"] == "disabled"
    invoke("routine", "--owner-timezone", "UTC", "--personal-time", "08:00-09:45", "--work-start", "09:45",
           "--work-preparation-time", "09:35", "--focus-review-time", "09:55", "--discipline-mode", "gentle")
    assert rt.routine()["owner_timezone"] == "UTC"
    item = invoke("add", "Finish edit", "--due", DUE.isoformat(), "--urgent")
    assert item["urgent"] is True
    invoke("activity", "research", "--application", "browser")
    assert rt.activity()["activity"] == "research"
    invoke("activity", "work")
    assert invoke("tick", "--now", START.isoformat()) == []
    assert invoke("history") == []
    assert invoke("tick", "--now", REVIEW.isoformat()) == []
    card_id, = invoke("tick", "--now", (REVIEW + timedelta(minutes=5)).isoformat())
    assert invoke("inbox")[0]["id"] == card_id


@pytest.mark.parametrize("change", [{"work_start": "15:90"}, {"owner_timezone": "Invalid/Nowhere"},
                                    {"focus_review_time": "14:00"}, {"personal_time": "14:00-16:00"},
                                    {"discipline_mode": "automatic"}, {"work_preparation_time": "15:30"},
                                    {"work_start": True}, {"unknown": "field"}])
def test_bad_edits_do_not_replace_valid_settings(tmp_path, change):
    rt = worker(tmp_path)
    before = rt.routine(discipline_mode="gentle")
    with pytest.raises(ValueError):
        rt.routine(**change)
    assert worker(tmp_path).routine() == before
    with pytest.raises(ValueError):
        rt.activity("off-task")
