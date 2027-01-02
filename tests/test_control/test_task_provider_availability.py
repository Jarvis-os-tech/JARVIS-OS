"""Provider readiness must match what a durable worker can actually use."""
import json
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest

from control import task_worker
from control.config import Config
from control.task_worker import (
    Cancelled,
    Worker,
    nim_messages,
    nim_response,
    request_nim,
)
from control.tasks import TaskManager
from tests.budget_fixtures import budget_scope


@pytest.mark.parametrize("key,ready", [("", False), ("PASTE_KEY", False), ("test-key", True)])
def test_responses_provider_does_not_admit_tasks_without_a_usable_key(tmp_path, monkeypatch, key, ready):
    monkeypatch.setenv("OPENAI_API_KEY", key)
    monkeypatch.setattr("voice.config.load_env", lambda *_: None)
    monkeypatch.setattr("control.tasks.shutil.which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    manager = TaskManager(Config(tasks_root=str(tmp_path)))

    assert manager.providers()["responses"]["available"] is ready
    if not ready:
        with pytest.raises(ValueError, match="Provider credential missing: configure OPENAI_API_KEY"):
            manager.submit("Read a sample", ["Describe the result"], "missing-key")
        assert manager.list()["tasks"] == []


@pytest.mark.parametrize("key,model,ready", [
    ("", "nvidia/model", False), ("PASTE_KEY", "nvidia/model", False),
    ("synthetic-nim-key", "", False), ("synthetic-nim-key", "nvidia/model", True),
])
def test_nim_provider_requires_key_model_and_sandbox(tmp_path, monkeypatch, key, model, ready):
    monkeypatch.setenv("NVIDIA_NIM_API_KEY", key)
    monkeypatch.setattr("voice.config.load_env", lambda *_: None)
    monkeypatch.setattr("control.tasks.shutil.which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    config = Config(tasks_root=str(tmp_path), tasks_nim_model=model)
    manager = TaskManager(config)
    assert manager.providers()["nim"] == {"available": ready, "model": model}
    if not ready:
        with pytest.raises(ValueError, match="tasks.nim_model"):
            manager.submit("Read a sample", ["Describe the result"], "missing-nim-key", provider="nim")
        assert manager.list()["tasks"] == []
    else:
        supervisor = Mock()
        supervisor.state.return_value = "inactive"
        manager = TaskManager(config, supervisor)
        task = manager.submit("Read a sample", ["Describe the result"], "nim", provider="nim")
        assert task["spec"]["provider"] == "nim"
        assert task["model"] == model
        assert task["result"] is None
        assert manager.store.get(task["id"])["settings"]["model"] == model
        manager.store.finish(task["id"], "blocked", "stopped")
        resumed = manager.resume(task["id"])
        assert resumed["model"] == model
        assert manager.store.get(task["id"])["settings"]["model"] == model
        assert manager.status(task["id"])["spec"]["provider"] == "nim"


@pytest.mark.parametrize("cap,expected", [(1, "blocked"), (2, "completed")])
def test_nim_task_writes_and_verifies_only_with_budget(tmp_path, monkeypatch, cap, expected):
    monkeypatch.setenv("NVIDIA_NIM_API_KEY", "synthetic-nim-key")
    monkeypatch.setattr("voice.config.load_env", lambda *_: None)
    monkeypatch.setattr("control.tasks.shutil.which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    requests = []

    def respond(request, timeout):
        body = json.loads(request.data)
        requests.append(body)
        assert body["model"] == "nvidia/model"
        assert request.get_header("Authorization") == "Bearer synthetic-nim-key"
        assert b"synthetic-nim-key" not in request.data
        if len(requests) == 1:
            name, args = "write_file", {"path": "answer.txt", "content": "42"}
        else:
            receipt = body["messages"][-1]
            assert receipt["role"] == "tool" and json.loads(receipt["content"])["bytes"] == 2
            name, args = "finish", {"outcome": "completed", "summary": "Verified", "artifacts": ["answer.txt"],
                                    "checks": [{"criterion": 0, "argv": ["test", "-s", "answer.txt"]}]}
        call = {"id": name, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
        return BytesIO(json.dumps({"choices": [{"finish_reason": "tool_calls",
                                                "message": {"tool_calls": [call]}}]}).encode())

    monkeypatch.setattr(task_worker.urllib.request, "build_opener", lambda _: Mock(open=respond))
    with budget_scope(("nim", "nvidia/model"), cap=cap):
        manager = TaskManager(Config(tasks_root=str(tmp_path), tasks_nim_model="nvidia/model"), Mock())
        task = manager.submit("Save 42", ["Nonempty answer"], "answer", provider="nim")
        worker = Worker(manager.store, task["id"])

        def verify(argv, *_):
            passed = argv == ["/usr/bin/true"] or (
                argv == ["test", "-s", "answer.txt"] and (worker.workspace / "answer.txt").read_text() == "42")
            return {"exit_code": 0 if passed else 1, "status": "completed", "id": "check"}

        monkeypatch.setattr(worker, "run_command", verify)
        worker.run()
        status = manager.status(task["id"])
        assert status["status"] == expected, status["summary"]
        assert len(requests) == cap
        if expected == "completed":
            assert status["result"]["checks"][0]["passed"]


def test_nim_history_and_tool_receipts_round_trip_across_steps():
    history = [
        {"role": "user", "content": "task"},
        {"type": "function_call", "call_id": "c1", "name": "list_files", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "c1", "output": '{"files": []}'},
        {"type": "function_call", "call_id": "c2", "name": "finish", "arguments": '{"outcome":"blocked"}'},
        {"type": "function_call_output", "call_id": "c2", "output": '{"saved": true}'},
    ]
    messages = nim_messages(history)
    assert messages == [
        {"role": "user", "content": "task"},
        {"role": "assistant", "tool_calls": [{"id": "c1", "type": "function",
          "function": {"name": "list_files", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": '{"files": []}'},
        {"role": "assistant", "tool_calls": [{"id": "c2", "type": "function",
          "function": {"name": "finish", "arguments": '{"outcome":"blocked"}'}}]},
        {"role": "tool", "tool_call_id": "c2", "content": '{"saved": true}'},
    ]


def test_nim_response_normalizes_tools_and_rejects_incomplete_output():
    response = nim_response({"id": "r", "choices": [{"finish_reason": "tool_calls", "message": {
        "tool_calls": [{"id": "c", "function": {"name": "run", "arguments": {"argv": ["true"]}}}]}}],
        "usage": {"prompt_tokens": 4, "completion_tokens": 2}})
    assert response["status"] == "completed"
    assert response["output"][0]["arguments"] == '{"argv": ["true"]}'
    assert response["usage"] == {"input_tokens": 4, "output_tokens": 2}
    assert nim_response({"choices": [{"finish_reason": "length", "message": {"tool_calls": []}}]})["status"] == "incomplete"
    with pytest.raises(RuntimeError, match="invalid choice list"):
        nim_response({"choices": []})


def test_nim_request_uses_fixed_endpoint_budget_and_redacts_http_body(monkeypatch):
    seen = {}
    class Opener:
        def open(self, request, timeout):
            seen.update(url=request.full_url, auth=request.get_header("Authorization"), timeout=timeout)
            raise task_worker.urllib.error.HTTPError(request.full_url, 401, "no", {}, None)

    monkeypatch.setattr(task_worker.urllib.request, "build_opener", lambda handler: Opener())
    monkeypatch.setattr(task_worker.budget, "reserve", lambda provider, model: seen.update(budget=(provider, model)))
    payload = {"model": "nim/model", "messages": [], "tools": [], "max_output_tokens": 100}
    with pytest.raises(RuntimeError, match="HTTP 401") as exc:
        request_nim(payload, "never-print-this-key")
    assert "never-print-this-key" not in str(exc.value)
    assert seen == {"budget": ("nim", "nim/model"),
                    "url": "https://integrate.api.nvidia.com/v1/chat/completions",
                    "auth": "Bearer never-print-this-key", "timeout": 45}


def test_admission_persists_before_launch_and_deduplicates_after_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("NVIDIA_NIM_API_KEY", "test-key")
    monkeypatch.setattr("control.tasks.shutil.which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    supervisor = Mock()
    manager = TaskManager(Config(tasks_root=str(tmp_path)), supervisor)
    spec = ("Read a sample", ["Describe the result"], "read-sample")

    def check_launch(root, task):
        assert manager.store.get(task["id"]) == task
        workspace = Path(task["workspace"])
        assert workspace == root / task["id"] / "workspace"
        assert workspace.is_dir() and workspace.stat().st_mode & 0o777 == 0o700

    supervisor.start.side_effect = check_launch
    task = manager.submit(*spec)
    restarted = TaskManager(manager.config, supervisor)
    assert restarted.status(task["id"]) == task == restarted.submit(*spec)
    with pytest.raises(ValueError, match="different specification"):
        restarted.submit("Different goal", *spec[1:])
    supervisor.start.assert_called_once()


def test_missing_isolation_rejects_without_record_or_launch(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("NVIDIA_NIM_API_KEY", "test-key")
    monkeypatch.setattr("control.tasks.shutil.which", lambda _: None)
    supervisor = Mock()
    manager = TaskManager(Config(tasks_root=str(tmp_path)), supervisor)
    with pytest.raises(ValueError, match="install bwrap"):
        manager.submit("Read a sample", ["Describe the result"], "read-sample")
    assert manager.store.all() == []
    supervisor.start.assert_not_called()


def test_provider_reads_configured_key_before_declaring_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("voice.config.load_env", lambda *_: monkeypatch.setenv("OPENAI_API_KEY", "configured-key"))
    monkeypatch.setattr("control.tasks.shutil.which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    manager = TaskManager(Config(tasks_root=str(tmp_path)))

    assert manager.providers()["responses"]["available"] is True


def test_worker_refuses_placeholder_key_without_model_request(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "PASTE_KEY")
    monkeypatch.setattr("voice.config.load_env", lambda *_: None)
    worker = Worker.__new__(Worker)
    worker.settings = {"api_key_env": "OPENAI_API_KEY"}

    with pytest.raises(RuntimeError, match="Worker API key unavailable"):
        worker.responses()


@pytest.fixture
def manager(tmp_path, monkeypatch):
    supervisor = Mock()
    supervisor.state.return_value = "inactive"
    tasks = TaskManager(Config(tasks_root=str(tmp_path)), supervisor)
    monkeypatch.setattr(tasks, "providers", lambda: {"responses": {"available": True}})
    return tasks


@pytest.mark.parametrize("operation", ["status", "cancel"])
def test_late_supervisor_reply_cannot_finish_resumed_attempt(manager, operation):
    identity = manager.submit("Analyze", ["Report"], "first")["id"]
    old = Worker(manager.store, identity)
    with manager.store.connect() as db:
        db.execute("UPDATE tasks SET data=json_set(data, '$.updated_at', 0)")

    def resume_before_reply(unit):
        assert unit == old.task["unit"]
        manager.supervisor.state.side_effect = None
        manager.store.finish(identity, "interrupted", "Stopped", stopped=True)
        manager.resume(identity)
        return "inactive"

    manager.supervisor.state.side_effect = resume_before_reply
    resumed = getattr(manager, operation)(identity)
    assert resumed["attempt"] == 2 and resumed["status"] == "queued"
    with pytest.raises(Cancelled):
        old.update(summary="Old progress")
    old.run()
    assert manager.cancel(identity, expected_attempt=1) == resumed
    assert manager.status(identity) == resumed
    assert not manager.store.get(identity)["cancel_requested"]
    assert len(manager.store.notices()) == 1


def test_worker_exit_cannot_confirm_a_still_active_process_group(manager):
    identity = manager.submit("Analyze", ["Report"], "cancel")["id"]
    worker = Worker(manager.store, identity)
    manager.supervisor.stop.side_effect = lambda _: worker.run()
    manager.supervisor.state.return_value = "active"
    with pytest.raises(RuntimeError, match="not confirmed"):
        manager.cancel(identity)
    assert manager.store.notices() == []
    manager.supervisor.state.return_value = "inactive"
    assert manager.cancel(identity)["status"] == "cancelled"


def test_stale_worker_cannot_publish_a_late_tool_result(manager, monkeypatch):
    identity = manager.submit("Analyze", ["Report"], "tool")["id"]
    worker = Worker(manager.store, identity)
    call = {"call_id": "operation", "name": "list_files", "arguments": "{}"}

    def resume_during_tool(*_):
        manager.store.finish(identity, "interrupted", "Lost worker")
        manager.resume(identity)
        return {"files": ["obsolete"]}

    monkeypatch.setattr(worker, "tool", resume_during_tool)
    with pytest.raises(Cancelled):
        worker.execute_call(call)
    replacement = Worker(manager.store, identity)
    assert "uncertain" in replacement.execute_call(call)["error"]


def test_admission_reconciles_resumed_worker_outside_display_history(manager):
    identity = manager.submit("Analyze", ["Report"], "first")["id"]
    manager.store.finish(identity, "blocked", "Waiting")
    with manager.store.connect() as db:
        db.executemany("INSERT INTO tasks(id, data) VALUES(?, ?)",
                       [(f"{n:032x}", json.dumps({"status": "completed"})) for n in range(51)])
    manager.resume(identity)
    with manager.store.connect() as db:
        db.execute("UPDATE tasks SET data=json_set(data, '$.updated_at', 0) WHERE id=?", (identity,))
    assert manager.submit("Next", ["Report"], "next")["status"] == "queued"
    assert manager.store.get(identity)["status"] == "interrupted"
