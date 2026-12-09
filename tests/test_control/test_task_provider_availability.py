"""Provider readiness must match what a durable worker can actually use."""
from pathlib import Path
from unittest.mock import Mock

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
