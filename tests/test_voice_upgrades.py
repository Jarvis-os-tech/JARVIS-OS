"""Focused tests for Groq reasoner, SpeakerFocus, residual echo gate, and Gemini 4 Live."""
import asyncio
import json
import math
import struct
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from voice.daemon import LiveVoice, live_config
from voice.echo import _aec_links_active, monitor_properties
from voice.playback import Playback
from voice.reasoner import REASON_TOOL_DECLARATION, GroqReasoner, retry_delay
from voice.speaker_focus import guest_mode_toggle
from voice.speech import PlaybackReference, SpeechTurnGate


def _pcm(amp: int, frames: int = 1) -> bytes:
    return struct.pack(f'<{320 * frames}h', *([amp] * (320 * frames)))


def test_live_config_supports_gemini_4_live_and_proactivity():
    cfg = live_config(
        voice='Aoede',
        tools=[{'function_declarations': [REASON_TOOL_DECLARATION]}],
        config=NS(model='gemini-4-live'),
    )
    assert 'thinking_config' not in cfg
    assert cfg['proactivity'] == {'proactive_audio': True}
    assert cfg['context_window_compression'] == {'sliding_window': {}}
    assert cfg['tools'][0]['function_declarations'][0]['behavior'] == 'NON_BLOCKING'


def test_retry_delay_parses_seconds_and_bounds():
    assert retry_delay(None) == 60.0
    assert retry_delay('15') == 15.0
    assert retry_delay('0.1') == 1.0
    assert retry_delay('999') == 300.0


@pytest.mark.asyncio
async def test_groq_reasoner_429_cooldown_and_failover(monkeypatch):
    reservations = []
    monkeypatch.setattr('control.budget.reserve', lambda *route: reservations.append(route))
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers['authorization'])
        if request.headers['authorization'] == 'Bearer k1':
            return httpx.Response(429, headers={'retry-after': '120'})
        return httpx.Response(
            200,
            json={'choices': [{'message': {'content': 'Use binary search.'}}]},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        reasoner = GroqReasoner(('k1', 'k2'), client=client)
        res = await reasoner('How should I search a sorted array?')
        assert res == {'output': 'Use binary search.'}
        assert calls == ['Bearer k1', 'Bearer k2']
        assert reasoner.rate_limits == 1
        assert reasoner.ready['k1'] > 0
        # Subsequent call skips rate-limited k1 immediately
        calls.clear()
        res2 = await reasoner('Second question')
        assert res2 == {'output': 'Use binary search.'}
        assert calls == ['Bearer k2']
        assert reservations == [('groq', 'openai/gpt-oss-20b')] * 3


@pytest.mark.asyncio
async def test_groq_reasoner_401_marks_unauthorized(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setattr('control.budget.reserve', Mock())
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(401))
    ) as client:
        reasoner = GroqReasoner(('bad-key',), client=client)
        res = await reasoner('hello')
        assert res == {'error': 'Reasoning unavailable'}
        assert reasoner.unauthorized is True
        assert math.isinf(reasoner.ready['bad-key'])


@pytest.mark.asyncio
async def test_handle_tools_dispatches_reason_with_when_idle():
    voice = LiveVoice(Playback('default'))
    voice._reply_authorized = True
    voice.connected = True
    voice.reasoner = AsyncMock(return_value={'output': '42 is the answer.'})

    sent = []

    async def send_tool_response(**kwargs):
        sent.append(kwargs)

    session = NS(send_tool_response=send_tool_response)
    voice._session = session
    tool_call = NS(function_calls=[NS(id='call-1', name='reason', args={'question': 'What is 6*7?'})])

    await voice.handle_tools(tool_call, session)
    assert voice._reason_task is not None
    await voice._reason_task
    assert len(sent) == 1
    fr = sent[0]['function_responses']
    assert fr.id == 'call-1'
    assert fr.name == 'reason'
    assert fr.response == {'output': '42 is the answer.'}
    assert str(fr.scheduling).endswith('WHEN_IDLE')


def test_guest_mode_toggle_phrases():
    assert guest_mode_toggle('include my friend please', False) == (True, False)
    assert guest_mode_toggle('only listen to me now', True) == (False, True)
    assert guest_mode_toggle('stop listening to others', True) == (False, False)
    assert guest_mode_toggle('what is the weather', True) == (True, False)


@pytest.mark.asyncio
async def test_ipc_guest_mode_command():
    from voice.ipc import ControlServer

    voice = LiveVoice(Playback('default'))
    server = ControlServer(status_provider=voice.status, guest_mode_cb=voice.set_guest_mode)
    res_on = json.loads(await server._dispatch(json.dumps({'command': 'guest_mode', 'action': 'on'})))
    assert res_on['status'] == 'ok'
    assert res_on['guest_mode'] is True
    assert voice.guest_mode is True
    res_off = json.loads(await server._dispatch(json.dumps({'command': 'guest_mode', 'action': 'off'})))
    assert res_off['status'] == 'ok'
    assert res_off['guest_mode'] is False
    assert voice.guest_mode is False


def test_residual_echo_gate_mutes_near_copy_before_vad():
    ref = PlaybackReference()
    # Create a 24 kHz sine wave and feed it to PlaybackReference
    samples_24k = [int(12000 * math.sin(2 * math.pi * 440 * i / 24000)) for i in range(4800)]
    ref.add(struct.pack(f'<{len(samples_24k)}h', *samples_24k), now=1.0)

    # Create matching 16 kHz capture frame (same 440 Hz sine wave)
    samples_16k = [int(12000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(320)]
    echo_pcm = struct.pack('<320h', *samples_16k)

    detector = MagicMock(return_value=0.95)
    detector.fresh_prediction = True
    gate = SpeechTurnGate(detector=detector, trigger_frames=1, reference=ref, echo_threshold=0.95)
    frame = gate.process(echo_pcm, now=1.1)
    assert frame.opened is False
    assert gate.active is False
    assert gate.suppressed_echo_frames == 1
    assert frame.pcm == bytes(640)


def test_monitor_properties_and_aec_link_verification():
    props = monitor_properties('mic', 'spk', 'aec')
    assert props['aec.args']['webrtc.noise_suppression'] is True
    graph = [
        {'type': 'PipeWire:Interface:Node', 'id': 10, 'info': {'props': {'node.name': 'mic'}}},
        {'type': 'PipeWire:Interface:Node', 'id': 20, 'info': {'props': {'node.name': 'spk'}}},
        {'type': 'PipeWire:Interface:Node', 'id': 30, 'info': {'props': {'node.name': 'aec_capture'}}},
        {'type': 'PipeWire:Interface:Node', 'id': 40, 'info': {'props': {'node.name': 'aec_reference'}}},
        {'type': 'PipeWire:Interface:Link', 'id': 50, 'info': {'state': 'paused', 'output-node-id': 10, 'input-node-id': 30}},
        {'type': 'PipeWire:Interface:Link', 'id': 51, 'info': {'state': 'active', 'output-node-id': 20, 'input-node-id': 40}},
    ]
    assert _aec_links_active(graph, 'mic', 'spk', 'aec') is True
    assert _aec_links_active(graph[:-1], 'mic', 'spk', 'aec') is False
