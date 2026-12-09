"""Stale workspace samples never publish, including across socket timeouts."""

import json
import os
import signal
import socket
import struct
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from kernel import workspace_observer as observer


def test_sample_completed_after_pause_resume_is_discarded(tmp_path, monkeypatch):
    class StopObserver(Exception):
        """Stop the fake serve loop after one fresh sample is published."""

    stale = observer.empty("available")
    stale["selection"]["text"] = "synthetic stale selection"
    fresh = observer.empty("available")
    fresh["selection"]["text"] = "synthetic fresh selection"

    stale_future = Mock()
    stale_future.done.side_effect = [False, False, True]
    stale_future.result.return_value = stale
    fresh_future = Mock()
    fresh_future.done.return_value = True
    fresh_future.result.return_value = fresh
    worker = MagicMock()
    worker.__enter__.return_value = worker
    worker.submit.side_effect = [stale_future, fresh_future]

    def socket_client(action):
        client = MagicMock()
        client.__enter__.return_value = client
        client.getsockopt.return_value = struct.pack("3i", os.getpid(), os.getuid(), os.getgid())
        client.recv.return_value = (json.dumps({"action": action}) + "\n").encode()
        return client

    pause_client, resume_client = socket_client("pause"), socket_client("resume")
    server = MagicMock()
    server.__enter__.return_value = server
    # Only creates a placeholder in tmp_path; no real AF_UNIX socket is opened.
    server.bind.side_effect = lambda filename: Path(filename).touch()
    server.accept.side_effect = [
        TimeoutError(),
        (pause_client, None),
        (resume_client, None),
        TimeoutError(),
        TimeoutError(),
        StopObserver(),
    ]

    # After stale completion at t=3 the daemon waits five seconds before
    # submitting again. Jump to t=10 so the fresh generation runs immediately.
    clock = iter([0, 1, 2, 3, 10, 11])
    snapshots = Mock()
    monkeypatch.setattr(observer, "awareness_root", lambda: tmp_path)
    monkeypatch.setattr(observer, "write_snapshot", snapshots)
    monkeypatch.setattr(observer, "ThreadPoolExecutor", Mock(return_value=worker))
    monkeypatch.setattr(observer, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(observer, "signal", SimpleNamespace(SIGTERM=signal.SIGTERM, signal=Mock()))
    monkeypatch.setattr(observer, "socket", SimpleNamespace(
        AF_UNIX=socket.AF_UNIX,
        SOL_SOCKET=socket.SOL_SOCKET,
        SO_PEERCRED=socket.SO_PEERCRED,
        socket=Mock(return_value=server),
        timeout=TimeoutError,
    ))

    with pytest.raises(StopObserver):
        observer.serve()

    assert json.loads(pause_client.sendall.call_args.args[0])["paused"] is True
    assert json.loads(resume_client.sendall.call_args.args[0])["paused"] is False
    assert worker.submit.call_count == 2
    stale_future.result.assert_called_once_with()
    fresh_future.result.assert_called_once_with()
    states = [params.args[1] for params in snapshots.call_args_list]
    assert any(state["paused"] for state in states)
    assert stale not in states
    assert states.count(fresh) == 1
    assert [state for state in states if state["status"] == "available"] == [fresh]
