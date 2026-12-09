"""Unit tests for parallel start_team execution and stale job reaping on reload."""
from __future__ import annotations

import asyncio
import json
import sys

import pytest

from harness.agent_orchestrator import AgentOrchestrator, OrchestrationError, TERMINAL


@pytest.mark.asyncio
async def test_start_team_parallel_runs_assignments_concurrently_without_self_conflict(tmp_path):
    state_file = tmp_path / "state" / "orchestrator_state.json"

    def builder(agent, executable, prompt, model=None):
        return [sys.executable, "-c", f"import time; time.sleep(0.05); print('{agent}:ok')"]

    orch = AgentOrchestrator(
        executables={"hermes": sys.executable, "claude": sys.executable, "opencode": sys.executable},
        command_builder=builder,
        persist_path=state_file,
    )
    try:
        res = await orch.start_team(
            assignments=[
                {"agent": "hermes", "prompt": "Parallel task 1"},
                {"agent": "claude", "prompt": "Parallel task 2"},
                {"agent": "opencode", "prompt": "Parallel task 3"},
            ],
            workspace=str(tmp_path),
            timeout_seconds=30,
            strategy="parallel",
        )
        team_id = res["team"]["id"]
        worker = orch.team_workers.get(team_id)
        assert worker is not None
        await worker

        final = orch.team_status(team_id)["team"]
        assert final["state"] == "completed"
        assert len(final["jobs"]) == 3
        for jid in final["jobs"]:
            assert orch.status(jid)["job"]["state"] == "completed"
    finally:
        await orch.close()


@pytest.mark.asyncio
async def test_start_team_parallel_still_blocks_external_reserved_workspace(tmp_path):
    state_file = tmp_path / "state" / "orchestrator_state.json"

    def slow_builder(agent, executable, prompt, model=None):
        return [sys.executable, "-c", "import time; time.sleep(10)"]

    orch = AgentOrchestrator(
        executables={"hermes": sys.executable, "claude": sys.executable},
        command_builder=slow_builder,
        persist_path=state_file,
    )
    try:
        orch.delegate("hermes", "Existing job", str(tmp_path), timeout_seconds=30)
        with pytest.raises(OrchestrationError, match="workspace is reserved"):
            await orch.start_team(
                assignments=[
                    {"agent": "hermes", "prompt": "Conflicting task 1"},
                    {"agent": "claude", "prompt": "Conflicting task 2"},
                ],
                workspace=str(tmp_path),
                timeout_seconds=30,
                strategy="parallel",
            )
    finally:
        await orch.stop_all()
        await orch.close()


@pytest.mark.asyncio
async def test_reload_reaps_stale_running_and_queued_jobs_without_mutating_state_file(tmp_path):
    state_file = tmp_path / "state" / "orchestrator_state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    stale_payload = {
        "jobs": [
            {
                "id": "stale-running-01",
                "agent": "claude",
                "workspace": str(tmp_path),
                "state": "running",
                "cancel_requested": False,
                "output": "",
                "output_truncated": False,
            },
            {
                "id": "stale-cancel-02",
                "agent": "hermes",
                "workspace": str(tmp_path),
                "state": "queued",
                "cancel_requested": True,
                "output": "",
                "output_truncated": False,
            },
        ],
        "teams": [
            {
                "id": "stale-team-01",
                "workspace": str(tmp_path),
                "state": "running",
                "cancel_requested": False,
            }
        ],
    }
    raw_before = json.dumps(stale_payload, indent=2)
    state_file.write_text(raw_before, encoding="utf-8")

    orch = AgentOrchestrator(
        executables={"claude": sys.executable},
        command_builder=lambda *a, **kw: [sys.executable, "-c", "print('fresh-ok')"],
        persist_path=state_file,
    )
    try:
        # Read-only reload must NOT mutate state_file on disk
        assert state_file.read_text(encoding="utf-8") == raw_before

        # Stale jobs & team are reaped to terminal states so they do not lock workspace
        assert orch.jobs["stale-running-01"]["state"] == "failed"
        assert orch.jobs["stale-running-01"]["reaped"] is True
        assert orch.jobs["stale-cancel-02"]["state"] == "cancelled"
        assert orch.teams["stale-team-01"]["state"] == "failed"
        assert all(j["state"] in TERMINAL for j in orch.jobs.values())

        # New delegation on the previously locked workspace succeeds
        res = orch.delegate("claude", "Fresh task", str(tmp_path), timeout_seconds=30)
        jid = res["job"]["id"]
        worker = orch.workers.get(jid)
        if worker:
            await worker
        assert orch.status(jid)["job"]["state"] == "completed"
    finally:
        await orch.close()


