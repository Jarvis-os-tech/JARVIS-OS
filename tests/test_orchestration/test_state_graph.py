"""Tests for StateGraph, typed working memory, and cyclic retry loops in multi-agent orchestration."""
import asyncio
from types import SimpleNamespace

import pytest

from harness.agent_orchestrator import AgentOrchestrator, OrchestrationError
from harness.desktop_execution import DesktopAgentOrchestrator
from harness.state_graph import EdgeAction, TeamStateGraph


def test_state_graph_data_structures():
    graph = TeamStateGraph(
        team_id="team-test-01",
        goal="Build feature X",
        workspace="/tmp/test",
        total_assignments=2,
        max_retries_per_stage=1,
    )
    assert graph.state == "queued"
    assert graph.total_assignments == 2

    # Record step 0 success
    graph.record_step(
        job_id="job-01",
        agent="hermes",
        index=0,
        prompt="Design spec",
        state="completed",
        output="Architecture spec completed with diagrams.",
    )
    assert len(graph.history) == 1
    assert "stage_0_hermes" in graph.artifacts

    # Edge evaluation for step 0
    edge = graph.evaluate_edge(0, "completed")
    assert edge == EdgeAction.PROCEED

    # Final step completion
    graph.record_step(
        job_id="job-02",
        agent="claude",
        index=1,
        prompt="Implement code",
        state="completed",
        output="Code implemented.",
    )
    edge_final = graph.evaluate_edge(1, "completed")
    assert edge_final == EdgeAction.COMPLETE


def test_state_graph_retry_loops():
    graph = TeamStateGraph(
        team_id="team-test-02",
        goal="Test failure recovery",
        workspace="/tmp/test",
        total_assignments=1,
        max_retries_per_stage=1,
    )

    # First attempt fails
    edge1 = graph.evaluate_edge(0, "failed")
    assert edge1 == EdgeAction.RETRY
    assert graph.retry_counts[0] == 1

    # Context should now include retry diagnostic instructions
    ctx = graph.build_node_context(
        {"agent": "claude", "prompt": "Fix bug"},
        index=0,
        is_retry=True,
        last_failure_output="SyntaxError on line 42",
    )
    assert "CRITIQUE / SELF-HEAL LOOP" in ctx
    assert "SyntaxError on line 42" in ctx

    # Second failure exceeds max_retries (budget is 1 retry)
    edge2 = graph.evaluate_edge(0, "failed")
    assert edge2 == EdgeAction.FAIL

    timeout_graph = TeamStateGraph(
        team_id="team-timeout",
        goal="Do not replay uncertain effects",
        workspace="/tmp/test",
        total_assignments=1,
        max_retries_per_stage=2,
    )
    for state in ("timed_out", "cancelled", "rejected"):
        assert timeout_graph.evaluate_edge(0, state) == EdgeAction.FAIL
    assert timeout_graph.retry_counts == {}


@pytest.mark.asyncio
async def test_team_orchestrator_state_graph_retries(tmp_path):
    """Test that AgentOrchestrator loops back to self-heal upon failure when retries are enabled."""
    call_counts = {"claude": 0}

    def mock_command_builder(agent, executable, prompt, model=None):
        call_counts[agent] = call_counts.get(agent, 0) + 1
        # First call fails, second call succeeds
        if call_counts[agent] == 1:
            return ["python3", "-c", "import sys; sys.stderr.write('Transformed defect detected'); sys.exit(1)"]
        return ["python3", "-c", "import sys; print('Defect resolved after critique loop'); sys.exit(0)"]

    orch = AgentOrchestrator(
        executables={"claude": "/bin/true"},
        command_builder=mock_command_builder
    )

    team_res = orch.delegate_team(
        goal="Self-Healing Loop Test",
        assignments=[
            {"agent": "claude", "prompt": "Implement code with validation"},
        ],
        workspace=str(tmp_path),
        timeout_seconds=30,
        max_retries_per_stage=1,
    )
    team_id = team_res["team"]["id"]

    worker = orch.team_workers.get(team_id)
    if worker:
        await worker

    status = orch.team_status(team_id)
    assert status["team"]["state"] == "completed"
    assert len(status["team"]["jobs"]) == 2  # 1 initial failed attempt + 1 successful retry
    assert call_counts["claude"] == 2

    # Verify StateGraph records
    graph_dict = status["team"]["state_graph"]
    assert graph_dict["state"] == "completed"
    assert len(graph_dict["history"]) == 2
    assert graph_dict["history"][0]["state"] == "failed"
    assert graph_dict["history"][1]["state"] == "completed"
    assert "stage_0_claude" in graph_dict["artifacts"]

    await orch.close()


