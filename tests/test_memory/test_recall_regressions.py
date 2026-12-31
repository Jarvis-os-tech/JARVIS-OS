"""Regression tests for owner identity screening and temporal history recall."""

from __future__ import annotations

from datetime import datetime, timedelta

from memory.bridge import MemoryBridge
from memory.config import MemoryConfig
from memory.policy import screen_event


def test_owner_identity_fact_is_not_flagged_ambiguous():
    assert screen_event({"text": "User's name is Gopi"}) == "ordinary"
    assert screen_event({"text": "Owner's preferred language is Telugu"}) == "ordinary"
    assert screen_event({"text": "His name is Bob"}) == "ambiguous"
    assert screen_event({"text": "Her name is Alice"}) == "ambiguous"


def test_recall_history_resolves_yesterday_and_today(tmp_path):
    cfg = MemoryConfig(enabled=True, path=str(tmp_path), record_sessions=True)
    bridge = MemoryBridge(cfg)
    bridge.start()
    try:
        today_start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        yesterday_ts = (today_start - timedelta(days=1) + timedelta(hours=14)).timestamp()
        today_ts = (today_start + timedelta(hours=10)).timestamp()

        bridge.sessions.save_message(bridge.session.session_id, "user", "We planned the study roadmap.", timestamp=yesterday_ts)
        bridge.sessions.save_message(bridge.session.session_id, "assistant", "Next topic is transformers.", timestamp=yesterday_ts + 5)
        bridge.sessions.save_message(bridge.session.session_id, "user", "What did we discuss yesterday?", timestamp=today_ts)

        yesterday = bridge.recall_history("What did we discuss yesterday?", limit=10)
        contents = [m["content"] for m in yesterday]
        assert "We planned the study roadmap." in contents
        assert "Next topic is transformers." in contents
        assert "What did we discuss yesterday?" not in contents

        today = bridge.recall_history("What did we talk about today?", limit=10)
        assert [m["content"] for m in today] == ["What did we discuss yesterday?"]
    finally:
        bridge.close()
