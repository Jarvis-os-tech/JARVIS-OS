import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_JARVIS = REPO_ROOT / "bin" / "jarvis"
SCRIPT_POWER = REPO_ROOT / "scripts" / "jarvis_power.py"


def test_cli_power_status():
    proc = subprocess.run([sys.executable, str(SCRIPT_POWER), "status"], capture_output=True, text=True, check=True)
    assert "No system power action is waiting for confirmation" in proc.stdout


def test_cli_shutdown_interactive_cancellation():
    proc = subprocess.run([sys.executable, str(SCRIPT_POWER), "shutdown"], check=False, input="n\n", capture_output=True, text=True)
    assert proc.returncode == 1
    assert "cancelled" in proc.stdout.lower()


def test_cli_restart_interactive_cancellation():
    proc = subprocess.run([sys.executable, str(SCRIPT_POWER), "restart"], check=False, input="no\n", capture_output=True, text=True)
    assert proc.returncode == 1
    assert "cancelled" in proc.stdout.lower()


def test_cli_lock_interactive_cancellation():
    proc = subprocess.run([sys.executable, str(SCRIPT_POWER), "lock"], check=False, input="n\n", capture_output=True, text=True)
    assert proc.returncode == 1
    assert "cancelled" in proc.stdout.lower()

def test_cli_yes_confirms_with_original_receipt(monkeypatch):
    from scripts import jarvis_power

    calls = []
    monkeypatch.setattr(
        jarvis_power.POWER_MANAGER,
        "request_action",
        lambda action, confirm, delay: calls.append(("request", action, confirm, delay))
        or {"status": "needs_confirmation", "approval_id": "power:test"},
    )
    monkeypatch.setattr(
        jarvis_power.POWER_MANAGER,
        "confirm_action",
        lambda phrase, delay, approval_id: calls.append(("confirm", phrase, delay, approval_id))
        or {"status": "confirmed", "message": "restart accepted"},
    )

    assert jarvis_power.main(["reboot", "-y"]) == 0
    assert calls == [
        ("request", "reboot", False, 2.0),
        ("confirm", "yes", 2.0, "power:test"),
    ]


def test_session_check_waits_for_shell_unit_to_become_active(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "shell-starting"
    systemctl = fake_bin / "systemctl"
    systemctl.write_text(
        "#!/usr/bin/env bash\n"
        "if [[ \"$2\" == is-active && \"$4\" == jarvis-shell.service && ! -e "
        + repr(str(marker))
        + " ]]; then touch "
        + repr(str(marker))
        + "; exit 1; fi\n"
        "if [[ \"$2\" == is-active ]]; then exit 0; fi\n"
        "exit 1\n",
        encoding="utf-8",
    )
    systemctl.chmod(0o755)
    result = subprocess.run(
        [str(REPO_ROOT / "bin/jarvis-session"), "check"],
        env={**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
             "HYPRLAND_INSTANCE_SIGNATURE": "test"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0
