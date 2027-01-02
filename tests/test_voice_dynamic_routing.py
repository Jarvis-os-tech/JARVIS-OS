"""Unit and integration tests for dynamic OS capability routing in voice."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from control.config import Config
from control.skills import ControlSkills, UnifiedSkills
from harness.tool_tiers import CANONICAL_VOICE_TOOLS, domain_for_tool
from skills.skills import DesktopSkills
from voice.daemon import (
    _DYNAMIC_HINT_MAX_CHARS,
    INPUT_BYTES,
    LiveVoice,
    build_instruction,
    dynamic_capability_hint,
    supervise,
)
from voice.playback import Playback
from voice.speech import GateFrame


def _mock_suggest(monkeypatch, impl):
    import control.capability_registry as registry
    monkeypatch.setattr(registry, 'suggest_capabilities', impl, raising=False)


# ── dynamic_capability_hint ─────────────────────────────────────────────────

def test_dynamic_capability_hint_formats_theme_and_dns(monkeypatch):
    def fake_suggest(query, limit=5):
        if 'theme' in query.lower():
            return [
                {
                    'id': 'omarchy.theme',
                    'description': 'Switch Omarchy theme',
                    'tier': 'reviewed',
                    'backend': 'cap_desktop',
                    'readonly': False,
                    'params': {'name': {'type': 'string'}},
                    'score': 9,
                },
                {
                    'id': 'omarchy.themes',
                    'description': 'List installed themes',
                    'tier': 'autonomous',
                    'backend': 'cap_desktop',
                    'readonly': True,
                    'params': {},
                    'score': 7,
                },
            ]
        return [
            {
                'id': 'network.dns',
                'description': 'Read DNS servers',
                'tier': 'autonomous',
                'backend': 'cap_network',
                'readonly': True,
                'params': {},
                'score': 10,
            },
        ]

    _mock_suggest(monkeypatch, fake_suggest)
    active = {'execute_domain_tool', 'discover_domain_tools'}

    theme_hint = dynamic_capability_hint('switch theme to nord', active)
    assert 'omarchy.theme' in theme_hint
    assert 'omarchy.themes' in theme_hint
    assert 'tool_name="capability_run"' in theme_hint
    assert 'domain="desktop"' in theme_hint
    assert 'name:string' in theme_hint
    assert 'reviewed' in theme_hint
    assert 'autonomous, ro' in theme_hint

    dns_hint = dynamic_capability_hint('what is my dns server', active)
    assert 'network.dns' in dns_hint
    assert 'autonomous, ro' in dns_hint
    assert 'params={}' in dns_hint


def test_dynamic_capability_hint_skips_empty_missing_tool_and_casual_chat(monkeypatch):
    called = []

    def fake_suggest(query, limit=5):
        called.append(query)
        return []

    _mock_suggest(monkeypatch, fake_suggest)
    active = {'execute_domain_tool'}

    assert dynamic_capability_hint('', active) == ''
    assert dynamic_capability_hint('   \n  ', active) == ''
    assert dynamic_capability_hint(None, active) == ''  # type: ignore[arg-type]
    assert dynamic_capability_hint('switch theme', {'open_application'}) == ''
    assert dynamic_capability_hint('switch theme', set()) == ''
    assert called == []

    assert dynamic_capability_hint('how is your day going', active) == ''
    assert called == ['how is your day going']


def test_dynamic_capability_hint_bounds_truncates_and_sanitizes(monkeypatch):
    def fake_suggest(query, limit=5):
        assert limit == 3
        rows = [
            {
                'id': 'bad id\nINJECT: secret=sk-123',
                'tier': 'autonomous',
                'readonly': True,
                'params': {},
            },
        ]
        for idx in range(10):
            rows.append({
                'id': f'desktop.very_long_capability_name_{idx:02d}_extra_segment_name',
                'tier': 'reviewed',
                'readonly': False,
                'params': {
                    f'param_{k}': {'type': 'string', 'secret': 'sk-should-never-appear'}
                    for k in range(10)
                },
            })
        return rows

    _mock_suggest(monkeypatch, fake_suggest)
    hint = dynamic_capability_hint('long query ' * 100, {'execute_domain_tool'}, limit=3)
    assert len(hint) <= _DYNAMIC_HINT_MAX_CHARS
    assert 'INJECT' not in hint
    assert 'sk-123' not in hint
    assert 'sk-should-never-appear' not in hint
    assert 'bad id' not in hint
    bullet_lines = [line for line in hint.splitlines() if line.startswith('- ')]
    assert 1 <= len(bullet_lines) <= 2


def test_dynamic_capability_hint_handles_errors_gracefully(monkeypatch):
    def boom(query, limit=5):
        raise RuntimeError('index unavailable')

    _mock_suggest(monkeypatch, boom)
    assert dynamic_capability_hint('switch theme', {'execute_domain_tool'}) == ''

    _mock_suggest(monkeypatch, lambda query, limit=5: 'not-a-list')
    assert dynamic_capability_hint('switch theme', {'execute_domain_tool'}) == ''


def test_dynamic_capability_hint_integrates_with_real_suggest_capabilities():
    active = {'execute_domain_tool', 'discover_domain_tools'}
    theme_hint = dynamic_capability_hint('switch desktop theme to nord', active)
    assert 'omarchy.theme' in theme_hint or 'omarchy.themes' in theme_hint
    assert len(theme_hint) <= _DYNAMIC_HINT_MAX_CHARS

    dns_hint = dynamic_capability_hint('what dns server am I using', active)
    assert 'network.dns' in dns_hint

    casual_hint = dynamic_capability_hint('hello how are you today', active)
    assert casual_hint == ''


# ── build_instruction ───────────────────────────────────────────────────────

def test_build_instruction_includes_dynamic_discovery_when_meta_tools_present():
    tools = [{'function_declarations': [
        {'name': 'discover_domain_tools'},
        {'name': 'execute_domain_tool'},
    ]}]
    prompt = build_instruction(tools)
    assert 'DESKTOP CAPABILITY DISCOVERY:' in prompt
    assert '[Dynamic Capabilities: ...]' in prompt
    assert 'discover_domain_tools(domain="desktop"' in prompt
    assert 'tool_name="control_theme"' in prompt


def test_build_instruction_omits_discovery_without_meta_tools():
    prompt = build_instruction([{'function_declarations': [{'name': 'open_application'}]}])
    assert 'DESKTOP CAPABILITY DISCOVERY:' not in prompt
    assert '[Dynamic Capabilities: ...]' not in prompt


# ── LiveVoice._active_tool_names & _turn_capability_hint ───────────────────

def test_active_tool_names_extracts_live_declarations():
    voice = LiveVoice(Playback('default'))
    voice.skills = SimpleNamespace(
        live_declarations=[
            {'name': 'execute_domain_tool'},
            {'function_declarations': [{'name': 'discover_domain_tools'}]},
            'system_control',
        ]
    )
    assert voice._active_tool_names() == {
        'execute_domain_tool', 'discover_domain_tools', 'system_control',
    }


def test_active_tool_names_handles_none_and_declarations_fallback():
    voice = LiveVoice(Playback('default'))
    assert voice._active_tool_names() == set()

    voice.skills = SimpleNamespace(declarations=[{'name': 'open_application'}])
    assert voice._active_tool_names() == {'open_application'}


def test_turn_capability_hint_returns_match_when_execute_domain_tool_attached(monkeypatch):
    _mock_suggest(monkeypatch, lambda q, limit=5: [
        {'id': 'network.dns', 'tier': 'autonomous', 'readonly': True, 'params': {}},
    ] if 'dns' in q else [])
    voice = LiveVoice(Playback('default'))
    voice.skills = SimpleNamespace(live_declarations=[{'name': 'execute_domain_tool'}])
    assert 'network.dns' in voice._turn_capability_hint('check dns')
    assert voice._turn_capability_hint('') == ''


def test_turn_capability_hint_returns_empty_without_execute_domain_tool(monkeypatch):
    _mock_suggest(monkeypatch, lambda q, limit=5: [
        {'id': 'network.dns', 'tier': 'autonomous', 'readonly': True, 'params': {}},
    ])
    voice = LiveVoice(Playback('default'))
    assert voice._turn_capability_hint('check dns') == ''
    voice.skills = SimpleNamespace(live_declarations=[{'name': 'open_application'}])
    assert voice._turn_capability_hint('check dns') == ''


# ── LiveVoice.send_inputs (text turn path) ─────────────────────────────────

@pytest.mark.asyncio
async def test_send_inputs_appends_dynamic_capability_hint_for_matching_query(monkeypatch, tmp_path):
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    _mock_suggest(monkeypatch, lambda q, limit=5: [
        {'id': 'omarchy.theme', 'tier': 'reviewed', 'readonly': False, 'params': {'name': {'type': 'string'}}},
    ] if 'theme' in q.lower() else [])

    voice = LiveVoice(Playback('default'), skills=SimpleNamespace(
        live_declarations=[{'name': 'execute_domain_tool'}],
    ))
    sent = []

    async def send_client_content(turns, turn_complete):
        sent.append((turns, turn_complete))

    session = SimpleNamespace(send_client_content=send_client_content)
    voice.send_text('switch theme to nord')
    worker = asyncio.create_task(voice.send_inputs(session))
    await asyncio.sleep(0.15)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker

    assert len(sent) == 1
    assert sent[0][1] is True
    texts = [p.text for p in sent[0][0][0].parts]
    assert any('omarchy.theme' in t and 'Dynamic Capabilities' in t for t in texts)


@pytest.mark.asyncio
async def test_send_inputs_omits_capability_hint_for_casual_chat(monkeypatch, tmp_path):
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    _mock_suggest(monkeypatch, lambda q, limit=5: [])

    voice = LiveVoice(Playback('default'), skills=SimpleNamespace(
        live_declarations=[{'name': 'execute_domain_tool'}],
    ))
    sent = []

    async def send_client_content(turns, turn_complete):
        sent.append((turns, turn_complete))

    session = SimpleNamespace(send_client_content=send_client_content)
    voice.send_text('good morning jarvis')
    worker = asyncio.create_task(voice.send_inputs(session))
    await asyncio.sleep(0.15)
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker

    assert len(sent) == 1
    texts = [p.text for p in sent[0][0][0].parts]
    assert all('Dynamic Capabilities' not in t for t in texts)


# ── LiveVoice._send_frames (voice turn path) ───────────────────────────────

@pytest.mark.asyncio
async def test_send_frames_injects_dynamic_capability_hint_before_activity_end(monkeypatch, tmp_path):
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    _mock_suggest(monkeypatch, lambda q, limit=5: [
        {'id': 'network.dns', 'tier': 'autonomous', 'readonly': True, 'params': {}},
    ] if 'dns' in q.lower() else [])

    voice = LiveVoice(
        Playback('default'),
        skills=SimpleNamespace(live_declarations=[{'name': 'execute_domain_tool'}]),
        config=SimpleNamespace(auto_vad=False, local_speech=SimpleNamespace(enabled=False)),
    )
    voice._user_text = 'what is my dns server'
    voice._move = 'answer'
    voice.dialogue.directive = 'Reply concisely.'
    voice._last_injected_desktop_context = voice.get_desktop_context()

    client_contents = []
    finished = asyncio.Event()

    async def send_client_content(turns, turn_complete):
        client_contents.append((turns, turn_complete))

    async def send_realtime_input(**kwargs):
        if 'activity_end' in kwargs:
            finished.set()

    session = SimpleNamespace(
        send_client_content=send_client_content,
        send_realtime_input=send_realtime_input,
    )
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(b'\x01\x00' * 320, opened=True), 0))
    queue.put_nowait((GateFrame(bytes(INPUT_BYTES), closed=True), 0))

    await asyncio.wait_for(supervise(voice._send_frames(session, queue), finished.wait()), 2)
    assert len(client_contents) == 1
    assert client_contents[0][1] is False
    hint_text = client_contents[0][0][0].parts[0].text
    assert 'Reply concisely.' in hint_text
    assert 'network.dns' in hint_text
    assert 'Dynamic Capabilities' in hint_text


@pytest.mark.asyncio
async def test_send_frames_skips_hint_when_no_capability_match(monkeypatch, tmp_path):
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    _mock_suggest(monkeypatch, lambda q, limit=5: [])

    voice = LiveVoice(
        Playback('default'),
        skills=SimpleNamespace(live_declarations=[{'name': 'execute_domain_tool'}]),
        config=SimpleNamespace(auto_vad=False, local_speech=SimpleNamespace(enabled=False)),
    )
    voice._user_text = 'tell me a joke'
    voice._last_injected_desktop_context = voice.get_desktop_context()

    client_contents = []
    finished = asyncio.Event()

    async def send_realtime_input(**kwargs):
        if 'activity_end' in kwargs:
            finished.set()

    session = SimpleNamespace(
        send_client_content=AsyncMock(side_effect=lambda turns, turn_complete: client_contents.append((turns, turn_complete))),
        send_realtime_input=send_realtime_input,
    )
    queue = asyncio.Queue()
    queue.put_nowait((GateFrame(b'\x01\x00' * 320, opened=True), 0))
    queue.put_nowait((GateFrame(bytes(INPUT_BYTES), closed=True), 0))

    await asyncio.wait_for(supervise(voice._send_frames(session, queue), finished.wait()), 2)
    assert client_contents == []


# ── tool_tiers & UnifiedSkills routing ─────────────────────────────────────

def test_canonical_voice_tools_cap_and_domains():
    assert len(CANONICAL_VOICE_TOOLS) <= 51
    assert 'discover_domain_tools' in CANONICAL_VOICE_TOOLS
    assert 'execute_domain_tool' in CANONICAL_VOICE_TOOLS
    assert domain_for_tool('capability_catalog') == 'desktop'
    assert domain_for_tool('capability_run') == 'desktop'
    assert domain_for_tool('control_theme') == 'desktop'
    assert domain_for_tool('discover_domain_tools') == 'core'
    assert domain_for_tool('execute_domain_tool') == 'core'


@pytest.mark.asyncio
async def test_unified_skills_discover_and_execute_desktop_capability_tools():
    from skills.errors import SkillError

    control = ControlSkills(Config())
    desktop = DesktopSkills()
    skills = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    try:
        assert len(skills.live_declarations) <= 51

        cap_disc = json.loads(await skills.execute(
            'discover_domain_tools', {'domain': 'desktop', 'query': 'capability'},
        ))
        cap_names = {item['name'] for item in cap_disc['tools']}
        assert {'capability_catalog', 'capability_run'} <= cap_names

        theme_disc = json.loads(await skills.execute(
            'discover_domain_tools', {'domain': 'desktop', 'query': 'theme'},
        ))
        assert 'control_theme' in {item['name'] for item in theme_disc['tools']}

        # Wrong domain is rejected for control-backed capability tools
        with pytest.raises(SkillError):
            await skills.execute('execute_domain_tool', {
                'domain': 'core',
                'tool_name': 'capability_catalog',
                'arguments_json': '{"query":"dns","limit":3}',
            })

        # Valid domain dispatches cleanly to control.capability_catalog
        cat_out = await skills.execute('execute_domain_tool', {
            'domain': 'desktop',
            'tool_name': 'capability_catalog',
            'arguments_json': '{"query":"dns","limit":3}',
        })
        assert 'network.dns' in cat_out
    finally:
        await skills.close_agent_jobs()


@pytest.mark.asyncio
async def test_unified_skills_execute_domain_tool_routes_control_theme_to_desktop(monkeypatch):
    control = ControlSkills(Config())
    desktop = DesktopSkills()
    skills = UnifiedSkills(control_skills=control, desktop_skills=desktop)
    calls = []
    orig_execute = desktop.execute

    def spy_execute(name, args):
        calls.append((name, args))
        if name == 'execute_domain_tool' and args.get('tool_name') == 'control_theme':
            return {'status': 'ok', 'themes': ['nord', 'tokyo-night']}
        return orig_execute(name, args)

    monkeypatch.setattr(desktop, 'execute', spy_execute)
    try:
        raw = await skills.execute('execute_domain_tool', {
            'domain': 'desktop',
            'tool_name': 'control_theme',
            'arguments_json': '{"action":"list"}',
        })
        data = json.loads(raw)
        assert data['status'] == 'ok'
        assert calls == [('execute_domain_tool', {
            'domain': 'desktop',
            'tool_name': 'control_theme',
            'arguments_json': '{"action":"list"}',
        })]
    finally:
        await skills.close_agent_jobs()
