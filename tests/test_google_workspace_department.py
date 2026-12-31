import json
from unittest.mock import AsyncMock

import pytest

from connectors import google_workspace
from department_agents.google_workspace import (
    AGENTS,
    CONTROL_TOOLS,
    GoogleWorkspaceDepartment,
)
from skills import DesktopSkills


@pytest.mark.asyncio
async def test_every_google_tool_has_exactly_one_department_owner():
    owned = [tool for agent in AGENTS for tool in agent.tools]
    assert len(owned) == len(set(owned))
    assert set(owned) | set(CONTROL_TOOLS) == set(google_workspace.TOOLS)
    assert not set(owned) & set(CONTROL_TOOLS)


@pytest.mark.asyncio
async def test_service_agent_rejects_another_services_tool_without_dispatch():
    dispatch = AsyncMock(return_value={"success": True})
    gmail = next(agent for agent in AGENTS if agent.service == "gmail")

    with pytest.raises(ValueError, match="Gmail Agent cannot execute"):
        await gmail.execute("calendar_list_events", {}, dispatch)

    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_department_routes_service_and_control_tools_through_one_dispatch_seam():
    dispatch = AsyncMock(return_value={"success": True})
    department = GoogleWorkspaceDepartment(dispatch)

    assert (await department.execute("gmail_read", {"message_id": "m1"}))["success"]
    assert (await department.execute("google_connection_status", {}))["success"]
    assert dispatch.await_args_list[0].args == ("gmail_read", {"message_id": "m1"})
    assert dispatch.await_args_list[1].args == ("google_connection_status", {})


@pytest.mark.asyncio
async def test_department_rejects_unknown_tool_without_dispatch():
    dispatch = AsyncMock(return_value={"success": True})
    department = GoogleWorkspaceDepartment(dispatch)

    with pytest.raises(ValueError, match="does not own tool"):
        await department.execute("execute_shell", {})

    dispatch.assert_not_awaited()


@pytest.mark.asyncio
async def test_unified_jarvis_catalog_lists_google_workspace_department():
    desktop = DesktopSkills()
    try:
        result = await desktop.execute("list_system_agents", {})
    finally:
        await desktop.close_agent_jobs()

    assert result["department_counts"]["Google Workspace"] == 6
    assert {agent["name"] for agent in result["agents"] if agent.get("department") == "Google Workspace"} == {
        "Gmail Agent", "Calendar Agent", "Tasks Agent", "Drive Agent", "Docs Agent", "Sheets Agent",
    }
    assert result["summary"].startswith("JARVIS has 62 registered agents.")


@pytest.mark.asyncio
@pytest.mark.parametrize('domain', [False, True])
@pytest.mark.parametrize('name,arguments,method', [
    ('gmail_send_draft', {'draft_id': 'd1'}, 'POST'),
    ('calendar_delete_event', {'event_id': 'e1', 'calendar_id': 'c1'}, 'DELETE'),
    ('calendar_delete_calendar', {'calendar_id': 'c1'}, 'DELETE'),
])
async def test_workspace_effect_requires_exact_control_receipt(monkeypatch, domain, name, arguments, method):
    from unittest.mock import Mock

    from control.config import Config
    from control.skills import ControlSkills, UnifiedSkills

    api = Mock(return_value={'id': 'm1'})
    monkeypatch.setattr(google_workspace, '_api', api)
    desktop = DesktopSkills()
    control = ControlSkills(Config())
    skills = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    try:
        direct = await google_workspace.dispatch(name, {**arguments, 'confirmed': True})
        assert direct['status'] == 'blocked'
        request = ('execute_domain_tool', {'domain': 'workspace', 'tool_name': name,
                                            'arguments_json': json.dumps(arguments)}) if domain else (name, dict(arguments))
        held, receipt = await skills.execute_with_approval(*request)
        assert receipt and 'confirmation' in held
        assert not (await control.resolve_local_approval('wrong', True))['ok']
        api.assert_not_called()
        request[1].clear()
        assert (await control.resolve_local_approval(receipt, True))['ok']
        assert not (await control.resolve_local_approval(receipt, True))['ok']
        api.assert_called_once()
        assert api.call_args.args[0] == method
        if method == 'POST':
            assert api.call_args.args[2] == {'id': 'd1'}
        else:
            assert api.call_args.args[1].endswith('/c1/events/e1' if 'event_id' in arguments else '/c1')
    finally:
        await control.close()
        await desktop.close_agent_jobs()
