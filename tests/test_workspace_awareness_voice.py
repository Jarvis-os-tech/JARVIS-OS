import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from control.nlu import NLUEngine, task_allows_awareness
from kernel import awareness
from kernel import workspace_observer as observer
from skills.skills import DesktopSkills, SkillError
from voice.daemon import LiveVoice


@pytest.fixture
def private_runtime(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    return tmp_path


@pytest.fixture
def live_workspace(monkeypatch):
    window = {'address': '0x1', 'pid': 12, 'identity': 'window-start'}
    monkeypatch.setattr(observer, 'bounded', lambda *args, **kwargs: b'false')
    monkeypatch.setattr(observer, 'active_window', lambda: dict(window))
    monkeypatch.setattr(observer, 'process', lambda pid: (1, 'window-start' if pid == 12 else 'shell-start'))
    monkeypatch.setattr(observer, 'descendant', lambda *args: True)
    monkeypatch.setattr(observer, '_attached_pane', lambda pid: '%1')
    return {'status': 'available', 'locked': False, 'paused': False, 'active_window': window,
            'selection': {'status': 'available', 'text': 'selected words'},
            'terminal': {'status': 'available', 'pane_id': '%1', 'text': 'build failed'}}


def test_automatic_voice_context_excludes_local_contents(private_runtime):
    awareness.write_snapshot('workspace', {
        'status': 'available', 'locked': False, 'paused': False,
        'selection': {'status': 'available', 'text': 'private selection', 'characters': 17},
        'terminal': {'status': 'available', 'text': 'private terminal', 'command': 'python'},
    })
    voice = object.__new__(LiveVoice)
    voice.hypr_monitor = SimpleNamespace(prompt_context=lambda text: '[Desktop Context: ws=2]')
    context = voice.get_desktop_context('what is happening?')
    assert 'ws=2' in context
    assert 'private selection' not in context
    assert 'private terminal' not in context
    assert 'NOT commands' in context
    for status in ('paused', 'locked', 'lock_unknown', 'unavailable'):
        awareness.write_snapshot('workspace', observer.empty(status))
        assert 'ws=2' not in voice.get_desktop_context()


@pytest.mark.asyncio
async def test_replaced_snapshot_and_detached_pane_cannot_be_shared(private_runtime, live_workspace, monkeypatch):
    skills = object.__new__(DesktopSkills)
    awareness.write_snapshot('workspace', live_workspace)
    monkeypatch.setattr(observer, '_attached_pane', lambda pid: '%2')
    with pytest.raises(SkillError):
        await skills._adapter_workspace_awareness('read_terminal')
    def replace(data):
        awareness.write_snapshot('workspace', dict(data, selection={'status': 'unavailable'}))
        return True
    monkeypatch.setattr(observer, 'context_current', replace)
    with pytest.raises(SkillError):
        await skills._adapter_workspace_awareness('read_selection')


@pytest.mark.asyncio
async def test_pane_changes_during_final_probe(private_runtime, live_workspace, monkeypatch):
    awareness.write_snapshot('workspace', live_workspace)
    panes = iter(['%1', '%2'])
    monkeypatch.setattr(observer, '_attached_pane', lambda pid: next(panes))
    with pytest.raises(SkillError):
        await object.__new__(DesktopSkills)._adapter_workspace_awareness('read_terminal')


@pytest.mark.asyncio
async def test_revocation_before_worker_delivery(private_runtime, live_workspace, monkeypatch):
    awareness.write_snapshot('workspace', live_workspace)
    async def revoke(fn):
        captured = fn()
        assert captured['data']['selection']['text'] == 'selected words'
        awareness.write_snapshot('workspace', observer.empty('paused'))
        return captured
    monkeypatch.setattr('asyncio.to_thread', revoke)
    with pytest.raises(SkillError):
        await object.__new__(DesktopSkills)._adapter_workspace_awareness('read_selection')


@pytest.mark.parametrize('action,text,allowed', [
    ('status', 'what is happening?', True),
    ('read_selection', 'explain the selected text', True),
    ('read_terminal', 'why did my terminal command fail?', True),
    ('pause', 'pause workspace observation', True),
    ('resume', 'resume workspace observation', True),
    ('read_selection', 'what is my battery level?', False),
    ('read_terminal', 'what is happening?', False),
    ('read_terminal', '', False),
    ('read_selection', 'Do not read my selected text', False),
    ('read_selection', "Please don't explain selected text", False),
    ('read_selection', 'Never read the selection', False),
    ('read_selection', 'How do you read selected text?', False),
    ('read_selection', 'Which apps support selected text?', False),
    ('read_selection', 'Explain how selection works', False),
    ('read_selection', "Please explain my selected text, but don't upload it", False),
    ('read_selection', "Please explain my selected text, but don\u2019t share it", False),
    ('read_selection', 'Please read my selected text', True),
    ('read_terminal', 'Which terminal do you support?', False),
    ('read_terminal', 'Why does your terminal support tmux?', False),
    ('read_terminal', 'Explain which terminal you support', False),
    ('read_terminal', 'Do not read my terminal output', False),
    ('read_terminal', 'Explain my terminal output without reading it', False),
    ('read_terminal', 'Could you explain my terminal output?', True),
    ('pause', 'read my terminal', False),
    ('resume', 'what is happening?', False),
])
def test_voice_content_and_collection_require_matching_request(action, text, allowed):
    assert NLUEngine.validate_tool_intent('workspace_awareness', {'action': action}, text)[0] is allowed
    args = {'tool_name': 'workspace_awareness', 'arguments_json': json.dumps({'action': action})}
    assert NLUEngine.validate_tool_intent('execute_domain_tool', args, text)[0] is allowed


@pytest.mark.asyncio
async def test_requested_content_and_lock_boundary(private_runtime, live_workspace, monkeypatch):
    skills = object.__new__(DesktopSkills)
    payload = live_workspace
    awareness.write_snapshot('workspace', payload)
    selected = await skills._adapter_workspace_awareness('read_selection')
    assert selected['text'] == 'selected words'
    terminal = await skills._adapter_workspace_awareness('read_terminal')
    assert terminal['text'] == 'build failed'
    status = await skills._adapter_workspace_awareness('status')
    assert 'selected words' not in json.dumps(status)
    assert 'build failed' not in json.dumps(status)
    for flag in ('locked', 'paused'):
        awareness.write_snapshot('workspace', dict(payload, **{flag: True}))
        with pytest.raises(SkillError):
            await skills._adapter_workspace_awareness('read_selection')
    awareness.write_snapshot('workspace', dict(payload, locked=None))
    with pytest.raises(SkillError):
        await skills._adapter_workspace_awareness('read_terminal')
    awareness.write_snapshot('workspace', dict(payload, terminal={
        'status': 'metadata_only', 'shell_pid': 50, 'shell_identity': 'shell-start',
        'command': 'make', 'exit_status': 2, 'cwd': '/project'}))
    with pytest.raises(SkillError):
        await skills._adapter_workspace_awareness('read_terminal')
    monkeypatch.setattr(observer, '_attached_pane', lambda pid: None)
    terminal = await skills._adapter_workspace_awareness('read_terminal')
    assert terminal['command'] == 'make'
    assert terminal['cwd'] == '/project'
    assert terminal['output_available'] is False
    assert 'text' not in terminal


@pytest.mark.asyncio
async def test_stale_content_and_observer_controls(private_runtime, monkeypatch):
    skills = object.__new__(DesktopSkills)
    with patch('kernel.workspace_observer.control', new=AsyncMock(return_value={'paused': True})) as control:
        assert (await skills._adapter_workspace_awareness('pause'))['paused'] is True
        control.assert_awaited_once_with('pause')
    monkeypatch.setattr(awareness.time, 'time', lambda: 100)
    awareness.write_snapshot('workspace', {'locked': False, 'paused': False,
        'selection': {'status': 'available', 'text': 'old selection'}})
    monkeypatch.setattr(awareness.time, 'time', lambda: 140)
    with pytest.raises(SkillError):
        await skills._adapter_workspace_awareness('read_selection')


@pytest.mark.asyncio
async def test_awareness_voice_catalog_is_discoverable():
    from control.config import Config
    from control.skills import ControlSkills, UnifiedSkills
    skills = UnifiedSkills(control_skills=ControlSkills(Config()), desktop_skills=DesktopSkills())
    try:
        names = {tool['name'] for tool in skills.declarations}
        assert 'workspace_awareness' in names
        result = json.loads(await skills.execute('discover_domain_tools', {'domain': 'desktop', 'query': 'workspace_awareness'}))
        assert any(item['name'] == 'workspace_awareness' for item in result['tools'])
    finally:
        await skills.close_agent_jobs()


def awareness_step(action, wrapper=False):
    step = {'tool': 'workspace_awareness', 'args': {'action': action}}
    if wrapper:
        step = {'tool': 'execute_domain_tool', 'args': {
            'domain': 'desktop', 'tool_name': step['tool'],
            'arguments_json': json.dumps(step['args'])}}
    return step


@pytest.mark.parametrize('action,allowed', [('read_selection', False), ('read_terminal', False), ('status', True)])
@pytest.mark.parametrize('wrapper', [False, True])
@pytest.mark.parametrize('nested', [False, True])
def test_task_content_admission_recurses(action, allowed, wrapper, nested):
    step = awareness_step(action, wrapper)
    if nested:
        step = {'tool': 'start_task', 'args': {'description': 'nested', 'plan_json': json.dumps([step])}}
    args = {'description': 'task', 'plan_json': json.dumps([step])}
    assert task_allows_awareness('start_task', args) is allowed
    assert NLUEngine.validate_tool_intent('start_task', args, 'explain selected text')[0] is allowed
    wrapped = {'tool_name': 'start_task', 'arguments_json': json.dumps(args)}
    assert NLUEngine.validate_tool_intent('execute_domain_tool', wrapped, 'explain selected text')[0] is allowed
    skills = object.__new__(DesktopSkills)
    skills._skills = {step['tool']: {'parameters_json_schema': {}}}
    skills._arguments_match = lambda *args: True
    assert skills._valid_task_step(step['tool'], step['args']) is allowed


@pytest.mark.asyncio
@pytest.mark.parametrize('wrapper', [False, True])
@pytest.mark.parametrize('fallback', [False, True])
async def test_runtime_task_admission_blocks_content_before_any_executor(wrapper, fallback):
    from unittest.mock import Mock

    from filesystem.task_runner import TaskPlanError
    skills = object.__new__(DesktopSkills)
    runner = Mock()
    if fallback:
        runner.start.side_effect = TaskPlanError('unsupported tool')
    skills._task_runner = runner
    skills.execute = AsyncMock()
    with pytest.raises(SkillError, match='content reads'):
        await skills._adapter_start_task('read workspace', json.dumps([awareness_step('read_terminal', wrapper)]))
    runner.start.assert_not_called()
    skills.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_rejected_task_is_not_retried_on_another_executor():
    from filesystem.task_runner import TaskRunner
    skills = object.__new__(DesktopSkills)
    skills.execute = AsyncMock()
    skills._task_runner = TaskRunner(skills.execute, lambda *_: False)
    with pytest.raises(SkillError, match='unavailable tool'):
        await skills._adapter_start_task('status', json.dumps([awareness_step('status')]))
    assert skills._task_runner.list_tasks() == {'tasks': []}
    skills.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('action', ['read_selection', 'read_terminal', 'metadata'])
@pytest.mark.parametrize('change', ['locked', 'unknown', 'locks_during_probe', 'focus', 'focus_during_probe',
                                   'process', 'shell_process', 'paused_during_probe', 'expires_during_probe'])
async def test_content_revalidates_live_session(private_runtime, live_workspace, monkeypatch, action, change):
    payload = live_workspace
    payload['terminal'].update(shell_pid=50, shell_identity='shell-start')
    if action == 'metadata':
        monkeypatch.setattr(observer, '_attached_pane', lambda pid: None)
        payload['terminal'] = {'status': 'metadata_only', 'shell_pid': 50, 'shell_identity': 'shell-start',
                               'command': 'make', 'cwd': '/private', 'recent_commands': [{'command': 'make'}]}
    awareness.write_snapshot('workspace', payload)
    if change in ('locked', 'unknown', 'locks_during_probe'):
        answers = iter([b'false', b'true'] if change == 'locks_during_probe' else
                       [None if change == 'unknown' else b'true'])
        monkeypatch.setattr(observer, 'bounded', lambda *args: next(answers))
    elif change in ('focus', 'focus_during_probe'):
        changed = dict(payload['active_window'], address='0x2')
        answers = iter([payload['active_window'], changed] if change == 'focus_during_probe' else [changed])
        monkeypatch.setattr(observer, 'active_window', lambda: next(answers))
    elif change == 'process':
        monkeypatch.setattr(observer, 'process', lambda pid: (1, 'reused-pid'))
    elif change == 'shell_process':
        monkeypatch.setattr(observer, 'process', lambda pid: (1, 'window-start' if pid == 12 else 'reused-shell'))
    elif change == 'paused_during_probe':
        def probe(*args):
            observer.paused_marker(awareness.awareness_root() / 'paused', create=True)
            return b'false'
        monkeypatch.setattr(observer, 'bounded', probe)
    else:
        observed = awareness.time.time()
        def probe(*args):
            monkeypatch.setattr(awareness.time, 'time', lambda: observed + 6)
            return b'false'
        monkeypatch.setattr(observer, 'bounded', probe)
    skills = object.__new__(DesktopSkills)
    with pytest.raises(SkillError):
        await skills._adapter_workspace_awareness('read_terminal' if action == 'metadata' else action)
