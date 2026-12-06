from datetime import datetime

import pytest

from harness.tool_tiers import domain_for_tool
from kernel.proactive.followups import Followups
from skills.skills import DesktopSkills


@pytest.mark.asyncio
async def test_registered_followup_skill_shares_worker_store(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_MEMORY_PATH", str(tmp_path))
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
        worker = Followups(tmp_path / "proactive")
        assert worker.tick(datetime.fromisoformat("2026-12-04T18:00:00+05:30")) == [item["id"]]
        result = await skills.execute("jarvis_follow_up", {"action": "inbox"})
        assert result["items"][0]["message"] == "Study CLI: resume from permissions."
        await skills.execute("jarvis_follow_up", {"action": "ack", "id": item["id"]})
        assert worker.inbox() == []
    finally:
        await skills.close_agent_jobs()
