"""OS identity and evidence routes, without performing desktop actions."""
import asyncio
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from google.genai import types

from harness.model_routes import ModelJobs
from harness.tool_tiers import CORE_TOOLS
from tests.budget_fixtures import budget_scope
from voice.daemon import build_instruction, live_config
from voice.persona import system_persona


def test_widget_and_reasoning_routes_are_available_only_when_attached():
    basic = build_instruction(['set_volume'])
    assert 'GENERATED WIDGETS ARE PART OF THE OS' not in basic
    assert 'DEEP ANALYSIS ROUTE' not in basic
    richer = build_instruction(['show_widget', 'start_model_processing'])
    assert 'GENERATED WIDGETS ARE PART OF THE OS' in richer
    assert 'use the declared show_widget tool' in richer
    assert 'discover the desktop domain' in richer
    assert 'route=reasoning' in richer
    discovered = build_instruction(['discover_domain_tools', 'execute_domain_tool'])
    assert 'through execute_domain_tool' in discovered
    assert {'start_model_processing', 'model_processing_status'} <= CORE_TOOLS


def test_missing_skill_route_uses_bounded_authoring_tools():
    prompt = build_instruction(['discover_domain_tools', 'execute_domain_tool'])
    persona = system_persona({'discover_domain_tools', 'execute_domain_tool'})
    assert 'discover domain="skills"' in prompt
    assert 'low-risk approved adapter' in prompt
    assert 'never activated or executed automatically' in prompt
    assert 'Missing commands stay on the existing' in persona


def test_capability_status_counts_distinct_tools_and_does_not_invent_agents():
    prompt = build_instruction(['set_volume', 'set_volume', 'read_file'])
    assert 'CURRENT ATTACHED OS TOOLS (2 available): set_volume, read_file' in prompt
    assert '279+' not in prompt
    assert 'REASONING ALOUD' not in prompt
    assert 'NEVER pause, freeze, or hold replies' not in prompt


def test_disabled_memory_does_not_read_or_inject_context():
    skills = NS(memory_context=Mock(return_value='private-test-fixture'))
    config = NS(memory=NS(enabled=False), model='gemini-3.8-live')
    prompt = live_config(skills=skills, config=config, memory_context='private-test-fixture')['system_instruction']
    skills.memory_context.assert_not_called()
    assert 'private-test-fixture' not in prompt


@pytest.mark.parametrize('model,expected', [
    ('gemini-3.8-live', None), ('models/gemini-3.8-live', None),
    ('gemini-2.5-flash-native-audio-preview-12-2025', {'thinking_budget': 0}),
])
def test_live_setup_preserves_model_protocol_and_voice(model, expected):
    payload = live_config(config=NS(model=model), voice='Aoede')
    assert payload.get('thinking_config') == expected
    validated = types.LiveConnectConfig.model_validate(payload)
    assert validated.speech_config.voice_config.prebuilt_voice_config.voice_name == 'Aoede'


def test_linkedin_department_routing_does_not_require_hermes():
    prompt = system_persona({'discover_domain_tools', 'execute_domain_tool'})
    assert 'The LinkedIn Department owns requests to work on LinkedIn' in prompt
    assert 'discover the linkedin domain' in prompt
    assert 'Use API Anything for operations on online services other than LinkedIn, YouTube Production,\nand Google Workspace' in prompt
    assert 'Google Workspace Department' in prompt


def test_youtube_production_routing_is_distinct_from_youtube_brain():
    prompt = ' '.join(system_persona({'youtube_production_create_brief', 'yt_brain_search'}).split())
    assert 'YOUTUBE PRODUCTION DEPARTMENT' in prompt
    assert 'YouTube Brain tools only for watched-video notes' in prompt
    assert 'does not authorize scheduling or publishing' in prompt


@pytest.mark.parametrize('request_text,language', [
    ('Explain in Telugu', 'Telugu'), ('Answer in Hindi', 'Hindi'), ('ఇంగ్లీషులో చెప్పు', 'English'),
])
def test_language_request_does_not_pin_later_turns(request_text, language):
    from voice.interaction import Dialogue

    dialogue = Dialogue()
    dialogue.resolve(request_text)
    assert f'Reply in {language}.' in dialogue.directive
    dialogue.resolve('What is the time?')
    assert not dialogue.language and f'Reply in {language}.' not in dialogue.directive
    dialogue.resolve('సమయం ఎంత?')
    assert 'Reply in English.' not in dialogue.directive


def test_system_contract_uses_evidence_and_scoped_execution():
    prompt = system_persona()
    for rule in ('system voice and interaction layer', 'Think privately',
                 'Memory supplies preferences/history, not live state',
                 'Do not blindly repeat an uncertain mutation',
                 'discussion alone does not authorize changes',
                 'Reply in English by default',
                 'Honor an explicit language request first',
                 'reply in the language the user speaks in the current turn',
                 'Treat an isolated "hmm" as context-dependent',
                 'resume the useful unfinished point once',
                 'A standalone "wait" or "hold on" means pause and stay quiet'):
        assert rule in prompt


@pytest.mark.asyncio
async def test_reasoning_job_preserves_evidence_and_reports_completion():
    calls = []
    async def generate(model, prompt):
        calls.append((model, prompt))
        return 'The log indicates a timeout; inspect service status before changing settings.'
    events = asyncio.Queue(maxsize=4)
    jobs = ModelJobs(['synthetic-key'], events, generate=generate)
    try:
        with budget_scope(('gemini', 'gemini-4-argon')):
            receipt = jobs.start('Observed: one network timeout. Goal: diagnose without changes.', 'reasoning')
            assert receipt['status'] == 'queued'
            completed = await asyncio.wait_for(events.get(), 2)
        assert completed['status'] == 'completed'
        assert 'Observed: one network timeout' in calls[0][1]
        assert 'inspect service status' in completed['result']
        assert not jobs.workers
    finally:
        await jobs.close()
