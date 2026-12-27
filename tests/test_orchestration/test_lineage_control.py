import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from control.config import Config
from control.tasks import TaskManager
from harness.agent_orchestrator import AgentOrchestrator
from harness.durable_hermes import DurableHermes, GoalWorker
from harness.mcp_server import OrchestratorMCP


async def _run_checked(command):
    process = await asyncio.create_subprocess_exec(*command)
    returncode = await process.wait()
    if returncode:
        raise subprocess.CalledProcessError(returncode, command)


@pytest.fixture(autouse=True)
def _isolate_xdg_state(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'xdg_state'))


@pytest.mark.asyncio
async def test_cancel_parent_stops_owned_process_group_and_leaves_other_work(tmp_path):
    goals=tmp_path/'.jarvis-learning/task-agents';goals.mkdir(parents=True)
    parent='task-0123456789ab'
    workspace=tmp_path/'parent-workspace';workspace.mkdir()
    await _run_checked(['git', 'init', '--quiet', str(workspace)])
    await _run_checked(['git', '-C', str(workspace), '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                        '-c', 'commit.gpgsign=false', 'commit', '--quiet', '--allow-empty', '-m', 'Test'])
    (goals/(parent+'.json')).write_text(json.dumps({'id':parent,'coordinator_owner':'hermes','owner_generation':1,'state':'running','workspace':str(workspace)}))
    def command(*args):
        return [sys.executable,'-c','import time; time.sleep(30)']
    orch=AgentOrchestrator(executables={'codex':sys.executable},command_builder=command)
    bridge=OrchestratorMCP(tmp_path/'.jarvis-orchestration',workspace_roots=[tmp_path],orchestrator=orch)
    sock_dir = None
    socket = tmp_path/'control.sock'
    if len(str(socket).encode()) >= 100:
        sock_dir = Path(tempfile.mkdtemp(prefix='jlc_'))
        socket = sock_dir / 'c.sock'
    server=await asyncio.start_unix_server(bridge.control,path=socket)
    try:
        first=await bridge.delegate('codex','Owned assignment','one',parent_task_id=parent,owner_generation=1)
        second=await bridge.delegate('codex','Independent assignment','two')
        with pytest.raises(ValueError,match='stale'):
            await bridge.delegate('codex','Stale assignment','stale',parent_task_id=parent,owner_generation=2)
        await asyncio.sleep(.1)
        reader,writer=await asyncio.open_unix_connection(socket)
        writer.write(json.dumps({'operation':'cancel_parent','parent_task_id':parent,'owner_generation':1}).encode()+b'\n');await writer.drain()
        result=json.loads(await asyncio.wait_for(reader.readline(),10))
        writer.close();await writer.wait_closed()
        assert result['acknowledged'] and result['matched_workers']==1
        assert bridge._get(first['id'])['state']=='cancelled'
        assert not orch.processes.get(first['worker_id'])
        assert bridge._get(second['id'])['state']=='running'
    finally:
        server.close();await server.wait_closed();await bridge.close()
        if sock_dir is not None:
            shutil.rmtree(sock_dir, ignore_errors=True)


@pytest.mark.asyncio
async def test_two_parent_delegates_get_distinct_snapshots(tmp_path):
    goals=tmp_path/'.jarvis-learning/task-agents';goals.mkdir(parents=True)
    parent='task-0123456789ab'
    workspace=tmp_path/'parent-workspace';workspace.mkdir()
    await _run_checked(['git', 'init', '--quiet', str(workspace)])
    (workspace/'code.txt').write_text('Original code')
    await _run_checked(['git', '-C', str(workspace), 'add', 'code.txt'])
    await _run_checked(['git', '-C', str(workspace), '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                        '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', 'Test'])
    (workspace/'code.txt').write_text('Approved working edits')
    (workspace/'input.txt').write_text('Approved untracked input')
    (goals/(parent+'.json')).write_text(json.dumps({'id':parent,'coordinator_owner':'hermes','owner_generation':1,
        'state':'running','workspace':str(workspace),'input_paths':['input.txt']}))
    orch=AgentOrchestrator(executables={'codex':sys.executable,'omp':sys.executable},
        command_builder=lambda *args:[sys.executable,'-c','import time;time.sleep(.3);print("OK")'])
    bridge=OrchestratorMCP(tmp_path/'.jarvis-orchestration',workspace_roots=[tmp_path],orchestrator=orch)
    try:
        first=await bridge.delegate('codex','First independent check','one',parent_task_id=parent,owner_generation=1)
        second=await bridge.delegate('omp','Second independent check','two',workspace=str(workspace),parent_task_id=parent,owner_generation=1)
        assert first['state']=='running' and second['state']=='running'
        assert len({first['workspace'],second['workspace'],str(workspace)})==3
        for job in (first,second):
            assert (Path(job['workspace'])/'code.txt').read_text()=='Approved working edits'
            assert (Path(job['workspace'])/'input.txt').read_text()=='Approved untracked input'
        await asyncio.gather(*list(bridge.watchers))
        assert bridge._get(first['id'])['state']=='completed'
        assert bridge._get(second['id'])['state']=='completed'
    finally:
        await bridge.close()


async def cancel_parent(bridge, parent, generation=1):
    reader = asyncio.StreamReader()
    reader.feed_data(json.dumps({'operation': 'cancel_parent', 'parent_task_id': parent,
                                 'owner_generation': generation}).encode() + b'\n')
    writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
    await bridge.control(reader, writer)
    return json.loads(writer.write.call_args.args[0])


@pytest.mark.asyncio
async def test_parent_cancellation_finds_old_resumed_native_child(tmp_path, monkeypatch):
    goals = tmp_path / '.jarvis-learning/task-agents'
    workers = tmp_path / '.jarvis-orchestration'
    monkeypatch.setattr('harness.durable_hermes.locations', lambda: {'workers_root': workers})
    client = DurableHermes(goals, bridge=Mock(), supervisor=Mock())
    parent = client.start('Analyze a sample')['id']
    watcher = GoalWorker(goals, parent, bridge=client.bridge)
    tasks = TaskManager(Config(tasks_root=str(tmp_path / 'tasks')), Mock())
    tasks.supervisor.state.return_value = 'inactive'
    monkeypatch.setattr(tasks, 'providers', lambda: {'responses': {'available': True}})
    bridge = OrchestratorMCP(workers, orchestrator=AgentOrchestrator(executables={}), tasks=tasks)
    try:
        native = await bridge.call('jarvis_task_submit', {
            'goal': 'Analyze', 'criteria': ['Report'], 'request_key': 'sample',
            'parent_task_id': parent, 'owner_generation': 1})
        tasks.store.finish(native['id'], 'blocked', 'Waiting')
        child = watcher.children(watcher.load())[0]
        assert child['state'] == 'failed'
        watcher.update(consumed_children=[child['id']])
        await bridge.call('jarvis_task_status', {'task_id': native['id']})
        tasks.resume(native['id'])
        current = watcher.children(watcher.load())[0]
        assert current['native_attempt'] == 2 and current['state'] == 'queued'
        projected = await bridge.call('jarvis_job_status', {'job_id': child['id']})
        assert projected['native_attempt'] == 2 and projected['state'] == 'queued'
        tasks.store.finish(native['id'], 'failed', 'Retry requested')
        resumed = await bridge.call('jarvis_task_resume', {'task_id': native['id']})
        assert resumed['attempt'] == 3 and resumed['status'] == 'queued'
        assert watcher.children(watcher.load())[0]['native_attempt'] == 3
        bridge.db.executemany('INSERT INTO jobs(id,data) VALUES(?,?)',
                              [(str(n), json.dumps({'id': str(n), 'state': 'completed'})) for n in range(201)])
        bridge.db.commit()
        assert await cancel_parent(bridge, parent, 2) == {'acknowledged': False, 'matched_workers': 0}
        assert tasks.status(native['id']) == resumed
        await client.cancel(parent)
        assert await cancel_parent(bridge, parent) == {'acknowledged': True, 'matched_workers': 1}
        assert watcher.children(watcher.load())[0]['state'] == 'cancelled'
        tasks.supervisor.stop.assert_called_once_with(tasks.store.get(native['id'])['unit'])
        with pytest.raises(ValueError, match='stale or stopped'):
            tasks.resume(native['id'])
    finally:
        await bridge.close()


@pytest.mark.asyncio
async def test_parent_cannot_acknowledge_active_native_attempt(tmp_path):
    parent = 'task-123456789abc'
    tasks = Mock()
    tasks.cancel.return_value = {'id': 'native', 'status': 'cancelled', 'attempt': 1}
    tasks.status.return_value = {'id': 'native', 'status': 'running', 'attempt': 2}
    bridge = OrchestratorMCP(tmp_path, orchestrator=AgentOrchestrator(executables={}), tasks=tasks)
    try:
        child = {'id': 'child', 'state': 'running', 'native_task_id': 'native',
                 'parent_task_id': parent, 'owner_generation': 1}
        bridge.db.execute('INSERT INTO jobs(id,data) VALUES(?,?)', ('child', json.dumps(child)))
        bridge.db.commit()
        assert await cancel_parent(bridge, parent) == {'acknowledged': False, 'matched_workers': 1}
        assert bridge._get('child')['state'] == 'running'
    finally:
        await bridge.close()
