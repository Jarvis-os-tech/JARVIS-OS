"""Independent service-state verification for administrative operations.

Does not mutate system state; uses fixed argv with short timeout.
"""
from __future__ import annotations

import json
import subprocess
from typing import Dict, Tuple

ALLOWED_ACTIONS = frozenset({
    "start", "stop", "restart", "reload", "enable", "disable",
    "mask", "unmask", "status", "is-active", "is-enabled",
})

ALLOWED_SCOPES = frozenset({"system", "user"})

class VerificationError(Exception):
    """Raised when verification cannot determine state."""
    pass


def _systemctl_args(scope: str, action: str, unit: str) -> list[str]:
    """Build fixed argv for systemctl."""
    if scope == "user":
        base = ["systemctl", "--user"]
    else:
        base = ["systemctl"]
    return base + [action, unit]


def verify_service_state(unit: str, action: str, scope: str) -> dict:
    """Verify service state after an administrative action.

    Returns dict with keys:
    - verified: bool (True if state matches expected postcondition)
    - detail: str (human-readable description)
    - observed: dict (raw observations: returncode, stdout, stderr)
    """
    if scope not in {"system", "user"}:
        return {"verified": False, "detail": f"Invalid scope: {scope}",
                "observed": {"returncode": -1, "stdout": "", "stderr": "invalid scope"}}

    if action not in ALLOWED_ACTIONS:
        return {"verified": False, "detail": f"Unsupported action: {action}",
                "observed": {"returncode": -1, "stdout": "", "stderr": "unsupported action"}}

    try:
        if action in ("start", "restart", "reload"):
            return _verify_active(unit, scope)
        elif action == "stop":
            return _verify_inactive(unit, scope)
        elif action == "enable":
            return _verify_enabled(unit, scope)
        elif action == "disable":
            return _verify_disabled(unit, scope)
        elif action == "mask":
            return _verify_masked(unit, scope)
        elif action == "unmask":
            return _verify_unmasked(unit, scope)
        elif action in ("status", "is-active", "is-enabled"):
            # Read-only queries don't imply a postcondition
            return _verify_status(unit, scope, action)
        else:
            return {
                "verified": False,
                "detail": f"Unsupported action for verification: {action}",
                "observed": {"returncode": -1, "stdout": "", "stderr": "unsupported action"}
            }
    except subprocess.TimeoutExpired:
        return {"verified": False, "detail": "Verification timed out",
                "observed": {"returncode": -1, "stdout": "", "stderr": "timeout"}}
    except FileNotFoundError:
        return {"verified": False, "detail": "systemctl not found",
                "observed": {"returncode": -1, "stdout": "", "stderr": "systemctl missing"}}
    except Exception as exc:
        return {"verified": False, "detail": f"Verification error: {exc}",
                "observed": {"returncode": -1, "stdout": "", "stderr": str(exc)}}


def _run_systemctl(scope: str, action: str, unit: str) -> subprocess.CompletedProcess:
    """Execute systemctl with fixed argv and short timeout."""
    cmd = _systemctl_args(scope, action, unit)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=5,
    )


def _verify_active(unit: str, scope: str) -> dict:
    """Verify service is active (running)."""
    proc = _run_systemctl(scope, "is-active", unit)
    if proc.returncode == 0 and proc.stdout.strip() == "active":
        return {
            "verified": True,
            "detail": f"Service {unit} is active",
            "observed": {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr}
        }
    return {
        "verified": False,
        "detail": f"Service {unit} is not active (is-active returned {proc.returncode}, stdout={proc.stdout.strip()})",
        "observed": {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr}
    }


def _verify_inactive(unit: str, scope: str) -> dict:
    """Verify service is inactive (stopped)."""
    proc = _run_systemctl(scope, "is-active", unit)
    if proc.returncode == 3 and proc.stdout.strip() == "inactive":
        return {
            "verified": True,
            "detail": f"Service {unit} is inactive",
            "observed": {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr}
        }
    # returncode 1/3 are both inactive states; 0 is active
    if proc.returncode in (1, 3) and proc.stdout.strip() in ("inactive", "deactivating", "failed"):
        return {
            "verified": True,
            "detail": f"Service {unit} is inactive",
            "observed": {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr}
        }
    return {
        "verified": False,
        "detail": f"Service {unit} may still be active (is-active returned {proc.returncode}, stdout={proc.stdout.strip()})",
        "observed": {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr}
    }


