import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from harness.agent_orchestrator import AgentOrchestrator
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
