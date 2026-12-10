"""Tests for admin_verification module."""
import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from control.admin_verification import verify_service_state


def _mock_run(returncode=0, stdout="", stderr="", timeout_expired=False):
    """Helper to create a mock subprocess.run return."""
    if timeout_expired:
        raise subprocess.TimeoutExpired("systemctl", 5)
    mock = MagicMock()
    mock.returncode = returncode
    mock.stdout = stdout
    mock.stderr = stderr
    return mock


@patch("control.admin_verification.subprocess.run")
def test_verify_active_service(mock_run):
    mock_run.return_value = _mock_run(0, "active", "")
    result = verify_service_state("test.service", "start", "system")
    assert result["verified"] is True
    assert "active" in result["detail"]


@patch("control.admin_verification.subprocess.run")
def test_verify_active_service_inactive(mock_run):
    mock_run.return_value = _mock_run(1, "inactive", "")
    result = verify_service_state("test.service", "start", "system")
    assert result["verified"] is False


@patch("control.admin_verification.subprocess.run")
def test_verify_inactive_service(mock_run):
    # returncode 3 and stdout "inactive" = verified inactive
    mock_run.return_value = _mock_run(3, "inactive", "")
    result = verify_service_state("test.service", "stop", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_verify_inactive_service_failed(mock_run):
    # returncode 0 but stdout "active" = still running
    mock_run.return_value = _mock_run(0, "active", "")
    result = verify_service_state("test.service", "stop", "system")
    assert result["verified"] is False


@patch("control.admin_verification.subprocess.run")
def test_verify_enabled(mock_run):
    mock_run.return_value = _mock_run(0, "enabled", "")
    result = verify_service_state("test.service", "enable", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_verify_disabled(mock_run):
    mock_run.return_value = _mock_run(1, "disabled", "")
    result = verify_service_state("test.service", "disable", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_verify_masked(mock_run):
    mock_run.return_value = _mock_run(1, "masked", "")
    result = verify_service_state("test.service", "mask", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_verify_unmasked(mock_run):
    mock_run.return_value = _mock_run(0, "enabled", "")
    result = verify_service_state("test.service", "unmask", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_verify_unmasked_still_masked(mock_run):
    mock_run.return_value = _mock_run(1, "masked", "")
    result = verify_service_state("test.service", "unmask", "system")
    assert result["verified"] is False


@patch("control.admin_verification.subprocess.run")
def test_verify_status(mock_run):
    mock_run.return_value = _mock_run(0, "active", "")
    result = verify_service_state("test.service", "is-active", "system")
    assert result["verified"] is True
    assert "active" in result["detail"]


@patch("control.admin_verification.subprocess.run")
def test_verify_status_enabled(mock_run):
    mock_run.return_value = _mock_run(0, "enabled", "")
    result = verify_service_state("test.service", "is-enabled", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_verify_status_status(mock_run):
    mock_run.return_value = _mock_run(0, "active\nrunning", "")
    result = verify_service_state("test.service", "status", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_invalid_action_rejected(mock_run):
    result = verify_service_state("test.service", "invalid_action", "system")
    assert result["verified"] is False
    assert "Unsupported action" in result["detail"]


@patch("control.admin_verification.subprocess.run")
def test_invalid_scope_rejected(mock_run):
    result = verify_service_state("test.service", "start", "invalid")
    assert result["verified"] is False
    assert "Invalid scope" in result["detail"]


@patch("control.admin_verification.subprocess.run")
def test_timeout_returns_false(mock_run):
    import subprocess
    mock_run.side_effect = subprocess.TimeoutExpired("systemctl", 5)
    result = verify_service_state("test.service", "start", "system")
    assert result["verified"] is False
    assert "timed out" in result["detail"]


@patch("control.admin_verification.subprocess.run")
def test_missing_systemctl_returns_false(mock_run):
    mock_run.side_effect = FileNotFoundError()
    result = verify_service_state("test.service", "start", "system")
    assert result["verified"] is False
    assert "not found" in result["detail"]


@patch("control.admin_verification.subprocess.run")
def test_user_scope_uses_systemctl_user(mock_run):
    mock_run.return_value = _mock_run(0, "active", "")
    result = verify_service_state("test.service", "start", "user")
    assert result["verified"] is True
    mock_run.assert_called()
    args = mock_run.call_args.args[0]
    assert "--user" in args


@patch("control.admin_verification.subprocess.run")
def test_read_only_actions_return_verified_true(mock_run):
    mock_run.return_value = _mock_run(0, "active", "")
    result = verify_service_state("test.service", "status", "system")
    assert result["verified"] is True

    result = verify_service_state("test.service", "is-active", "system")
    assert result["verified"] is True

    result = verify_service_state("test.service", "is-enabled", "system")
    assert result["verified"] is True


@patch("control.admin_verification.subprocess.run")
def test_unknown_systemctl_output_returns_unverified(mock_run):
    mock_run.return_value = _mock_run(0, "reloading", "")
    result = verify_service_state("test.service", "start", "system")
    assert result["verified"] is False


@patch("control.admin_verification.subprocess.run")
def test_timeout_exception_returns_false(mock_run):
    import subprocess
    mock_run.side_effect = subprocess.TimeoutExpired("systemctl", 5)
    result = verify_service_state("test.service", "start", "system")
    assert result["verified"] is False
    assert "timed out" in result["detail"]


@patch("control.admin_verification.subprocess.run")
def test_unknown_exception_returns_false(mock_run):
    mock_run.side_effect = Exception("unexpected")
    result = verify_service_state("test.service", "start", "system")
    assert result["verified"] is False
    assert "error" in result["detail"].lower()


@patch("control.admin_verification.subprocess.run")
def test_verify_unmasked_user_scope_uses_systemctl_user(mock_run):
    mock_run.return_value = _mock_run(0, "enabled", "")
    result = verify_service_state("test.service", "unmask", "user")
    assert result["verified"] is True
    mock_run.assert_called_once()
    args = mock_run.call_args.args[0]
    assert args == ["systemctl", "--user", "is-enabled", "test.service"]