@pytest.mark.asyncio
async def test_team_does_not_retry_exhausted_provider_failover(tmp_path):
    attempts = []

    def failing_provider(agent, executable, prompt, model=None):
        attempts.append(agent)
        return [
            "python3", "-c",
            "import sys; sys.stderr.write('ECONNREFUSED connecting to upstream\\n'); sys.exit(1)",
        ]

    orch = AgentOrchestrator(
        executables={"claude": "/bin/claude", "opencode": "/bin/opencode"},
        command_builder=failing_provider,
    )
    result = orch.delegate_team(
        goal="Run a provider-backed task",
        assignments=[{"agent": "claude", "prompt": "Complete the task"}],
        workspace=str(tmp_path),
        timeout_seconds=30,
        max_retries_per_stage=2,
    )
    team_id = result["team"]["id"]
    await orch.team_workers[team_id]

    team = orch.team_status(team_id)["team"]
    assert team["state"] == "failed"
    assert attempts == ["claude", "opencode"]
    assert team["state_graph"]["retry_counts"] == {}
    await orch.close()


@pytest.mark.asyncio
async def test_start_team_rejects_malformed_model_before_admission(tmp_path):
    orch = AgentOrchestrator(executables={"claude": "/bin/claude"})
    with pytest.raises(OrchestrationError, match="model"):
        await orch.start_team(
            assignments=[
                {"agent": "claude", "prompt": "First task", "model": {"name": "bad"}},
                {"agent": "claude", "prompt": "Second task"},
            ],
            workspace=str(tmp_path),
            timeout_seconds=30,
        )
    assert not orch.teams
    await orch.close()


@pytest.mark.parametrize("strategy", ["sequential", "parallel"])
@pytest.mark.asyncio
async def test_team_applies_one_deadline_across_assignments(tmp_path, monkeypatch, strategy):
    clock = [100.0]
    monkeypatch.setattr("harness.agent_orchestrator.time.monotonic", lambda: clock[0])
    orch = AgentOrchestrator(executables={"claude": "/bin/claude"})
    calls = []

    def complete_stage(assignment, prompt, workspace, timeout_seconds, team_id=None):
        calls.append(timeout_seconds)
        job_id = f"job-{len(calls)}"
        orch.jobs[job_id] = {"state": "completed", "failover_history": []}
        clock[0] += 21
        return {"job": {"id": job_id}}

    monkeypatch.setattr(orch, "_delegate_team_assignment", complete_stage)
    result = await orch.start_team(
        assignments=[
            {"agent": "claude", "prompt": "First task"},
            {"agent": "claude", "prompt": "Second task"},
        ],
        workspace=str(tmp_path),
        timeout_seconds=20,
        strategy=strategy,
    )
    await orch.team_workers[result["team"]["id"]]

    team = orch.team_status(result["team"]["id"])["team"]
    assert team["state"] == "timed_out"
    assert calls == [20]
    await orch.close()


