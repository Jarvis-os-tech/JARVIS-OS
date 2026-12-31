"""Isolated regression coverage for team execution and cleanup deadlines."""
import asyncio
from types import SimpleNamespace

import pytest

from harness.agent_orchestrator import AgentOrchestrator, OrchestrationError
from harness.desktop_execution import DesktopAgentOrchestrator


@pytest.mark.parametrize("strategy", ["sequential", "parallel"])
@pytest.mark.asyncio
async def test_minimum_timeout_accepts_fractional_budget(tmp_path, monkeypatch, strategy):
    clock = [100.0]
    monkeypatch.setattr("harness.agent_orchestrator.time", SimpleNamespace(monotonic=lambda: clock[0]))
    orch = AgentOrchestrator(executables={"claude": "/fake/claude"}, persist_path=False)
    budgets = []

    def bookkeeping(team_id):
        clock[0] += .1

    async def complete_job(job_id, prompt, timeout_seconds):
        budgets.append(timeout_seconds)
        orch.jobs[job_id]["state"] = "completed"

    monkeypatch.setattr(orch, "_persist_team_update", bookkeeping)
    monkeypatch.setattr(orch, "_run", complete_job)
    result = await orch.start_team(
        [{"agent": "claude", "prompt": "First"}, {"agent": "claude", "prompt": "Second"}],
        str(tmp_path), timeout_seconds=10, strategy=strategy,
    )
    team_id = result["team"]["id"]
    await orch.team_workers[team_id]
    assert orch.teams[team_id]["state"] == "completed"
    assert len(budgets) == 2
    assert all(0 < budget < 10 for budget in budgets)
    with pytest.raises(OrchestrationError, match="timeout"):
        orch.delegate("claude", "Public request", str(tmp_path), timeout_seconds=9.9)
    await orch.close()


@pytest.mark.parametrize("strategy", ["sequential", "parallel"])
@pytest.mark.parametrize("cleanup_succeeds", [True, False])
@pytest.mark.asyncio
async def test_deadline_interrupts_only_owned_blocked_panes(
    tmp_path, monkeypatch, strategy, cleanup_succeeds,
):
    orch = DesktopAgentOrchestrator(executables={"claude": "/fake/claude"}, persist_path=False)
    started = asyncio.Event()
    commands = []
    real_wait = asyncio.wait
    waits = []

    async def fake_tmux(*args):
        commands.append(args)
        if args[0] == "capture-pane":
            started.set()
            await asyncio.Future()
        if args[0] == "kill-pane" and not cleanup_succeeds:
            raise OrchestrationError("cleanup unavailable")
        return "1"

    async def expire_work(tasks, *, timeout, **kwargs):
        waits.append(timeout)
        if len(waits) == 1:
            await started.wait()
            return set(), set(tasks)
        return await real_wait(tasks, timeout=timeout, **kwargs)

    def launch_stage(assignment, prompt, workspace, timeout_seconds, team_id=None):
        job_id = f"owned-{len(orch.jobs)}"
        orch.jobs[job_id] = {
            "id": job_id, "agent": "claude", "state": "queued", "workspace": workspace,
            "team_id": team_id, "shared_pane": "%" + job_id, "batch": True,
            "cancel_requested": False, "output": "", "output_truncated": False,
        }
        orch.workers[job_id] = asyncio.create_task(
            orch._run_shared_pane(job_id, prompt, timeout_seconds, prepared=True))
        return {"job": {"id": job_id}}

    unrelated = asyncio.create_task(asyncio.Event().wait())
    monkeypatch.setattr(orch, "_tmux", fake_tmux)
    monkeypatch.setattr(orch, "_delegate_team_assignment", launch_stage)
    monkeypatch.setattr("harness.agent_orchestrator.asyncio.wait", expire_work)
    result = await orch.start_team(
        [{"agent": "claude", "prompt": "First"}, {"agent": "claude", "prompt": "Second"}],
        str(tmp_path), timeout_seconds=10, strategy=strategy,
    )
    team_id = result["team"]["id"]
    await orch.team_workers[team_id]
    expected = "timed_out" if cleanup_succeeds else "cleanup_failed"
    assert orch.teams[team_id]["state"] == expected
    assert waits[-1] == 6
    assert not unrelated.done()
    assert all(worker.done() for worker in orch.workers.values())
    assert all(job["state"] == ("cancelled" if cleanup_succeeds else "cleanup_failed")
               for job in orch.jobs.values())
    assert {command[2] for command in commands if command[0] == "kill-pane"} == {
        job["shared_pane"] for job in orch.jobs.values()
    }
    unrelated.cancel()
    await asyncio.gather(unrelated, return_exceptions=True)
    orch.workers.clear()
    await orch.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", [110.0, 110.5])
