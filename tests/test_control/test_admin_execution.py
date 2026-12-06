"""Tests for AdminExecutionJournal."""
import asyncio
import json
import os
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from control.admin_execution import (
    AdminExecutionJournal,
    AdminExecutionBlocked,
)


@pytest.fixture
def journal(tmp_path):
    return AdminExecutionJournal(tmp_path / "admin-execution.sqlite3")


def test_begin_reserves_globally(journal):
    exec_id, fp = journal.begin(["systemctl", "start", "test.service"])
    assert len(exec_id) == 16
    assert len(fp) == 64

    state = journal.get_state(exec_id)
    assert state["state"] == "running"
    assert state["executable"] == "systemctl"
    assert state["argv"] == ["systemctl", "start", "test.service"]


def test_finish_released_and_idempotent(journal):
    exec_id, _ = journal.begin(["systemctl", "start", "test.service"])
    journal.finish(exec_id, "returned", 0)

    state = journal.get_state(exec_id)
    assert state["state"] == "returned"
    assert state["returncode"] == 0

    # Second finish on same id must fail (transition already completed)
    import pytest
    with pytest.raises(ValueError):
        journal.finish(exec_id, "returned", 0)


def test_unknown_survives_restart(journal):
    exec_id, _ = journal.begin(["systemctl", "start", "test.service"])
    journal.finish(exec_id, "unknown")

    # New journal instance should see unknown
    from control.admin_execution import AdminExecutionJournal
    journal2 = AdminExecutionJournal(journal.path)
    state = journal2.get_state(exec_id)
    assert state["state"] == "unknown"

    # Unknown blocks new execution
    from control.admin_execution import AdminExecutionBlocked
    import pytest
    with pytest.raises(AdminExecutionBlocked) as exc:
        journal2.begin(["systemctl", "start", "another.service"])
    assert state["execution_id"] == exc.value.existing_id


def test_finish_returned_requires_zero(journal):
    exec_id, _ = journal.begin(["systemctl", "start", "test.service"])
    import pytest
    with pytest.raises(ValueError):
        journal.finish(exec_id, "returned", 1)


def test_invalid_transitions(journal):
    exec_id, _ = journal.begin(["systemctl", "start", "test.service"])
    import pytest
    with pytest.raises(ValueError):
        journal.finish(exec_id, "invalid_state")
    with pytest.raises(ValueError):
        journal.finish(exec_id, "unknown", 1)
    with pytest.raises(ValueError):
        journal.finish(exec_id, "returned")  # missing returncode


def test_concurrent_reservation_collision(tmp_path):
    """Two independent journal instances hit same DB; second begin() blocks."""
    ledger = tmp_path / "calls.sqlite"
    journal1 = AdminExecutionJournal(ledger)
    journal2 = AdminExecutionJournal(ledger)

    id1, _ = journal1.begin(["systemctl", "start", "test.service"])

    from control.admin_execution import AdminExecutionBlocked
    import pytest
    with pytest.raises(AdminExecutionBlocked):
        journal2.begin(["systemctl", "start", "another.service"])


def test_restart_unknown_blocks_new(journal):
    exec_id, _ = journal.begin(["systemctl", "start", "test.service"])
    journal.finish(exec_id, "unknown")

    # New process sees unknown and blocks
    from control.admin_execution import AdminExecutionJournal, AdminExecutionBlocked
    import pytest
    j2 = AdminExecutionJournal(journal.path)
    with pytest.raises(AdminExecutionBlocked) as exc:
        j2.begin(["systemctl", "start", "another.service"])
    assert exc.value.existing_id == exec_id


def test_zero_returncode_allows_returned(journal):
    exec_id, _ = journal.begin(["true"])
    journal.finish(exec_id, "returned", 0)
    state = journal.get_state(exec_id)
    assert state["state"] == "returned"


def test_invalid_terminal_state_rejected(journal):
    import pytest
    with pytest.raises(ValueError):
        AdminExecutionJournal(journal.path).finish("nonexistent", "returned", 0)
    exec_id, _ = journal.begin(["true"])
    with pytest.raises(ValueError):
        journal.finish(exec_id, "invalid_state")


def test_corrupted_db_fails_closed(tmp_path):
    """Corrupt JSON in command_json must be detected."""
    ledger = tmp_path / "bad.sqlite"
    journal = AdminExecutionJournal(ledger)
    # Directly insert corrupt JSON
    conn = sqlite3.connect(journal.path, timeout=5)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(
        "INSERT INTO executions (execution_id, fingerprint, command_json, executable, state, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("bad1", "fp", "not-valid-json", "cmd", "running", time.time())
    )
    conn.commit()
    conn.close()

    # cleanup_corrupted must detect and remove
    removed = AdminExecutionJournal(journal.path).cleanup_corrupted()
    assert removed >= 1




def test_no_sensitive_args_in_persisted_bytes(journal):
    # Test password flag filtering
    exec_id, _ = journal.begin(["sudo", "-p", "secret_password", "true"])
    journal.finish(exec_id, "returned", 0)
    state = journal.get_state(exec_id)
    assert "secret_password" not in json.dumps(state["argv"])
    assert "***" in json.dumps(state["argv"])

    # Test VAR=VALUE filtering
    exec_id2, _ = journal.begin(["bash", "-c", "PASSWORD=secret123 echo test"])
    journal.finish(exec_id2, "returned", 0)
    state2 = journal.get_state(exec_id2)
    assert "secret123" not in json.dumps(state2["argv"])
    assert "PASSWORD=***" in json.dumps(state2["argv"])


def test_threads_collision_same_ledger(tmp_path):
    """Two threads racing begin() on same ledger: only one wins."""
    from control.admin_execution import AdminExecutionBlocked
    ledger = tmp_path / "calls.sqlite"
    journal1 = AdminExecutionJournal(ledger)
    journal2 = AdminExecutionJournal(ledger)

    results = []
    errors = []

    def worker(journal):
        try:
            exec_id, _ = journal.begin(["systemctl", "start", "test.service"])
            results.append((exec_id, journal.get_state(exec_id)["state"]))
        except Exception as e:
            errors.append(e)

    t1 = threading.Thread(target=worker, args=(journal1,))
    t2 = threading.Thread(target=worker, args=(journal2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(results) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], AdminExecutionBlocked)
    assert isinstance(errors[0], AdminExecutionBlocked)