def _verify_enabled(unit: str, scope: str) -> dict:
    """Verify service is enabled (starts on boot/login)."""
    proc = _run_systemctl(scope, "is-enabled", unit)
    stdout = proc.stdout.strip()
    if proc.returncode == 0 and stdout in ("enabled", "enabled-runtime"):
        return {
            "verified": True,
            "detail": f"Service {unit} is enabled ({stdout})",
            "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }
    return {
        "verified": False,
        "detail": f"Service {unit} is not enabled (is-enabled returned {proc.returncode}, stdout={stdout})",
        "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
    }

def _verify_disabled(unit: str, scope: str) -> dict:
    """Verify service is disabled."""
    proc = _run_systemctl(scope, "is-enabled", unit)
    stdout = proc.stdout.strip()
    if proc.returncode == 1 and stdout in ("disabled", "disabled-runtime", "static"):
        return {
            "verified": True,
            "detail": f"Service {unit} is disabled ({stdout})",
            "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }
    return {
        "verified": False,
        "detail": f"Service {unit} may still be enabled (is-enabled returned {proc.returncode}, stdout={stdout})",
        "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }


def _verify_masked(unit: str, scope: str) -> dict:
    """Verify service is masked."""
    proc = _run_systemctl(scope, "is-enabled", unit)
    stdout = proc.stdout.strip()
    if proc.returncode == 1 and stdout in ("masked", "masked-runtime"):
        return {
            "verified": True,
            "detail": f"Service {unit} is masked ({stdout})",
            "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }
    return {
        "verified": False,
        "detail": f"Service {unit} is not masked (is-enabled returned {proc.returncode}, stdout={stdout})",
        "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }


def _verify_unmasked(unit: str, scope: str) -> dict:
    """Verify service is unmasked (not masked)."""
    proc = _run_systemctl(scope, "is-enabled", unit)
    stdout = proc.stdout.strip()
    if proc.returncode == 0 and stdout in ("enabled", "enabled-runtime", "disabled", "disabled-runtime", "static"):
        return {
            "verified": True,
            "detail": f"Service {unit} is not masked ({stdout})",
            "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }
    if proc.returncode == 1 and stdout in ("masked", "masked-runtime"):
        return {
            "verified": False,
            "detail": f"Service {unit} is still masked ({stdout})",
            "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }
    # Not masked if not in masked state
    return {
        "verified": True,
        "detail": f"Service {unit} is not masked ({stdout})",
        "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
    }


def _verify_unmasked(unit: str, scope: str) -> dict:
    """Verify service is unmasked (not masked)."""
    proc = _run_systemctl("systemctl", "is-enabled", unit)
    stdout = proc.stdout.strip()
    if proc.returncode == 0 and stdout in ("enabled", "enabled-runtime", "disabled", "disabled-runtime", "static"):
        return {
            "verified": True,
            "detail": f"Service {unit} is not masked ({stdout})",
            "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }
    if proc.returncode == 1 and stdout in ("masked", "masked-runtime"):
        return {
            "verified": False,
            "detail": f"Service {unit} is still masked ({stdout})",
            "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
        }
    # Not masked if not in masked state
    return {
        "verified": True,
        "detail": f"Service {unit} is not masked ({stdout})",
        "observed": {"returncode": proc.returncode, "stdout": stdout, "stderr": proc.stderr}
    }


def _verify_status(unit: str, scope: str, action: str) -> dict:
    """Read-only status query."""
    if action == "is-active":
        proc = _run_systemctl(scope, "is-active", unit)
        return {
            "verified": True,
            "detail": f"Service {unit} active state: {proc.stdout.strip()}",
            "observed": {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr}
        }
    elif action == "is-enabled":
        proc = _run_systemctl(scope, "is-enabled", unit)
        return {
            "verified": True,
            "detail": f"Service {unit} enabled state: {proc.stdout.strip()}",
            "observed": {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr}
        }
    else:  # status
        proc = _run_systemctl(scope, "status", unit)
        return {
            "verified": True,
            "detail": f"Service {unit} status retrieved",
            "observed": {"returncode": proc.returncode, "stdout": proc.stdout[:500], "stderr": proc.stderr[:200]}
        }