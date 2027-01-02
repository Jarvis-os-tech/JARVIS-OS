"""Workspace consent at model boundaries, without audio, network or desktop access."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from google.genai import types

from control import Config, Executor, Result, planner
from control.nlu import NLUEngine, task_allows_awareness
from control.skills import ControlSkills
from kernel import awareness, workspace_observer
from kernel.agent import LiveVoice


def domain(name, args):
    return {'domain': 'desktop', 'tool_name': name, 'arguments_json': json.dumps(args)}


@pytest.mark.parametrize('action,text,allowed', [
    ('read_terminal', 'Explain the selected terminal output.', False),
    ('read_selection', 'Explain the selected terminal output.', True),
    ('read_terminal', 'Please read the selected text in my terminal.', False),
    ('read_selection', 'Please read the selected text in my terminal.', True),
    ('read_selection', 'Read my terminal output, not my selection.', False),
    ('read_selection', 'Explain selection.', False),
    ('read_selection', 'What does selection mean?', False),
    ('read_terminal', 'Why did the command in my terminal fail?', True),
    ('resume', 'Start watching.', False),
    ('read_selection', 'Read the selected file.', False),
    ('read_selection', 'Read "explain my selected text".', False),
    ('read_selection', 'What does the selection tool do?', False),
    ('read_selection', 'What does the highlighted text mean?', True),
    ('read_selection', 'Jarvis, could you please summarize what I selected?', True),
    ('read_terminal', 'Inspect the terminal settings.', False),
    ('read_terminal', 'Explain terminal output redirection.', False),
    ('read_terminal', 'Read my terminal output only if I say yes.', False),
    ('read_terminal', 'Read my terminal output but keep it local.', False),
    ('read_terminal', 'What is selected?', False),
    ('read_terminal', '', False),
    ('read_terminal', 'Why did my terminal command fail?', True),
    ('read_terminal', 'Could you show me the shell output?', True),
    ('read_terminal', 'Read my terminal.', True),
    ('pause', 'Please do not pause workspace observation.', False),
    ('resume', 'Don’t resume observation!', False),
    ('resume', 'How do I enable workspace awareness?', False),
    ('resume', 'Start watching a movie.', False),
    ('resume', 'Resume workspace observation, please.', True),
    ('pause', 'Jarvis, stop watching my workspace.', True),
])
def test_request_matches_exact_workspace_action(action, text, allowed):
    calls = [('workspace_awareness', {'action': action})]
    if action == 'read_terminal':
        calls.append(('read_terminal', {}))
    for name, args in calls:
        assert NLUEngine.validate_tool_intent(name, args, text)[0] is allowed
        assert NLUEngine.validate_tool_intent('execute_domain_tool', domain(name, args), text)[0] is allowed


@pytest.mark.parametrize('name,args', [
    ('read_terminal', {}), ('workspace_awareness', {'action': 'resume'}),
    ('workspace_awareness', {'action': 'pause'}),
    ('inspect_screen', {}), ('read_screen', {}), ('gui_observe_desktop', {}),
])
def test_deferred_tasks_cannot_carry_workspace_authority(name, args):
    step = {'tool': 'execute_domain_tool', 'args': domain(name, args)}
    task = {'description': 'later', 'plan_json': json.dumps({'steps': [step]})}
    assert not task_allows_awareness(name, args)
    assert not task_allows_awareness('start_task', task)
    assert not NLUEngine.validate_tool_intent('execute_domain_tool', domain('start_task', task), 'read my terminal')[0]


@pytest.mark.parametrize('name,args,text,allowed', [
    ('inspect_screen', {}, 'What is on my screen?', True),
    ('read_screen', {}, 'Read my terminal output', False),
    ('inspect_screen', {}, 'Explain my selected text', False),
    ('inspect_screen', {}, 'Do not read my screen.', False),
    ('inspect_screen', {}, 'Read the screen but keep it local', False),
    ('inspect_screen', {}, 'Inspect the active window', False),
    ('inspect_screen', {'region': 'active'}, 'Inspect the active window', True),
    ('read_screen', {'target': 'activewindow'}, 'Read my active window.', True),
    ('read_screen', {'target': 'screen'}, 'Read my active window.', False),
    ('gui_observe_desktop', {}, 'What windows are open?', False),
    ('gui_observe_desktop', {}, 'Describe my screen.', True),
])
def test_screen_consent_is_separate_and_region_bound(name, args, text, allowed):
    assert NLUEngine.validate_tool_intent(name, args, text)[0] is allowed
    assert NLUEngine.validate_tool_intent('execute_domain_tool', domain(name, args), text)[0] is allowed



@pytest.mark.parametrize('name,args,text,allowed', [
    ('control_vision_mode', {'mode': 'screen', 'action': 'start'}, 'Look at this and describe what you see.', False),
    ('control_vision_mode', {'mode': 'screen', 'action': 'start'}, 'Start streaming my screen.', True),
    ('control_vision_mode', {'mode': 'camera', 'action': 'start'}, 'Switch to camera.', True),
    ('control_vision_mode', {'mode': 'camera', 'action': 'start'}, 'Start streaming my screen.', False),
    ('control_vision_mode', {'mode': 'screen', 'action': 'start'}, 'Switch to camera.', False),
    ('control_vision_mode', {'mode': 'camera', 'action': 'status'}, 'What is the camera status?', True),
    ('control_vision_mode', {'mode': 'screen', 'action': 'stop'}, 'Stop sharing my screen.', True),
    ('control_vision_mode', {'mode': 'off', 'action': 'stop'}, 'Do not stop looking.', False),
    ('control_vision_mode', {'mode': 'camera', 'action': 'start'}, 'Start camera streaming, then inspect my screen.', False),
    ('capture_camera_frame', {}, 'Look at this and describe what you see.', False),
    ('capture_camera_frame', {}, 'Look at the camera.', True),
    ('capture_vision_widget', {'source': 'camera'}, 'Describe my screen.', False),
    ('capture_vision_widget', {'source': 'screen'}, 'Describe my screen.', True),
    ('camera_view', {'action': 'inspect'}, 'Describe my webcam.', True),
])
def test_vision_consent_separates_source_and_streaming(name, args, text, allowed):
    assert NLUEngine.validate_tool_intent(name, args, text)[0] is allowed
    if name == 'control_vision_mode':
        assert NLUEngine.validate_tool_intent('execute_domain_tool', domain(name, args), text)[0] is allowed


@pytest.mark.parametrize('name,args', [
    ('control_vision_mode', {'mode': 'camera', 'action': 'start'}),
    ('capture_camera_frame', {}),
    ('capture_vision_widget', {'source': 'screen'}),
    ('camera_view', {'action': 'inspect'}),
])
def test_deferred_tasks_cannot_carry_vision_consent(name, args):
    step = {'tool': 'execute_domain_tool', 'args': domain(name, args)}
    task = {'description': 'later', 'plan_json': json.dumps({'steps': [step]})}
    assert not task_allows_awareness(name, args)
    assert not task_allows_awareness('start_task', task)
    assert not NLUEngine.validate_tool_intent('start_task', task, 'Start streaming my camera.')[0]

@pytest.fixture
def attached_pane(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    window = {'address': '0x1', 'pid': 42, 'identity': 'window-start'}
    monkeypatch.setattr(workspace_observer, 'active_window', lambda: window)
    monkeypatch.setattr(workspace_observer, 'process', lambda _: (1, 'window-start'))
    monkeypatch.setattr(workspace_observer, '_attached_pane', lambda _: '%5')
    monkeypatch.setattr(workspace_observer, 'bounded', lambda *args: b'false')
    awareness.write_snapshot('workspace', {
        'status': 'available', 'locked': False, 'paused': False, 'active_window': window,
        'terminal': {'status': 'available', 'text': 'earlier line\ncurrent line', 'pane_id': '%5'},
    })


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['paused', 'locked', 'unknown', 'target', 'invalid_lines', 'none'])
async def test_control_model_read_cannot_fall_back_to_arbitrary_pane(attached_pane, monkeypatch, change):
    args = {'lines': 1, 'target': '%5'}
    if change == 'paused':
        workspace_observer.paused_marker(awareness.awareness_root() / 'paused', create=True)
    elif change in ('locked', 'unknown'):
        monkeypatch.setattr(workspace_observer, 'bounded', lambda *args: b'true' if change == 'locked' else None)
    elif change == 'target':
        args['target'] = '%6'
    elif change == 'invalid_lines':
        args['lines'] = 0
    skills = ControlSkills(Config())
    skills.executor._tool_read_terminal = Mock(return_value=Result(True, 'other pane'))
    try:
        output = await skills.execute('read_terminal', args)
        skills.executor._tool_read_terminal.assert_not_called()
        assert ('current line' in output) is (change == 'none')
        assert output.startswith('ERROR:') is (change != 'none')
        assert 'earlier line' not in output
        _, receipt = await skills.hold_for_confirmation_with_id('read_terminal', args)
        assert receipt is None and skills.executor.pending is None
    finally:
        await skills.close()


@pytest.mark.parametrize('text,allowed', [('read my terminal output', True), ('read my selected text', False)])
def test_typed_planner_uses_only_requested_current_output(attached_pane, monkeypatch, text, allowed):
    config = Config()
    monkeypatch.setenv(config.api_key_env, 'test-only')
    monkeypatch.setattr(planner, '_system_prompt', lambda _: '')
    call = {'id': 'read', 'function': {'name': 'read_terminal', 'arguments': '{}'}}
    chat = Mock(side_effect=[{'choices': [{'message': {'tool_calls': [call]}}]},
                             {'choices': [{'message': {'content': 'finished'}}]}])
    monkeypatch.setattr(planner, '_chat', chat)
    executor = Executor(config)
    executor._tool_read_terminal = Mock(return_value=Result(True, 'other pane'))
    turn = planner.Planner(config, executor).think(text)
    assert not turn.error
    assert ('current line' in str(chat.call_args.args[0])) is allowed
    executor._tool_read_terminal.assert_not_called()
    assert executor.call('read_terminal', {'target': 'Work:1.1'}).output == 'other pane'


@pytest.mark.parametrize('wrapped', [False, True])
@pytest.mark.parametrize('text,allowed', [
    ('Please type "hello world" in my editor', True),
    ('Please type "something else" in my editor', False),
])
def test_typed_planner_requires_the_requested_literal(monkeypatch, wrapped, text, allowed):
    config = Config()
    monkeypatch.setenv(config.api_key_env, 'test-only')
    monkeypatch.setattr(planner, '_system_prompt', lambda _: '')
    name = 'execute_domain_tool' if wrapped else 'type_text'
    args = domain('type_text', {'text': 'hello world'}) if wrapped else {'text': 'hello world'}
    call = {'id': 'type', 'function': {'name': name, 'arguments': json.dumps(args)}}
    monkeypatch.setattr(planner, '_chat', Mock(side_effect=[
        {'choices': [{'message': {'tool_calls': [call]}}]},
        {'choices': [{'message': {'content': 'finished'}}]},
    ]))
    executor = Executor(config)
    executor.call = Mock(return_value=Result(True, 'dispatched'))
    turn = planner.Planner(config, executor).think(text)
    assert executor.call.called is allowed
    assert ('Literal typing requires' in turn.reply) is not allowed


def test_typed_prompt_uses_only_allowlisted_metadata(attached_pane, monkeypatch):
    config = Config()
    monkeypatch.setenv(config.api_key_env, 'test-only')
    monkeypatch.setattr(planner.capabilities, 'manifest', lambda: '')
    window = {'class': 'foot', 'title': 'confidential title'}
    monkeypatch.setattr(planner.capabilities, '_run', lambda argv: json.dumps(window if argv[-1] == 'activewindow' else []))
    chat = Mock(return_value={'choices': [{'message': {'content': 'done'}}]})
    monkeypatch.setattr(planner, '_chat', chat)
    for status in ('available', 'paused'):
        data = awareness.read_snapshot('workspace')['data']
        data.update(active_window=window, status=status, paused=status == 'paused')
        awareness.write_snapshot('workspace', data)
        assert planner.Planner(config, Executor(config)).think('What is the volume?').reply == 'done'
        prompt = chat.call_args.args[0][0]['content']
        assert 'confidential title' not in prompt and 'current line' not in prompt
        assert ('"app_class":"foot"' in prompt) is (status == 'available')


@pytest.mark.parametrize('change', ['pause', 'replace', 'expire', 'lock', 'focus'])
@pytest.mark.parametrize('previously_sent', [False, True])
def test_typed_planner_rechecks_private_history(attached_pane, monkeypatch, change, previously_sent):
    config = Config()
    monkeypatch.setenv(config.api_key_env, 'test-only')
    monkeypatch.setattr(planner.capabilities, 'manifest', lambda: '')
    executor = Executor(config)
    read = {'id': 'read', 'function': {'name': 'read_terminal'}}
    other = {'id': 'other', 'function': {'name': 'system_query'}}
    sent = []

    def chat(messages, *args):
        sent.append(json.dumps(messages))
        calls = [read] if len(sent) == 1 else []
        if not previously_sent or len(sent) > 1:
            calls.append(other)
        return {'choices': [{'message': {'tool_calls': calls}}]}

    def revoke(*args):
        if change == 'pause':
            workspace_observer.paused_marker(awareness.awareness_root() / 'paused', create=True)
        elif change == 'replace':
            data = awareness.read_snapshot('workspace')['data']
            data['terminal']['text'] = 'replacement text'
            awareness.write_snapshot('workspace', data)
        elif change == 'expire':
            now = awareness.time.time()
            monkeypatch.setattr(awareness, 'time', SimpleNamespace(time=lambda: now + 6))
        elif change == 'lock':
            monkeypatch.setattr(workspace_observer, 'bounded', lambda *args: b'true')
        else:
            monkeypatch.setattr(workspace_observer, 'active_window', lambda: None)
        return Result(True, 'done')

    monkeypatch.setattr(planner, '_chat', chat)
    monkeypatch.setattr(executor, 'call', revoke)
    turn = planner.Planner(config, executor).think('Read my terminal output')
    assert 'fresh read' in turn.reply and not turn.error
    assert len(sent) == 1 + previously_sent
    assert ('current line' in sent[-1]) is previously_sent
    assert 'replacement text' not in str(sent)


@pytest.mark.parametrize('text,allowed', [('Read my terminal output', False), ('Read my screen', True)])
def test_typed_screen_read_requires_explicit_request(monkeypatch, text, allowed):
    config = Config()
    monkeypatch.setenv(config.api_key_env, 'test-only')
    monkeypatch.setattr(planner.capabilities, 'manifest', lambda: '')
    call = {'id': 'screen', 'function': {'name': 'read_screen'}}
    chat = Mock(side_effect=[{'choices': [{'message': {'tool_calls': [call]}}]},
                             {'choices': [{'message': {'content': 'finished'}}]}])
    monkeypatch.setattr(planner, '_chat', chat)
    executor = Executor(config)
    executor.call = Mock(return_value=Result(True, 'private pixels'))
    turn = planner.Planner(config, executor).think(text)
    assert not turn.error and executor.call.called is allowed
    assert ('private pixels' in str(chat.call_args.args[0])) is allowed


@pytest.mark.asyncio
async def test_legacy_screen_requires_current_consent_and_forbids_replay():
    skills = SimpleNamespace(execute=AsyncMock(return_value={'text_content': 'private pixels'}))
    voice = LiveVoice(None, skills=skills)
    session = SimpleNamespace(send_tool_response=AsyncMock())

    async def invoke(text, identifier):
        await submit_bar(voice, session, text)
        call = types.FunctionCall(id=identifier, name='inspect_screen', args={})
        await voice.handle(types.LiveServerMessage(tool_call=types.LiveServerToolCall(function_calls=[call])), session)
        await asyncio.gather(*voice.tool_tasks.values())
        return session.send_tool_response.call_args.kwargs['function_responses'].response

    assert 'error' in await invoke('Read my terminal output', 'denied')
    skills.execute.assert_not_awaited()
    assert 'private pixels' in str(await invoke('Read my screen', 'allowed'))
    assert 'private pixels' not in str(await invoke('What is open?', 'allowed'))
    skills.execute.assert_awaited_once()


@pytest.fixture(params=['direct', 'domain', 'router'])
def legacy_provider(request, attached_pane):
    route = request.param
    name, args = 'workspace_awareness', {'action': 'read_selection'}
    skills = SimpleNamespace(declarations=[], execute=AsyncMock(return_value={'text': 'private result'}),
                             resolve_domain_call=Mock(return_value=(name, args)))
    voice = LiveVoice(None, skills=skills)
    session = SimpleNamespace(send_tool_response=AsyncMock())
    if route == 'domain':
        name, args = 'execute_domain_tool', domain(name, args)
    elif route == 'router':
        voice.tool_router = SimpleNamespace(route=AsyncMock(return_value=[{'name': name, 'arguments': args}]))
        name, args = 'route_local_command', {'command': 'read my selection'}

    async def invoke(identity):
        call = types.FunctionCall(id=identity, name=name, args=args)
        await voice.handle(types.LiveServerMessage(tool_call=types.LiveServerToolCall(function_calls=[call])), session)
        await asyncio.gather(*voice.tool_tasks.values())
        return session.send_tool_response.call_args.kwargs['function_responses'].response

    return voice, skills, session, invoke


@pytest.mark.asyncio
async def test_legacy_provider_uses_current_speech_not_model_command(legacy_provider):
    voice, skills, _, invoke = legacy_provider
    assert 'error' in await invoke('no-transcript')
    skills.execute.assert_not_awaited()
    await voice.handle(types.LiveServerMessage(server_content=types.LiveServerContent(
        input_transcription=types.Transcription(text='Read my selection.'))))
    assert 'private result' in str(await invoke('permitted'))
    assert voice.session_state.snapshot()['pending_tool_calls'] == 0
    assert 'private result' not in str(voice.tool_responses)
    await voice.handle(types.LiveServerMessage(server_content=types.LiveServerContent(turn_complete=True)))
    assert 'private result' not in str(await invoke('permitted'))
    assert 'error' in await invoke('next-turn')
    skills.execute.assert_awaited_once_with('workspace_awareness', {'action': 'read_selection'})


async def submit_bar(voice, session, text, data=b''):
    item = {'text': text, 'data': data, 'mime': 'image/png'}
    voice.skills.test_bar = SimpleNamespace(pop=Mock(side_effect=[item, asyncio.CancelledError()]))
    session.send_client_content = AsyncMock()
    with pytest.raises(asyncio.CancelledError):
        await voice.send_input_bar(session)
    session.send_client_content.assert_awaited_once()


@pytest.mark.asyncio
async def test_legacy_typed_and_attachment_turns_replace_previous_consent(legacy_provider):
    voice, skills, session, invoke = legacy_provider
    await voice.handle(types.LiveServerMessage(server_content=types.LiveServerContent(
        input_transcription=types.Transcription(text='Read my selection.'))))
    await submit_bar(voice, session, 'Do not read my selection.')
    assert 'error' in await invoke('typed-denial')
    skills.execute.assert_not_awaited()
    await submit_bar(voice, session, 'Read my selection.')
    assert 'private result' in str(await invoke('typed-consent'))
    await submit_bar(voice, session, '', b'image')
    assert 'error' in await invoke('attachment')
    skills.execute.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['suffix', 'interrupt', 'same-text-new-turn', 'revoked', 'replaced'])
async def test_legacy_queued_private_delivery_requires_unchanged_request(legacy_provider, change):
    voice, _, session, invoke = legacy_provider

    async def transcribe(text):
        await voice.handle(types.LiveServerMessage(server_content=types.LiveServerContent(
            input_transcription=types.Transcription(text=text))))

    await transcribe('Read my selection.')
    waiting = asyncio.Event()
    acquire = voice.send_lock.acquire

    async def blocked(*args):
        waiting.set()
        return await acquire(*args)

    await acquire()
    voice.send_lock.acquire = blocked
    pending = asyncio.create_task(invoke('delayed'))
    try:
        await asyncio.wait_for(waiting.wait(), 1)
        if change == 'suffix':
            await transcribe(' Actually, do not share it.')
        elif change == 'revoked':
            workspace_observer.paused_marker(awareness.awareness_root() / 'paused', create=True)
        elif change == 'replaced':
            data = awareness.read_snapshot('workspace')['data']
            data['selection'] = {'status': 'available', 'text': 'new text'}
            awareness.write_snapshot('workspace', data)
        else:
            voice.interrupt_audio()
            if change == 'same-text-new-turn':
                await transcribe('Read my selection.')
        session.send_tool_response.assert_not_awaited()
    finally:
        voice.send_lock.release()
    result = await pending
    assert 'error' in result and 'private result' not in str(result)
    assert voice.session_state.snapshot()['pending_tool_calls'] == 0


@pytest.mark.asyncio
async def test_legacy_slow_delivery_probe_refuses_without_stalling_transport(legacy_provider, monkeypatch):
    voice, _, session, invoke = legacy_provider
    await submit_bar(voice, session, 'Read my selection.')
    monkeypatch.setattr('kernel.agent.current_workspace', Mock(side_effect=TimeoutError))
    response = await invoke('timeout')
    assert 'error' in response and 'private result' not in str(response)
    await submit_bar(voice, session, 'Do not read my selection.')
