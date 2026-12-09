"""Provider readiness must match what a durable worker can actually use."""
import pytest

from control.config import Config
from control.task_worker import Worker
from control.tasks import TaskManager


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


@pytest.mark.parametrize("key", ["", "PASTE_KEY", "synthetic-nim-key"])
def test_nim_provider_requires_a_usable_key_before_admission(tmp_path, monkeypatch, key):
    monkeypatch.setenv("NVIDIA_NIM_API_KEY", key)
    monkeypatch.setattr("voice.config.load_env", lambda *_: None)
    monkeypatch.setattr("control.tasks.shutil.which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    manager = TaskManager(Config(tasks_root=str(tmp_path)))
    assert manager.providers()["nim"] == {"available": False, "model": ""}
    with pytest.raises(ValueError, match="NIM provider not configured"):
        manager.submit("Read a sample", ["Describe the result"], "missing-nim-key", provider="nim")
    assert manager.list()["tasks"] == []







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


def test_ready_submission_creates_private_workspace_once(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    monkeypatch.setattr("voice.config.load_env", lambda *_: None)
    monkeypatch.setattr("control.tasks.shutil.which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    starts = []

    class RecordingSupervisor:
        def start(self, root, task):
            starts.append((root, task["id"], task["unit"]))
            assert (root / task["id"] / "workspace").is_dir()
            assert manager.store.get(task["id"])["workspace"] == task["workspace"]

    manager = TaskManager(Config(tasks_root=str(tmp_path)), supervisor=RecordingSupervisor())
    goal, criteria, key = "Read a sample", ["Describe the result"], "sample-request"
    task = manager.submit(goal, criteria, key)
    workspace = tmp_path / task["id"] / "workspace"

    assert len(task["id"]) == 32 and bytes.fromhex(task["id"]).hex() == task["id"]
    assert task["workspace"] == str(workspace)
    assert workspace.stat().st_mode & 0o777 == 0o700
    assert manager.submit(goal, criteria, key)["id"] == task["id"]
    with pytest.raises(ValueError, match="request_key already belongs to a different specification"):
        manager.submit("Read a different sample", criteria, key)
    assert starts == [(tmp_path, task["id"], f"oma-task-{task['id']}-1.service")]
