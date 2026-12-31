import time
import subprocess
from unittest.mock import MagicMock

import pytest

from skills.system_power import SystemPowerManager


@pytest.fixture(autouse=True)
def isolated_power_widgets(monkeypatch):
    monkeypatch.setattr(SystemPowerManager, "_show_confirmation_widget", lambda *args: None)
    monkeypatch.setattr(SystemPowerManager, "_dismiss_confirmation_widget", lambda *args: None)


def test_power_manager_shutdown_requires_confirmation():
    mock_run = MagicMock()
    mgr = SystemPowerManager(run_cmd=mock_run)

    # Request shutdown without confirmation
    res = mgr.request_action("shutdown", confirm=False)
    assert res["status"] == "needs_confirmation"
    assert res["action"] == "shutdown"
    assert "shut down" in res["prompt"]
    assert mock_run.call_count == 0

    # Confirm shutdown
    res_confirm = mgr.confirm_action("yes", delay=0, approval_id=res["approval_id"])
    assert res_confirm["status"] == "executing"
    assert res_confirm["confirmed"] is True
    time.sleep(0.05)
    mock_run.assert_called_once()
    args, _ = mock_run.call_args
    assert any(x in args[0] for x in ("poweroff", "shutdown"))


def test_power_manager_restart_sequence():
    mock_run = MagicMock()
    mgr = SystemPowerManager(run_cmd=mock_run)

    res = mgr.request_action("restart", confirm=False)
    assert res["status"] == "needs_confirmation"
    assert res["action"] == "restart"
    assert "restart" in res["prompt"]

    res_confirm = mgr.confirm_action("confirm", delay=0, approval_id=res["approval_id"])
    assert res_confirm["status"] == "executing"
    time.sleep(0.05)
    mock_run.assert_called_once()
    args, _ = mock_run.call_args
    assert "reboot" in args[0]

def test_power_manager_accepts_explicit_reboot_confirmation_with_original_receipt():
    mock_run = MagicMock()
    mgr = SystemPowerManager(run_cmd=mock_run)
    held = mgr.request_action("restart", confirm=False)

    result = mgr.confirm_action("Proceed with reboot.", delay=0, approval_id=held["approval_id"])

    assert result["status"] == "executing"
    time.sleep(0.05)
    args, _ = mock_run.call_args
    assert "reboot" in args[0] and "poweroff" not in args[0]


def test_power_manager_reports_power_command_failure():
    run = MagicMock(return_value=subprocess.CompletedProcess(["systemctl", "reboot"], 1, "", "denied"))
    mgr = SystemPowerManager(run_cmd=run)
    held = mgr.request_action("restart")
    result = mgr.confirm_action("yes", delay=0, approval_id=held["approval_id"])
    assert result["status"] == "error"
    assert "denied" in result["message"]
    run.assert_called_once()



def test_power_manager_lock_screen_sequence():
    mock_run = MagicMock()
    mock_run.return_value.returncode = 0
    mgr = SystemPowerManager(run_cmd=mock_run)

    res = mgr.request_action("lock_screen", confirm=False)
    assert res["status"] == "needs_confirmation"
    assert res["action"] == "lock_screen"

    res_confirm = mgr.confirm_action("do it", approval_id=res["approval_id"])
    assert res_confirm["status"] == "locked"
    assert res_confirm["confirmed"] is True
    mock_run.assert_called_once()
    args, _ = mock_run.call_args
    assert any(x in str(args[0]) for x in ("lock-session", "lock"))


def test_power_manager_boolean_is_not_confirmation():
    mock_run = MagicMock()
    mgr = SystemPowerManager(run_cmd=mock_run)
    assert mgr.request_action("lock_screen", confirm=True)["status"] == "error"
    held = mgr.request_action("lock_screen")
    assert mgr.request_action("lock_screen", confirm=True)["status"] == "error"
    assert mgr.get_pending()["approval_id"] == held["approval_id"]
    mock_run.assert_not_called()


def test_power_manager_cancellation():
    mock_run = MagicMock()
    mgr = SystemPowerManager(run_cmd=mock_run)

    mgr.request_action("shutdown", confirm=False)
    assert mgr.get_pending() is not None

    res_cancel = mgr.cancel_action()
    assert res_cancel["status"] == "cancelled"
    assert "Cancelled" in res_cancel["message"]
    assert mgr.get_pending() is None
    assert mock_run.call_count == 0


def test_power_manager_unrecognized_confirmation_phrase():
    mock_run = MagicMock()
    mgr = SystemPowerManager(run_cmd=mock_run)

    held = mgr.request_action("restart", confirm=False)
    res = mgr.confirm_action("maybe later", approval_id=held["approval_id"])
    assert res["status"] == "error"
    assert "did not clearly confirm" in res["message"]
    # Still pending
    assert mgr.get_pending() is not None
    assert mock_run.call_count == 0


def test_power_manager_confirm_without_pending():
    mgr = SystemPowerManager()
    res = mgr.confirm_action("yes")
    assert res["status"] == "error"
    assert "no longer pending" in res["message"]


@pytest.mark.parametrize("phrase", ["", "maybe", "yes?", "yes if it is safe", "lock phone", "lock another screen"])
def test_power_manager_ambiguous_phrase_keeps_exact_receipt(phrase):
    run = MagicMock()
    mgr = SystemPowerManager(run_cmd=run)
    held = mgr.request_action("lock")
    result = mgr.confirm_action(phrase, approval_id=held["approval_id"])
    assert result["status"] == "error"
    assert mgr.get_pending()["approval_id"] == held["approval_id"]
    run.assert_not_called()


def test_power_receipt_target_domain_expiry_and_replay(monkeypatch):
    run = MagicMock()
    mgr = SystemPowerManager(run_cmd=run)
    original = mgr.request_action("shutdown")
    mgr.cancel_action()
    held = mgr.request_action("lock")
    for receipt in (None, original["approval_id"], held["approval_id"].removeprefix("power:")):
        assert mgr.confirm_action("yes", approval_id=receipt)["status"] == "error"
    assert mgr.get_pending()["action"] == "lock"
    run.assert_not_called()
    assert mgr.confirm_action("yes", approval_id=held["approval_id"])["status"] == "locked"
    assert mgr.confirm_action("yes", approval_id=held["approval_id"])["status"] == "error"
    assert run.call_count == 1
    expired = mgr.request_action("lock")
    created = mgr.get_pending()["created_at"]
    monkeypatch.setattr("skills.system_power.time.monotonic", lambda: created + 61)
    assert mgr.confirm_action("yes", approval_id=expired["approval_id"])["status"] == "error"
    assert run.call_count == 1


def test_power_negative_confirmation_never_executes():
    run = MagicMock()
    mgr = SystemPowerManager(run_cmd=run)
    held = mgr.request_action("lock")
    assert mgr.confirm_action("yes but don't do it", approval_id=held["approval_id"])["status"] == "cancelled"
    assert mgr.get_pending() is None
    run.assert_not_called()


def test_power_confirmation_cannot_change_restart_target():
    run = MagicMock()
    mgr = SystemPowerManager(run_cmd=run)
    held = mgr.request_action("restart")
    assert mgr.confirm_action("restart phone", approval_id=held["approval_id"])["status"] == "error"
    run.assert_not_called()
    assert mgr.get_pending()["approval_id"] == held["approval_id"]
