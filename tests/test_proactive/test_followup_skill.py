from datetime import datetime

import pytest

from harness.tool_tiers import domain_for_tool
from kernel.proactive.followups import Followups
from memory.proactive.runtime import ProactiveRuntime
from skills.skills import DesktopSkills


@pytest.mark.asyncio
async def test_registered_followup_skill_shares_worker_store(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_MEMORY_PATH", str(tmp_path / "memory"))
    monkeypatch.setenv("JARVIS_PROACTIVE_ROOT", str(tmp_path / "reminders"))
    skills = DesktopSkills()
    try:
        assert domain_for_tool("jarvis_follow_up") == "orchestration"
        item = await skills.execute("jarvis_follow_up", {
            "action": "add", "goal": "Study CLI",
            "due": "2026-12-04T18:00:00+05:30", "checkpoint": "pipes"
        })
        await skills.execute("jarvis_follow_up", {
            "action": "checkpoint", "id": item["id"], "checkpoint": "permissions"
        })
        worker = ProactiveRuntime(runtime_dir=tmp_path / 'run')
        due = datetime.fromisoformat("2026-12-04T18:00:00+05:30")
        worker.pause()
        assert worker.tick(due) == []
        assert not Followups(worker.root).inbox()
        worker.resume()
        assert worker.tick(due) == [item["id"]]
        assert ProactiveRuntime(runtime_dir=tmp_path / 'run').tick(due) == []
        assert worker.inbox()[0]["what_changed"] == "Study CLI: resume from permissions."
        result = await skills.execute("jarvis_follow_up", {"action": "inbox"})
        assert result["items"][0]["message"] == "Study CLI: resume from permissions."
        later = "2026-12-04T18:10:00+05:30"
        await skills.execute("jarvis_follow_up", {"action": "snooze", "id": item["id"], "due": later})
        assert worker.tick(due) == [] and not worker.inbox()
        assert worker.tick(later) == [item["id"]]
        await skills.execute("jarvis_follow_up", {"action": "ack", "id": item["id"]})
        assert worker.tick(later) == []
        assert worker.inbox() == []
    finally:
        await skills.close_agent_jobs()