@pytest.mark.asyncio
async def test_reload_preserves_cleanup_failed_team_and_blocks_workspace_reuse(tmp_path):
    ws = tmp_path / "ws"
    sub_ws = ws / "sub"
    other_ws = tmp_path / "other"
    ws.mkdir()
    sub_ws.mkdir()
    other_ws.mkdir()
    state_file = tmp_path / "state" / "orchestrator_state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "jobs": [],
        "teams": [
            {
                "id": "cf-team-01",
                "workspace": str(ws),
                "state": "cleanup_failed",
                "cancel_requested": False,
            }
        ],
    }
    raw_before = json.dumps(payload, indent=2)
    state_file.write_text(raw_before, encoding="utf-8")

    orch = AgentOrchestrator(
        executables={"claude": sys.executable, "hermes": sys.executable},
        command_builder=lambda *a, **kw: [sys.executable, "-c", "print('ok')"],
        persist_path=state_file,
    )
    try:
        assert state_file.read_text(encoding="utf-8") == raw_before
        assert "cf-team-01" in orch.teams
        assert orch.teams["cf-team-01"]["state"] == "cleanup_failed"

        for target in (str(ws), str(sub_ws)):
            with pytest.raises(OrchestrationError, match="cleanup is unconfirmed"):
                orch.delegate("claude", "Blocked task", target, timeout_seconds=30)
            with pytest.raises(OrchestrationError, match="cleanup is unconfirmed"):
                orch.delegate_team(
                    "Blocked team",
                    [{"agent": "claude", "prompt": "Task"}],
                    target,
                    timeout_seconds=30,
                )
            with pytest.raises(OrchestrationError, match="cleanup is unconfirmed"):
                await orch.start_team(
                    assignments=[
                        {"agent": "claude", "prompt": "Task 1"},
                        {"agent": "hermes", "prompt": "Task 2"},
                    ],
                    workspace=target,
                    timeout_seconds=30,
                    strategy="parallel",
                )

        # Running work in another workspace triggers _save_state(), which must retain cf-team-01 on disk.
        res = orch.delegate("claude", "Unrelated task", str(other_ws), timeout_seconds=30)
        worker = orch.workers.get(res["job"]["id"])
        if worker:
            await worker
        assert orch.status(res["job"]["id"])["job"]["state"] == "completed"
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        assert any(t["id"] == "cf-team-01" and t["state"] == "cleanup_failed" for t in saved["teams"])
    finally:
        await orch.close()