async def test_provider_failure_cannot_launch_fallback_after_deadline(tmp_path, monkeypatch, finish):
    clock = [100.0]
    monkeypatch.setattr("harness.agent_orchestrator.time", SimpleNamespace(monotonic=lambda: clock[0]))
    orch = AgentOrchestrator(
        executables={"claude": "/fake/claude", "opencode": "/fake/opencode"},
        command_builder=lambda agent, executable, prompt: [executable], persist_path=False,
    )
    launches, retired = [], []

    class FailedProvider:
        returncode = 1
        stdout = asyncio.StreamReader()
        stderr = asyncio.StreamReader()

        async def wait(self):
            clock[0] = finish
            return self.returncode

    async def spawn(*args, **kwargs):
        launches.append(args)
        process = FailedProvider()
        process.stdout.feed_eof()
        process.stderr.feed_data(b"ECONNREFUSED")
        process.stderr.feed_eof()
        return process

    async def retire(process):
        if process is not None:
            retired.append(process)

    monkeypatch.setattr("harness.agent_orchestrator.asyncio.create_subprocess_exec", spawn)
    monkeypatch.setattr(orch, "_stop_process", retire)
    monkeypatch.setattr(orch, "_prepare_prompt", lambda job, prompt: prompt)
    monkeypatch.setattr(orch.harness2, "record_outcome", lambda **kwargs: None)
    result = orch.delegate("claude", "Do work", str(tmp_path), timeout_seconds=10)
    job_id = result["job"]["id"]
    await orch.workers[job_id]
    assert launches == [("/fake/claude",)]
    assert len(retired) == 1
    assert not orch.jobs[job_id]["failover_history"]
    assert orch.jobs[job_id]["state"] == "timed_out"
    await orch.close()


