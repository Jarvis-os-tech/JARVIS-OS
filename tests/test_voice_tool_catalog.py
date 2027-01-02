import json

import pytest

from control.config import Config
from control.skills import ControlSkills, UnifiedSkills
from memory.skills import MemorySkills
from skills.skills import DesktopSkills
from voice.daemon import build_instruction


@pytest.mark.asyncio
async def test_voice_catalog_keeps_native_controls_and_specialist_discovery():
    control = ControlSkills(Config())
    memory = MemorySkills()
    desktop = DesktopSkills()
    skills = UnifiedSkills(memory_skills=memory, control_skills=control, desktop_skills=desktop)
    try:
        names = {tool['name'] for tool in skills.live_declarations}
        all_names = {tool['name'] for tool in skills.declarations}
        assert len(skills.live_declarations) <= 51
        assert len(skills.live_declarations) == len(names)
        assert {
            'system_control', 'open_application', 'press_key', 'manage_window',
            'control_wifi', 'control_bluetooth', 'control_notifications', 'control_night_light',
            'take_screenshot', 'clipboard', 'move_path', 'trash_path', 'manage_app_stage',
            'audio_list_devices', 'audio_set_device', 'control_display', 'screen_record',
            'recent_files', 'enter_standby', 'open_input_bar', 'control_vision_mode',
            'parse_command_values', 'discover_domain_tools', 'execute_domain_tool', 'jarvis_follow_up',
            'show_openui',
        } <= names
        assert 'recall_conversation' not in names and 'recall_conversation' in all_names
        conversation = await skills.execute(
            'discover_domain_tools', {'domain': 'memory', 'query': 'recall conversation'})
        assert any(item['name'] == 'recall_conversation'
                   for item in json.loads(conversation)['tools'])
        assert 'yt_brain_status' in names
        assert 'run_in_terminal' in names
        assert 'show_widget' not in names and 'show_widget' in all_names
        moves = await skills.execute('discover_domain_tools', {'domain': 'desktop', 'query': 'move_window_to_workspace'})
        assert 'move_window_to_workspace' in {item['name'] for item in json.loads(moves)['tools']}
        widget = await skills.execute('discover_domain_tools', {'domain': 'core', 'query': 'show_widget'})
        assert 'show_widget' in {item['name'] for item in json.loads(widget)['tools']}
        # Overlapping legacy aliases are deduplicated from live_declarations but still executable
        for legacy in ('launch_app', 'web_search', 'open_page', 'remember', 'send_shortcut',
                       'file_operation', 'read_clipboard', 'write_clipboard', 'set_volume',
                       'linkedin_draft_post', 'start_harness_check', 'call_hermes_api'):
            assert legacy not in names
            assert legacy in all_names
        assert len(skills.live_declarations) < len(skills.declarations)
        assert len(json.dumps(skills.live_declarations)) < len(json.dumps(skills.declarations)) * .65
        assert 'github_connection_status' in all_names
        result = await skills.execute('discover_domain_tools', {'domain': 'github'})
        assert any(item['name'] == 'github_connection_status' for item in json.loads(result)['tools'])
        prompt = build_instruction([{'function_declarations': skills.live_declarations}])
        assert 'SPECIALIST CAPABILITIES' in prompt
        assert 'Do not perform discovery for an already attached everyday control' in prompt
        assert 'tool_name="control_theme"' in prompt
        assert 'Keep ordinary conversation and routine action results in speech' in prompt
        assert 'when the user asks for an on-screen visual' in prompt
        assert 'Do not add a second result card' in prompt
        openui = next(tool for tool in skills.live_declarations if tool['name'] == 'show_openui')
        assert 'Do not use it for routine spoken replies' in openui['description']
    finally:
        await skills.close_agent_jobs()
        await memory.close_agent_jobs()