@pytest.mark.asyncio
async def test_reload_preserves_cleanup_failed_job_and_blocks_workspace_reuse(tmp_path):
    ws = tmp_path / "ws"
    other_ws = tmp_path / "other"
    ws.mkdir()
    other_ws.mkdir()
    state_file = tmp_path / "state" / "orchestrator_state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "jobs": [
            {
                "id": "cf-job-01",
                "agent": "claude",
                "workspace": str(ws),
                "state": "cleanup_failed",
                "cancel_requested": False,
                "output": "",
                "output_truncated": False,
            }
        ],
        "teams": [],
    }
    raw_before = json.dumps(payload, indent=2)
    state_file.write_text(raw_before, encoding="utf-8")

    orch = AgentOrchestrator(
        executables={"claude": sys.executable, "hermes": sys.executable},
        command_builder=lambda *a, **kw: [sys.executable, "-c", "print('ok')"],
        persist_path=state_file,
    )
    try:
        assert state_file.read_text(encoding="utf-8") == raw_before
        assert "cf-job-01" in orch.jobs
        assert orch.jobs["cf-job-01"]["state"] == "cleanup_failed"

        with pytest.raises(OrchestrationError, match="workspace is reserved by job cf-job-01"):
            orch.delegate("claude", "Blocked task", str(ws), timeout_seconds=30)
        with pytest.raises(OrchestrationError, match="workspace is reserved by job cf-job-01"):
            orch.delegate_team(
                "Blocked team",
                [{"agent": "claude", "prompt": "Task"}],
                str(ws),
                timeout_seconds=30,
            )
        with pytest.raises(OrchestrationError, match="workspace is reserved by job cf-job-01"):
            await orch.start_team(
                assignments=[
                    {"agent": "claude", "prompt": "Task 1"},
                    {"agent": "hermes", "prompt": "Task 2"},
                ],
                workspace=str(ws),
                timeout_seconds=30,
                strategy="parallel",
            )

        res = orch.delegate("claude", "Unrelated task", str(other_ws), timeout_seconds=30)
        worker = orch.workers.get(res["job"]["id"])
        if worker:
            await worker
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        assert any(j["id"] == "cf-job-01" and j["state"] == "cleanup_failed" for j in saved["jobs"])
    finally:
        await orch.close()


@pytest.mark.asyncio
async def test_back_to_back_start_team_same_workspace_rejected(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    state_file = tmp_path / "state" / "orchestrator_state.json"

    orch = AgentOrchestrator(
        executables={"hermes": sys.executable, "claude": sys.executable},
        command_builder=lambda agent, *a, **kw: [sys.executable, "-c", f"import time; time.sleep(0.05); print('{agent}:ok')"],
        persist_path=state_file,
    )
    try:
        first = await orch.start_team(
            assignments=[
                {"agent": "hermes", "prompt": "Task 1"},
                {"agent": "claude", "prompt": "Task 2"},
            ],
            workspace=str(ws),
            timeout_seconds=30,
            strategy="parallel",
        )
        team_id = first["team"]["id"]

        # Immediately before _run_team spawns jobs, all overlapping operations on ws must fail.
        with pytest.raises(OrchestrationError, match="workspace is reserved"):
            await orch.start_team(
                assignments=[
                    {"agent": "hermes", "prompt": "Overlap 1"},
                    {"agent": "claude", "prompt": "Overlap 2"},
                ],
                workspace=str(ws),
                timeout_seconds=30,
                strategy="parallel",
            )
        with pytest.raises(OrchestrationError, match="workspace is reserved"):
            orch.delegate("claude", "Overlap job", str(ws), timeout_seconds=30)
        with pytest.raises(OrchestrationError, match="workspace is reserved"):
            orch.delegate_team(
                "Overlap sequential team",
                [{"agent": "claude", "prompt": "Overlap seq"}],
                str(ws),
                timeout_seconds=30,
            )

        await orch.team_workers[team_id]
        assert orch.team_status(team_id)["team"]["state"] == "completed"
    finally:
        await orch.close()


@pytest.mark.asyncio
async def test_desktop_orchestrator_nonvisible_team_forwards_team_id(tmp_path):
    from harness.desktop_execution import DesktopAgentOrchestrator

    ws = tmp_path / "ws"
    ws.mkdir()
    state_file = tmp_path / "state" / "orchestrator_state.json"
    orch = DesktopAgentOrchestrator(
        executables={"claude": sys.executable},
        command_builder=lambda *a, **kw: [sys.executable, "-c", "print('desktop-bg-ok')"],
        persist_path=state_file,
    )
    try:
        res = orch.delegate_team(
            "Background team",
            [{"agent": "claude", "prompt": "Run background", "visible": False}],
            str(ws),
            timeout_seconds=30,
        )
        team_id = res["team"]["id"]
        await orch.team_workers[team_id]
        status = orch.team_status(team_id)["team"]
        assert status["state"] == "completed"
        assert len(status["jobs"]) == 1
        assert orch.jobs[status["jobs"][0]]["team_id"] == team_id
    finally:
        await orch.close()