@pytest.mark.asyncio
async def test_expiry_while_preparing_command_prevents_spawn(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("harness.agent_orchestrator.time", SimpleNamespace(monotonic=lambda: clock[0]))

    def prepare(agent, executable, prompt):
        clock[0] += 10
        return [executable]

    async def unexpected_spawn(*args, **kwargs):
        pytest.fail("expired command started")

    orch = AgentOrchestrator(executables={"claude": "/fake/claude"}, command_builder=prepare, persist_path=False)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", unexpected_spawn)
    monkeypatch.setattr(orch, "_prepare_prompt", lambda job, prompt: prompt)
    monkeypatch.setattr(orch.harness2, "record_outcome", lambda **kwargs: None)
    result = orch.delegate("claude", "Do work", str(tmp_path), timeout_seconds=10)
    job_id = result["job"]["id"]
    await orch.workers[job_id]
    assert orch.jobs[job_id]["state"] == "timed_out"
    await orch.close()


@pytest.mark.asyncio
async def test_reader_failure_does_not_replay_an_already_started_job(tmp_path, monkeypatch):
    orch = AgentOrchestrator(
        executables={"claude": "/fake/claude", "opencode": "/fake/opencode"},
        command_builder=lambda agent, executable, prompt: [executable], persist_path=False,
    )
    launches = []
    retired = []

    async def spawn(*args, **kwargs):
        launches.append(args)
        stream = asyncio.StreamReader()
        stream.set_exception(OSError("lost pipe"))
        return SimpleNamespace(stdout=stream, stderr=asyncio.StreamReader(), returncode=0,
                               wait=lambda: asyncio.sleep(0))

    async def retire(process):
        retired.append(process)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(orch, "_stop_process", retire)
    monkeypatch.setattr(orch, "_prepare_prompt", lambda job, prompt: prompt)
    monkeypatch.setattr(orch.harness2, "record_outcome", lambda **kwargs: None)
    result = orch.delegate("claude", "Do work", str(tmp_path))
    job_id = result["job"]["id"]
    await orch.workers[job_id]
    assert launches == [("/fake/claude",)]
    assert len(retired) == 1
    assert orch.jobs[job_id]["state"] == "failed"
    await orch.close()


@pytest.mark.asyncio
async def test_cleanup_deadline_retains_reservation_for_stalled_worker(tmp_path, monkeypatch):
    orch = AgentOrchestrator(executables={"claude": "/fake/claude"}, persist_path=False)
    started, cleaning, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    budgets = []

    async def stuck_worker():
        started.set()
        try:
            await asyncio.Future()
        finally:
            cleaning.set()
            await release.wait()

    worker = asyncio.create_task(stuck_worker())
    orch.jobs["owned"] = {
        "id": "owned", "state": "running", "workspace": str(tmp_path),
        "cancel_requested": False,
    }
    orch.workers["owned"] = worker
    await started.wait()

    async def expire_cleanup(tasks, *, timeout):
        budgets.append(timeout)
        await cleaning.wait()
        return set(), set(tasks)

    monkeypatch.setattr("harness.agent_orchestrator.asyncio.wait", expire_cleanup)
    assert not await orch._cancel_team_jobs({"jobs": ["owned"]})
    assert budgets == [6]
    assert orch.jobs["owned"]["state"] == "cleanup_failed"
    with pytest.raises(OrchestrationError, match="workspace is reserved"):
        orch.delegate("claude", "New task", str(tmp_path), timeout_seconds=10)
    release.set()
    await asyncio.gather(worker, return_exceptions=True)
    orch.workers.clear()
    await orch.close()


@pytest.mark.parametrize("retirement_confirmed", [True, False])
@pytest.mark.asyncio
async def test_team_expiry_during_sigterm_grace_still_kills_and_reaps(
    tmp_path, monkeypatch, retirement_confirmed,
):
    import signal

    orch = AgentOrchestrator(
        executables={"claude": "/fake/claude"},
        command_builder=lambda agent, executable, prompt: [executable], persist_path=False,
    )
    in_grace = asyncio.Event()
    signals = []

    class IgnoringProcess:
        pid = 12345
        returncode = None
        stdout = asyncio.StreamReader()
        stderr = asyncio.StreamReader()
        waits = 0

        async def wait(self):
            self.waits += 1
            if self.waits == 1:
                raise TimeoutError  # The assignment exhausts its execution budget.
            if self.waits == 2:
                in_grace.set()
                await asyncio.Future()  # SIGTERM is ignored.
            if not retirement_confirmed:
                raise TimeoutError
            assert self.returncode == -signal.SIGKILL
            return self.returncode

    process = IgnoringProcess()

    async def spawn(*args, **kwargs):
        return process

    def killpg(pid, sig):
        assert pid == process.pid
        signals.append(sig)
        if sig == signal.SIGKILL and retirement_confirmed:
            process.returncode = -signal.SIGKILL

    monkeypatch.setattr("harness.agent_orchestrator.asyncio.create_subprocess_exec", spawn)
    monkeypatch.setattr("harness.agent_orchestrator.os.killpg", killpg)
    monkeypatch.setattr(orch, "_prepare_prompt", lambda job, prompt: prompt)
    monkeypatch.setattr(orch.harness2, "record_outcome", lambda **kwargs: None)
    result = orch.delegate("claude", "Do work", str(tmp_path), timeout_seconds=10)
    job_id = result["job"]["id"]
    worker = orch.workers[job_id]
    await asyncio.wait_for(in_grace.wait(), 2)
    assert await orch._cancel_team_jobs({"jobs": [job_id]}) is retirement_confirmed
    assert worker.done()
    assert signals == [signal.SIGTERM, signal.SIGKILL]
    assert process.waits == 3
    if retirement_confirmed:
        assert orch.jobs[job_id]["state"] == "cancelled"
        assert job_id not in orch.processes
        orch._check_workspace_available(tmp_path)
    else:
        assert orch.jobs[job_id]["state"] == "cleanup_failed"
        assert orch.processes[job_id] is process
        with pytest.raises(OrchestrationError, match="workspace is reserved"):
            orch._check_workspace_available(tmp_path)
    await orch.close()


@pytest.mark.parametrize("specialist", [False, True])
@pytest.mark.asyncio
async def test_cancel_during_spawn_retires_late_child(tmp_path, monkeypatch, specialist):
    orch = AgentOrchestrator(
        executables={"codex": "/fake/codex"}, persist_path=False,
        command_builder=lambda agent, executable, prompt: [executable],
    )
    started, release = asyncio.Event(), asyncio.Event()
    child = SimpleNamespace(returncode=None)
    retired = []

    async def spawn(*args, **kwargs):
        started.set()
        await release.wait()
        return child

    async def retire(process):
        if process is not None:
            retired.append(process)
            process.returncode = -15

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(orch, "_stop_process", retire)
    monkeypatch.setattr(orch, "_prepare_prompt", lambda job, prompt: prompt)
    monkeypatch.setattr(orch.harness2, "record_outcome", lambda **kwargs: None)
    if specialist:
        result = orch.delegate_to_specialist("perception", "system.context", {}, str(tmp_path))
    else:
        result = orch.delegate("codex", "Do work", str(tmp_path))
    job_id = result["job"]["id"]
    await asyncio.wait_for(started.wait(), 1)
    cancelling = asyncio.create_task(orch._cancel_team_jobs({"jobs": [job_id]}))
    await asyncio.sleep(0)
    release.set()
    assert await cancelling
    assert retired == [child]
    assert job_id not in orch.processes
    assert orch.jobs[job_id]["state"] == "cancelled"
    await orch.close()
