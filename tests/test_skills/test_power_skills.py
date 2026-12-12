import json
from unittest.mock import AsyncMock, Mock

import pytest

from control.config import Config
from control.skills import ControlSkills, UnifiedSkills
from control.tools import Result
from skills import DesktopSkills, SkillError
from skills import system_control
from skills.system_power import POWER_MANAGER


@pytest.fixture
def power_skills(monkeypatch):
    monkeypatch.setattr(POWER_MANAGER, "_show_confirmation_widget", lambda *args: None)
    monkeypatch.setattr(POWER_MANAGER, "_dismiss_confirmation_widget", lambda *args: None)
    POWER_MANAGER.clear_pending()
    dispatch = Mock(side_effect=lambda action, cmd, delay=2:
                    {"status": "locked" if action == "lock_screen" else "executing",
                     "action": action, "confirmed": True})
    monkeypatch.setattr(POWER_MANAGER, "_execute_action", dispatch)
    desktop = DesktopSkills()
    desktop._run = AsyncMock(side_effect=AssertionError("power adapters must use the receipt gate"))
    yield desktop, dispatch
    POWER_MANAGER.clear_pending()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool,action", [
    ("shutdown_system", "shutdown"), ("restart_system", "restart"), ("lock_screen", "lock_screen"),
])
async def test_desktop_power_requires_originating_receipt(power_skills, tool, action):
    desktop, dispatch = power_skills
    skills = UnifiedSkills(desktop_skills=desktop)
    try:
        result, receipt = await skills.execute_with_approval(tool, {})
        assert json.loads(result)["status"] == "needs_confirmation"
        assert receipt.startswith("power:")
        assert POWER_MANAGER.get_pending()["action"] == action
        for args in ({}, {"heard_phrase": "yes"}):
            unbound = await desktop.execute("confirm_system_action", args)
            assert unbound["status"] == "error"
        dispatch.assert_not_called()
        confirmed = json.loads(await skills.confirm_approval("yes", receipt))
        assert confirmed["action"] == action and confirmed["confirmed"]
        dispatch.assert_called_once()
        assert POWER_MANAGER.get_pending() is None
        assert json.loads(await skills.confirm_approval("yes", receipt))["status"] == "error"
        assert dispatch.call_count == 1
    finally:
        await skills.close_agent_jobs()


@pytest.mark.asyncio
async def test_desktop_model_booleans_and_power_aliases_cannot_bypass_receipt(power_skills):
    desktop, dispatch = power_skills
    held = await desktop.execute("lock_screen", {})
    try:
        with pytest.raises(SkillError):
            await desktop.execute("lock_screen", {"confirm": True})
        assert (await desktop._adapter_lock_screen(confirm=True))["status"] == "error"
        with pytest.raises(SkillError):
            await desktop._adapter_control_power("lock", confirm=True)
        for operation in (
            system_control.lock_screen(confirm=True),
            system_control.shutdown_system(confirm=True),
            system_control.restart_system(confirm=True),
            system_control.control_power("confirm"),
            system_control.confirm_system_action(),
        ):
            assert (await operation)["status"] == "error"
        assert POWER_MANAGER.get_pending()["approval_id"] == held["approval_id"]
        dispatch.assert_not_called()
    finally:
        await desktop.close_agent_jobs()


@pytest.mark.asyncio
async def test_confirmation_never_falls_back_to_other_domain(power_skills, monkeypatch):
    desktop, dispatch = power_skills
    control = ControlSkills(Config())
    skills = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    control_dispatch = Mock(return_value=Result(True, "executed"))
    monkeypatch.setattr(control.executor, "_tool_test_request", control_dispatch, raising=False)
    try:
        _, control_id = control.executor.hold_for_confirmation_with_id("test_request", {})
        held = await desktop.execute("lock_screen", {})
        power_id = held["approval_id"]
        control.executor.drop_pending()
        assert "no longer pending" in await skills.confirm_approval("yes", control_id)
        assert POWER_MANAGER.get_pending()["approval_id"] == power_id
        _, replacement_id = control.executor.hold_for_confirmation_with_id("test_request", {})
        POWER_MANAGER.clear_pending()
        assert json.loads(await skills.confirm_approval("yes", power_id))["status"] == "error"
        assert control.executor.pending_approval()["id"] == replacement_id
        dispatch.assert_not_called()
        control_dispatch.assert_not_called()
    finally:
        await skills.close_agent_jobs()