@pytest.mark.parametrize("strategy", ["sequential", "parallel"])
@pytest.mark.parametrize(
    "setup_seconds,expected_budgets,expected_state",
    [(5, [25, 14], "completed"), (12, [18, 7], "timed_out"), (30, [], "timed_out")],
)
@pytest.mark.asyncio
async def test_desktop_setup_consumes_team_deadline(
    tmp_path, monkeypatch, strategy, setup_seconds, expected_budgets, expected_state,
):
    clock = [100.0]
    fake_time = SimpleNamespace(monotonic=lambda: clock[0])
    monkeypatch.setattr("harness.agent_orchestrator.time", fake_time)
    monkeypatch.setattr("harness.desktop_execution.time", fake_time)
    orch = DesktopAgentOrchestrator(
        executables={"claude": "/fake/claude"}, persist_path=tmp_path / "state.json",
    )
    commands, launches, budgets = [], [], []

    async def fake_tmux(*args):
        commands.append(args)
        if args[0] == "new-session":
            clock[0] += setup_seconds
        return "%1"

    async def fake_terminal(*args, **kwargs):
        launches.append(args)

    def complete_stage(assignment, prompt, workspace, timeout_seconds, team_id=None):
        budgets.append(timeout_seconds)
        job_id = f"job-{len(budgets)}"
        orch.jobs[job_id] = {"state": "completed", "failover_history": []}
        clock[0] += 11
        return {"job": {"id": job_id}}

    monkeypatch.setattr(orch, "_tmux", fake_tmux)
    monkeypatch.setattr(orch, "_delegate_team_assignment", complete_stage)
    monkeypatch.setattr("harness.desktop_execution.asyncio.create_subprocess_exec", fake_terminal)
    result = await orch.start_team(
        assignments=[
            {"agent": "claude", "prompt": "First task", "visible": True},
            {"agent": "claude", "prompt": "Second task", "visible": True},
        ],
        workspace=str(tmp_path), timeout_seconds=30, strategy=strategy,
    )
    team_id = result["team"]["id"]
    await orch.team_workers[team_id]
    team = orch.team_status(team_id)["team"]
    assert team["state"] == team["state_graph"]["state"] == expected_state
    assert budgets == expected_budgets
    assert len(launches) == (setup_seconds < 30)
    cleanup = [command for command in commands if command[0].startswith("kill-")]
    assert cleanup == (
        [("kill-session", "-t", "jarvis-" + team_id)] if expected_state == "timed_out" else []
    )
    if setup_seconds == 30:
        assert [command[0] for command in commands] == ["new-session", "kill-session"]
        assert team["jobs"] == []
    await orch.close()


@pytest.mark.asyncio
async def test_desktop_setup_timeout_kills_client_and_only_owned_session(tmp_path, monkeypatch):
    orch = DesktopAgentOrchestrator(
        executables={"claude": "/fake/claude"}, persist_path=tmp_path / "state.json",
    )
    started = asyncio.Event()
    commands, budgets = [], []
    wait_for = asyncio.wait_for

    class FakeTmuxProcess:
        returncode = None
        killed = False

        async def communicate(self):
            if not started.is_set():
                started.set()
                await asyncio.Future()
            assert self.killed
            return b"", b""

        def kill(self):
            self.killed = True
            self.returncode = -9

    process = FakeTmuxProcess()

    async def fake_subprocess(*args, **kwargs):
        commands.append(args)
        assert args[:3] == ("tmux", "-L", "jarvis-desktop")
        if args[3] == "new-session":
            return process
        assert args[3] == "kill-session"

        async def communicate():
            return b"", b""

        return SimpleNamespace(returncode=0, communicate=communicate)

    async def expire_first_wait(awaitable, timeout):
        budgets.append(timeout)
        if len(budgets) != 1:
            return await wait_for(awaitable, timeout)
        task = asyncio.create_task(awaitable)
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        raise TimeoutError

    monkeypatch.setattr("harness.desktop_execution.asyncio.create_subprocess_exec", fake_subprocess)
    monkeypatch.setattr("harness.desktop_execution.asyncio.wait_for", expire_first_wait)
    result = await orch.start_team(
        assignments=[
            {"agent": "claude", "prompt": "First task", "visible": True},
            {"agent": "claude", "prompt": "Second task", "visible": True},
        ],
        workspace=str(tmp_path), timeout_seconds=30,
    )
    team_id = result["team"]["id"]
    await orch.team_workers[team_id]
    assert process.killed
    assert 0 < budgets[0] <= 30
    assert budgets[1:] == [5]
    assert [command[3] for command in commands] == ["new-session", "kill-session"]
    assert commands[-1][-2:] == ("-t", "jarvis-" + team_id)
    team = orch.team_status(team_id)["team"]
    assert team["state"] == team["state_graph"]["state"] == "timed_out"
    assert team["jobs"] == []
    await orch.close()
