"""Unit tests for privileged execution, core OS package denylist protection,
and full-range system tools.
"""
import io
import json
import os
import signal
import struct
import subprocess
from unittest.mock import DEFAULT, MagicMock, call, patch

import pytest

from control.config import Config
from control.package_manager import uninstall_package
from control.privileged import (
    build_btrfs_snapshot_command,
    execute_general_command,
    execute_manage_packages,
    execute_manage_system_service,
    execute_modify_system_config,
    run_privileged_action,
)
from control.security import (
    CORE_PROTECTED_PACKAGES,
    TIER_DANGEROUS,
    ProtectedPackageError,
    check_package_removal,
    get_admin_tier,
    is_protected_package,
    redact_text,
    validate_package_removal,
)
from control.skills import ControlSkills, UnifiedSkills

# --- 1. Denylist Protection Tests ---

def test_core_protected_packages_contains_required_components():
    required = {
        'base', 'bash', 'btrfs-progs', 'coreutils', 'cryptsetup', 'filesystem',
        'glibc', 'hyprland', 'linux', 'linux-cachyos', 'linux-omarchy',
        'openssl', 'pacman', 'pam', 'pipewire', 'shadow', 'sudo', 'systemd',
        'wireplumber',
    }
    for pkg in required:
        assert pkg in CORE_PROTECTED_PACKAGES
        assert is_protected_package(pkg) is True

def test_system_update_is_confirmation_tier():
    assert get_admin_tier('manage_packages', {'action': 'update_system'}) == TIER_DANGEROUS


def test_redact_text_includes_private_connector_credentials(tmp_path, monkeypatch):
    from connectors import credentials

    secret_dir = tmp_path / 'secrets'
    secret_dir.mkdir(mode=0o700)
    credential_file = secret_dir / 'credentials.env'
    credential_file.write_text('SYNTHETIC_API_KEY=synthetic-secret-value\n')
    credential_file.chmod(0o600)
    monkeypatch.setattr(credentials, 'PROJECT_ROOT', tmp_path)
    monkeypatch.setattr(credentials, 'SECRET_DIR', secret_dir)
    assert redact_text('provider echoed synthetic-secret-value') == 'provider echoed [redacted]'


def test_denylist_blocks_critical_packages():
    # Specific verification targets
    for pkg in ('linux-cachyos', 'hyprland', 'pipewire', 'systemd', 'sudo'):
        with pytest.raises(ProtectedPackageError) as exc_info:
            check_package_removal(pkg)
        assert pkg in str(exc_info.value)
        assert validate_package_removal(pkg) is not None


def test_denylist_allows_safe_packages():
    for pkg in ('vlc', 'neovim', 'htop', 'firefox', 'ripgrep'):
        assert is_protected_package(pkg) is False
        assert validate_package_removal(pkg) is None
        # Does not raise
        check_package_removal(pkg)


def test_package_manager_blocks_protected_packages():
    for pkg in ('linux-cachyos', 'hyprland', 'pipewire'):
        result = uninstall_package(pkg)
        assert result.startswith("ERROR:")
        assert "critical OS package" in result or "protected" in result


# --- 2. Privileged Execution Engine Tests ---

def test_build_btrfs_snapshot_command():
    cmd = ["pacman", "-Rns", "--noconfirm", "vlc"]
    wrapped = build_btrfs_snapshot_command(cmd)
    assert wrapped[0] == "bash"
    assert wrapped[1] == "-c"
    assert "snapper" in wrapped[2]
    assert "btrfs subvolume snapshot" in wrapped[2]
    assert "pacman -Rns --noconfirm vlc" in wrapped[2]


@patch("control.privileged.subprocess.run")
@patch("control.privileged.get_voice_listening_muted", return_value=False)
@patch("control.privileged.set_voice_listening_paused", return_value=True)
@patch("control.privileged.speak_explanation")
def test_run_privileged_action_normal(mock_speak, mock_pause, _status, mock_run):
    mock_run.return_value = MagicMock(returncode=0, stdout="Success output", stderr="")
    
    res = run_privileged_action(
        command=["systemctl", "restart", "bluetooth"],
        reason="Restarting bluetooth service",
        destructive=False
    )

    assert res["ok"] is True
    assert res["output"] == "Success output"
    mock_speak.assert_called_once_with("Restarting bluetooth service")
    assert mock_pause.call_args_list == [call(True), call(False)]

def test_run_privileged_action_redacts_command_metadata_and_output(monkeypatch):
    secret = 'synthetic-command-secret-9381'
    with patch.dict(os.environ, {'SYNTHETIC_API_KEY': secret}), \
            patch('control.privileged.subprocess.run',
                  return_value=subprocess.CompletedProcess([], 0, secret, '')), \
            patch('control.privileged.get_voice_listening_muted', return_value=True), \
            patch('control.privileged.speak_explanation'):
        result = run_privileged_action(['printf', secret], reason='')
    assert result['output'] == '[redacted]'
    assert result['command'] == 'printf [redacted]'


@pytest.mark.parametrize("status,ack,restore", [
    ({"status": "ok", "muted": False, "desktop_context": "x" * 5000}, {"status": "ok", "muted": True}, True),
    ({"status": "error", "muted": False}, {"status": "ok", "muted": True}, False),
    ({"status": "ok", "muted": 0}, {"status": "ok", "muted": True}, False),
    ({"status": "ok", "muted": True}, {"status": "ok", "muted": True}, False),
    ({"status": "ok", "muted": False}, {"status": "ok", "muted": False}, False),
    ({"status": "ok", "muted": False}, {"error": "mute not available"}, False),
])
def test_askpass_only_restores_a_confirmed_voice_transition(status, ack, restore):
    replies = [status, ack, {"status": "ok", "muted": False}]
    with patch("kernel.ipc.socket.socket") as factory, \
            patch("control.privileged.child_env", return_value={}), \
            patch("control.privileged.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")):
        sock = factory.return_value.__enter__.return_value
        sock.getsockopt.return_value = struct.pack("iII", os.getpid(), os.getuid(), os.getgid())
        sock.makefile.side_effect = [io.BytesIO((json.dumps(reply) + "\n").encode()) for reply in replies]
        run_privileged_action(["true"], reason="")
        requests = [json.loads(c.args[0]) for c in sock.sendall.call_args_list]
        expected = [{"command": "status"}]
        if status.get("status") == "ok" and status.get("muted") is False:
            expected.append({"command": "set_mute", "muted": True})
            if restore:
                expected.append({"command": "set_mute", "muted": False})
        assert requests == expected


@patch("control.privileged.subprocess.run")
@patch("control.privileged.get_voice_listening_muted", return_value=None)
@patch("control.privileged.set_voice_listening_paused")
@patch("control.privileged.speak_explanation")
def test_run_privileged_action_destructive_triggers_snapshot(mock_speak, mock_pause, _status, mock_run):
    mock_run.return_value = MagicMock(returncode=0, stdout="Uninstalled", stderr="")
    
    res = run_privileged_action(
        command=["pacman", "-Rns", "--noconfirm", "vlc"],
        reason="Uninstalling VLC",
        destructive=True
    )

    assert res["ok"] is True
    assert res["destructive"] is True
    call_args = mock_run.call_args[0][0]
    assert call_args[0] == "sudo"
    assert call_args[1] == "-A"
    assert "snapper" in call_args[4]  # Inside the batch script


# --- 3. Full-Range Tool Handlers Tests ---

def test_execute_manage_packages_blocks_denylist():
    res = execute_manage_packages("remove", ["linux-cachyos"])
    assert res["ok"] is False
    assert "critical OS package" in res["output"]


@patch("control.privileged.subprocess.run")
@patch("control.privileged.shutil.which")
def test_execute_manage_packages_remove_mise(mock_which, mock_run):
    mock_which.side_effect = lambda cmd: f"/usr/bin/{cmd}"
    # mise which returns 0 (installed), mise unuse returns 0, mise uninstall returns 0
    mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

    res = execute_manage_packages("remove", ["claude"])
    assert res["ok"] is True
    assert "Successfully uninstalled claude from mise" in res["output"]


@patch("control.privileged.subprocess.run")
@patch("control.privileged.shutil.which")
@patch("control.privileged.run_privileged_action")
def test_execute_manage_packages_remove_pacman(mock_priv, mock_which, mock_run):
    mock_which.side_effect = lambda cmd: f"/usr/bin/{cmd}"
    # mise which fails (not in mise), flatpak fails (not in flatpak), pacman -Q succeeds (in pacman)
    def run_side_effect(cmd, *args, **kwargs):
        if cmd[0] == "/usr/bin/mise" or cmd[0] == "/usr/bin/flatpak":
            return MagicMock(returncode=1, stdout="", stderr="")
        if cmd[0] == "/usr/bin/pacman" and cmd[1] == "-Q":
            return MagicMock(returncode=0, stdout="vlc 3.0", stderr="")
        return MagicMock(returncode=0, stdout="", stderr="")
    mock_run.side_effect = run_side_effect
    mock_priv.return_value = {"ok": True, "output": "removed", "code": 0}

    res = execute_manage_packages("remove", ["vlc"])
    assert res["ok"] is True
    mock_priv.assert_called_once()
    assert mock_priv.call_args[1]["destructive"] is True


@patch("control.privileged.subprocess.run")
@patch("control.privileged.shutil.which")
@patch("control.privileged.run_privileged_action")
def test_execute_manage_packages_remove_nonexistent_no_sudo(mock_priv, mock_which, mock_run):
    mock_which.side_effect = lambda cmd: f"/usr/bin/{cmd}"
    # All queries return returncode=1 (not found anywhere)
    mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="")

    res = execute_manage_packages("remove", ["completely-fake-package-xyz"])
    assert res["ok"] is False
    assert "not installed" in res["output"]
    # Verify run_privileged_action was NEVER called!
    mock_priv.assert_not_called()


def test_close_app_executor_call():
    from control.tools import Executor
    executor = Executor(Config(dry_run=False, allow_shell=True))
    with patch.object(executor, "_query_json", return_value=[
        {"class": "foot", "initialClass": "foot", "title": "Claude session", "address": "0x1234abcd"}
    ]), patch.object(executor, "_tool_hypr_dispatch", return_value=MagicMock(ok=True)):
        res = executor.call("close_app", {"app": "claude"})
        assert res.ok is True
        assert "0x1234abcd" in res.output
        executor._tool_hypr_dispatch.return_value = MagicMock(ok=False)
        with patch("control.tools.os.kill") as kill:
            assert not executor.call("close_app", {"app": "claude"}).ok
            kill.assert_not_called()


@patch("control.privileged.subprocess.run")
@patch("control.privileged.shutil.which", side_effect=lambda cmd: f"/usr/bin/{cmd}")
@patch("control.privileged.run_privileged_action")
def test_mixed_package_removal_reports_mise_failure(mock_priv, _mock_which, mock_run):
    def run(cmd, **kwargs):
        command = cmd[0].rsplit("/", 1)[-1]
        succeeds = (command == "mise" and cmd[-1] == "claude" and cmd[1] != "uninstall")
        succeeds |= command == "pacman" and cmd[1:] == ["-Q", "vlc"]
        return MagicMock(returncode=0 if succeeds else 1, stdout="", stderr="")

    mock_run.side_effect = run
    mock_priv.return_value = {"ok": True, "code": 0, "output": "Removed vlc"}
    result = execute_manage_packages("remove", ["claude", "vlc"])
    assert not result["ok"]
    assert "mise removal of claude" in result["output"]
    assert "Removed vlc" in result["output"]
    assert mock_priv.call_args.args[0][-1:] == ["vlc"]


def test_mixed_removal_preserves_success_after_later_timeout():
    def run(cmd, **kwargs):
        if cmd[:2] == ["/usr/bin/flatpak", "uninstall"]:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        success = ((cmd[0] == "/usr/bin/mise" and cmd[-1] == "claude")
                   or cmd == ["/usr/bin/flatpak", "info", "example.app"])
        return subprocess.CompletedProcess(cmd, 0 if success else 1, "", "")

    with patch("control.privileged.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), \
         patch("control.privileged.subprocess.run", side_effect=run):
        result = execute_manage_packages("remove", ["claude", "example.app"])
    assert result["code"] == 124 and not result["ok"]
    assert "Successfully uninstalled claude" in result["output"]
    assert "example.app" in result["output"] and "outcome unknown" in result["output"]


@patch("control.privileged.run_privileged_action")
def test_execute_manage_packages_install(mock_priv):
    mock_priv.return_value = {"ok": True, "output": "installed", "code": 0}
    res = execute_manage_packages("install", ["vlc"])
    assert res["ok"] is True
    mock_priv.assert_called_once()
    assert mock_priv.call_args[1]["destructive"] is False


@patch("control.privileged.subprocess.run")
def test_execute_manage_system_service_user_scope(mock_run):
    mock_run.return_value = MagicMock(returncode=0, stdout="active", stderr="")
    res = execute_manage_system_service("jarvis-voice", "status", scope="user")
    assert res["ok"] is True
    mock_run.assert_called_with(["systemctl", "--user", "status", "jarvis-voice.service"], capture_output=True, text=True, timeout=30, check=False)


@patch("control.privileged.run_privileged_action")
def test_execute_manage_system_service_system_scope_restart(mock_priv):
    mock_priv.return_value = {"ok": True, "output": "restarted", "code": 0}
    res = execute_manage_system_service("docker", "restart", scope="system")
    assert res["ok"] is True
    mock_priv.assert_called_once()


# --- 4. UnifiedSkills Declarations and Execution Tests ---

@pytest.mark.asyncio
async def test_unified_skills_has_system_tools():
    ctrl = ControlSkills(Config())
    unified = UnifiedSkills(control_skills=ctrl)
    
    names = {t["name"] for t in unified.declarations}
    for expected in ("manage_packages", "manage_system_service", "modify_system_config", "execute_system_command"):
        assert expected in names, f"{expected} missing from UnifiedSkills declarations"


@pytest.mark.asyncio
async def test_unified_skills_package_denylist_execution():
    ctrl = ControlSkills(Config())
    unified = UnifiedSkills(control_skills=ctrl)
    
    result = await unified.execute("manage_packages", {"action": "remove", "packages": ["hyprland"]})
    assert "critical OS package" in result


ADMIN_REQUESTS = [
    ("manage_packages", {"action": "remove", "packages": ["vlc"]}),
    ("manage_system_service", {"unit": "synthetic.service", "action": "stop"}),
    ("modify_system_config", {"path": "/etc/synthetic.conf", "patch_or_content": "enabled=true"}),
    ("execute_system_command", {"command": "printf synthetic"}),
]


@pytest.fixture
def blocked_admin_handlers():
    with patch.multiple(
        "control.privileged",
        execute_manage_packages=DEFAULT,
        execute_manage_system_service=DEFAULT,
        execute_modify_system_config=DEFAULT,
        execute_general_command=DEFAULT,
    ) as handlers:
        for handler in handlers.values():
            handler.side_effect = AssertionError("Administrative handler must not run")
        yield
        for handler in handlers.values():
            handler.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,args", ADMIN_REQUESTS)
async def test_unified_skills_without_control_rejects_admin_tools(name, args, blocked_admin_handlers):
    unified = UnifiedSkills()
    admin_names = {name for name, _ in ADMIN_REQUESTS}
    assert admin_names.isdisjoint(tool["name"] for tool in unified.declarations)
    assert admin_names.isdisjoint(tool["name"] for tool in unified.live_declarations)
    with pytest.raises(ValueError, match=f"Control skills not available for {name}"):
        await unified.execute(name, args)


@pytest.mark.asyncio
@pytest.mark.parametrize("args,reason", [
    ({"command": "rm -rf /synthetic-target"}, "blocked by deny rule"),
    ({"command": "printf synthetic", "requires_sudo": True}, "Forbidden administrator action"),
])
async def test_unified_skills_admin_denial_precedes_confirmation(args, reason, blocked_admin_handlers):
    ctrl = ControlSkills(Config())
    try:
        unified = UnifiedSkills(control_skills=ctrl)
        result = await unified.execute("execute_system_command", args)
        assert result.startswith("ERROR: refused:")
        assert reason in result
        assert ctrl.executor.pending_approval() is None
    finally:
        await ctrl.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,args", ADMIN_REQUESTS)
async def test_unified_skills_admin_confirmation_preserves_dry_run(name, args, blocked_admin_handlers):
    ctrl = ControlSkills(Config(dry_run=True))
    try:
        unified = UnifiedSkills(control_skills=ctrl)
        result = await unified.execute(name, args)
        assert "needs spoken confirmation" in result
        assert ctrl.executor.pending == (name, args)
        result = await ctrl.confirm_local()
        assert result.startswith("[dry-run] would run:")
        assert ctrl.executor.pending_approval() is None
    finally:
        await ctrl.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name,args", [
    ("manage_packages", {"action": "install", "packages": ["vlc"]}),
    ("manage_system_service", {"unit": "synthetic.service", "action": "start"}),
])
async def test_unified_skills_admin_dry_run_skips_handlers(name, args, blocked_admin_handlers):
    ctrl = ControlSkills(Config(dry_run=True))
    try:
        unified = UnifiedSkills(control_skills=ctrl)
        result = await unified.execute(name, args)
        assert result.startswith("[dry-run] would run:")
        assert ctrl.executor.pending_approval() is None
    finally:
        await ctrl.close()


# --- 5. Multi-Angle Hardening Tests ---

def test_normalize_package_name_and_prefix_family_blocking():
    from control.security import normalize_package_name

    # Normalization tests
    assert normalize_package_name("extra/hyprland") == "hyprland"
    assert normalize_package_name("core/linux>=6.0") == "linux"
    assert normalize_package_name("community/vlc") == "vlc"

    # Family prefix protections
    family_protected = [
        "extra/hyprland",
        "hyprland-git",
        "pipewire-pulse",
        "pipewire-alsa",
        "wireplumber-git",
        "linux-zen",
        "linux-hardened",
        "systemd-libs",
        "systemd-sysvcompat",
        "sudo-git",
        "hyprland>=0.40.0",
        "pipewire-audio>=1.0",
    ]
    for pkg in family_protected:
        assert is_protected_package(pkg) is True, f"Expected {pkg} to be recognized as protected"
        with pytest.raises(ProtectedPackageError):
            check_package_removal(pkg)

    # Safe package variants should still be permitted
    safe_pkgs = ["vlc", "extra/vlc", "neovim-qt", "firefox-developer-edition"]
    for pkg in safe_pkgs:
        assert is_protected_package(pkg) is False, f"Expected {pkg} to be allowed"
        check_package_removal(pkg)


def test_flag_injection_rejection_in_package_removal():
    for flag in ("--nodeps", "-f", "-R", "--cascade"):
        with pytest.raises(ProtectedPackageError) as exc_info:
            check_package_removal([flag, "vlc"])
        assert "Invalid package name argument" in str(exc_info.value)

        err = validate_package_removal([flag, "htop"])
        assert err is not None
        assert "Invalid package name argument" in err


def test_critical_system_services_protection():
    # Blocking stop, disable, mask on critical infrastructure
    critical_cases = [
        ("dbus", "stop"),
        ("dbus.service", "disable"),
        ("pipewire", "stop"),
        ("pipewire.service", "mask"),
        ("wireplumber", "stop"),
        ("systemd-journald", "stop"),
        ("systemd-logind", "stop"),
        ("jarvis-voice", "stop"),
        ("hyprland", "stop"),
    ]
    for unit, action in critical_cases:
        res = execute_manage_system_service(unit, action, scope="system")
        assert res["ok"] is False
        assert "Refusing to" in res["output"]
        assert "protected core system service" in res["output"]

    # Allowed safe inspection or restart on services
    with patch("control.privileged.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="active", stderr="")
        res_status = execute_manage_system_service("pipewire", "status", scope="user")
        assert res_status["ok"] is True


def test_execute_manage_packages_install_flag_filtering_and_yay_fallback():
    # Reject flag injection on install
    res_flags = execute_manage_packages("install", ["--nodeps", "-f"])
    assert res_flags["ok"] is False
    assert "No valid package names provided" in res_flags["output"]

    # When pacman fails with 'target not found', fallback to unprivileged yay with SUDO_ASKPASS
    with patch("control.privileged.run_privileged_action") as mock_pacman, \
         patch("control.privileged.subprocess.run") as mock_yay, \
         patch("control.privileged.get_voice_listening_muted", return_value=None), \
         patch("control.privileged.set_voice_listening_paused", return_value=True) as pause:
        
        mock_pacman.return_value = {"ok": False, "output": "error: target not found: custom-aur-pkg", "code": 1}
        mock_yay.return_value = MagicMock(returncode=0, stdout="Installed from AUR", stderr="")

        res = execute_manage_packages("install", ["custom-aur-pkg"])
        assert res["ok"] is True
        assert "Installed from AUR" in res["output"]
        pause.assert_not_called()

        # Confirm yay was called unprivileged directly without sudo
        yay_cmd = mock_yay.call_args[0][0]
        assert yay_cmd[0] == "yay"
        assert yay_cmd[1] == "-S"
        assert "custom-aur-pkg" in yay_cmd


def _update_config(target, *, system, append=False, before_batch=None):
    def run_without_sudo(command, *, reason, destructive, input_text):
        assert command[:2] == ["bash", "-c"] and destructive
        assert command[4] == str(target.parent)
        if before_batch:
            before_batch()
        proc = subprocess.run(command, input=input_text, capture_output=True, text=True, check=False)
        return {"ok": proc.returncode == 0, "output": proc.stderr, "code": proc.returncode}

    with patch("control.privileged.os.access", return_value=not system), \
            patch("control.privileged.run_privileged_action", side_effect=run_without_sudo) as privileged:
        result = execute_modify_system_config(str(target), "new\n", append=append)
        if result["ok"]:
            assert privileged.call_count == int(system)
        return result


def test_new_system_config_uses_private_mode_without_backup(tmp_path):
    target = tmp_path / "config"
    result = _update_config(target, system=True)
    assert result["ok"], result
    assert target.read_text() == "new\n"
    assert target.stat().st_mode & 0o777 == 0o600
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("system", [False, True])
@pytest.mark.parametrize("append", [False, True])
def test_config_update_preserves_mode_and_backs_up_exact_bytes(tmp_path, system, append):
    target = tmp_path / "test 'configuration' $HOME"
    backup = tmp_path / f"{target.name}.jarvis.bak"
    target.write_bytes(b"old\xff\n")
    target.chmod(0o640)
    backup.write_bytes(b"older\n")
    result = _update_config(target, system=system, append=append)
    assert result["ok"], result
    assert target.read_bytes() == (b"old\xff\nnew\n" if append else b"new\n")
    assert backup.read_bytes() == b"old\xff\n"
    assert target.stat().st_mode & 0o777 == backup.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("system", [False, True])
def test_config_backup_failure_leaves_original_untouched(tmp_path, system):
    # An ordinary target can fit even when its backup exceeds NAME_MAX.
    target = tmp_path / ("x" * 255)
    target.write_text("old")
    result = _update_config(target, system=system)
    assert not result["ok"]
    assert target.read_text() == "old"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("which", ["target", "backup"])
def test_config_symlink_is_refused_before_authentication(tmp_path, which):
    target = tmp_path / "config"
    victim = tmp_path / "victim"
    victim.write_text("untouched")
    link = target if which == "target" else tmp_path / "config.jarvis.bak"
    link.symlink_to(victim)
    with patch("control.privileged.os.access", return_value=False), \
            patch("control.privileged.run_privileged_action") as privileged:
        assert not execute_modify_system_config(str(target), "new")["ok"]
        privileged.assert_not_called()
    assert link.is_symlink() and victim.read_text() == "untouched"


@pytest.mark.parametrize("which", ["target", "backup"])
def test_config_rechecks_symlinks_after_authentication(tmp_path, which):
    target = tmp_path / "config"
    target.write_text("old")
    victim = tmp_path / "victim"
    victim.write_text("untouched")
    link = target if which == "target" else tmp_path / "config.jarvis.bak"

    def swap():
        link.unlink(missing_ok=True)
        link.symlink_to(victim)

    result = _update_config(target, system=True, before_batch=swap)
    assert not result["ok"]
    assert link.is_symlink() and victim.read_text() == "untouched"
    if which == "backup":
        assert target.read_text() == "old"


def test_config_rechecks_parent_after_authentication(tmp_path):
    parent = tmp_path / "configs"
    parent.mkdir()
    old_parent = tmp_path / "original"
    target = parent / "config"
    target.write_text("old")

    def swap():
        parent.rename(old_parent)
        parent.symlink_to(old_parent, target_is_directory=True)

    result = _update_config(target, system=True, before_batch=swap)
    assert not result["ok"]
    assert target.read_text() == "old"
    assert not (parent / "config.jarvis.bak").exists()


def test_jarvis_askpass_graceful_exit_without_display():
    import subprocess
    import sys
    from pathlib import Path

    askpass_path = Path(__file__).parent.parent.parent / "bin" / "jarvis-askpass"
    # Execute with stripped DISPLAY and WAYLAND_DISPLAY
    env = {"PATH": "/usr/bin:/bin"}
    proc = subprocess.run([sys.executable, str(askpass_path)], check=False, env=env, capture_output=True, text=True)
    assert proc.returncode == 1
    assert "failed initializing display dialog" in proc.stderr


def test_askpass_bash_syntax_and_clean_privileged_resolution():
    import subprocess
    from pathlib import Path

    from control import privileged

    repo_root = Path(__file__).parent.parent.parent
    askpass = repo_root / "bin" / "askpass"
    jarvis_askpass = repo_root / "bin" / "jarvis-askpass"

    bash_check = subprocess.run(
        ["bash", "-n", str(askpass), str(jarvis_askpass)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert bash_check.returncode == 0, bash_check.stderr
    assert "/home/g0pi" not in askpass.read_text(encoding="utf-8")
    assert "JARVIS OS" not in askpass.read_text(encoding="utf-8")
    assert "/home/g0pi" not in str(privileged._resolve_askpass_bin())
    assert privileged._resolve_askpass_bin().name == "jarvis-askpass"


def test_askpass_unreachable_display_fails_fast_without_hanging():
    import os
    from pathlib import Path

    from control import askpass_dialog

    askpass_path = Path(__file__).parent.parent.parent / "bin" / "askpass"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "DISPLAY": ":999",
    }
    proc = subprocess.run(
        [str(askpass_path)],
        check=False,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=3,
    )
    assert proc.returncode == 1
    assert "failed initializing display dialog" in proc.stderr
    assert askpass_dialog._is_x11_reachable(":999") is False
    assert askpass_dialog._is_wayland_reachable("wayland-nonexistent-999") is False



@pytest.mark.parametrize("unit,action,scope", [
    ("--all", "stop", "user"),
    ("*", "stop", "system"),
    ("foo.service bar.service", "stop", "user"),
    ("foo\nbar", "start", "system"),
    ("foo", "edit", "system"),
    ("foo", "daemon-reexec", "user"),
    ("foo", "--global", "user"),
    ("foo", "start", "unexpected"),
    (None, "start", "user"),
])
def test_service_controller_rejects_invalid_targets_before_dispatch(unit, action, scope):
    with patch("control.privileged.subprocess.run") as run, \
            patch("control.privileged.run_privileged_action") as privileged:
        result = execute_manage_system_service(unit, action, scope)
        assert result["ok"] is False
        run.assert_not_called()
        privileged.assert_not_called()


@pytest.mark.parametrize("action", ["stop", "disable", "mask"])
def test_protected_user_service_cannot_bypass_system_scope_guard(action):
    with patch("control.privileged.subprocess.run") as run, \
            patch("control.privileged.run_privileged_action") as privileged:
        result = execute_manage_system_service("jarvis-voice", action, "user")
        assert result["ok"] is False
        assert "protected core system service" in result["output"]
        run.assert_not_called()
        privileged.assert_not_called()


@pytest.mark.parametrize("command,requires_sudo", [
    ("id", True),
    ("pacman -S example", True),
    ("printf test", "false"),
    (["id"], False),
])
def test_general_command_cannot_open_an_unrestricted_privileged_shell(command, requires_sudo):
    with patch("control.privileged.subprocess.run") as run, \
            patch("control.privileged.run_privileged_action") as privileged:
        result = execute_general_command(command, requires_sudo)
        assert result["ok"] is False
        run.assert_not_called()
        privileged.assert_not_called()


def test_nonprivileged_shell_disables_setuid_privilege_escalation(monkeypatch):
    monkeypatch.setenv("COMPOSIO_MCP_KEY", "ck_synthetic_secret_1234567890")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySyntheticTestKey123456789012345")
    with patch("control.privileged.subprocess.run",
               return_value=MagicMock(returncode=0, stdout="ok", stderr="")) as run:
        result = execute_general_command("printf ok")
        assert result["ok"] is True
        run.assert_called_once()
        args, kwargs = run.call_args
        assert args[0] == ["/usr/bin/setpriv", "--no-new-privs", "--", "bash", "-c", "printf ok"]
        assert kwargs["capture_output"] is True
        assert kwargs["text"] is True
        assert kwargs["timeout"] == 120
        assert kwargs["check"] is False
        assert "COMPOSIO_MCP_KEY" not in kwargs["env"]
        assert "GEMINI_API_KEY" not in kwargs["env"]


def test_security_redaction_and_destructive_google_gates():
    from control import dag_workflows, execution_policy, security
    from control.tools import Executor

    # Google destructive tools require confirmation directly and via execute_domain_tool
    for tool_name in (
        "gmail_send_draft",
        "calendar_delete_event",
        "calendar_delete_calendar",
        "google.gmail_send_draft",
        "google.calendar_delete_event",
        "google.calendar_delete_calendar",
    ):
        assert security.get_admin_tier(tool_name) == security.TIER_DANGEROUS
        assert execution_policy.requires_confirmation(tool_name) is True
        assert security.get_admin_tier("execute_domain_tool", {"tool_name": tool_name}) == security.TIER_DANGEROUS
        assert execution_policy.requires_confirmation("execute_domain_tool", {"tool_name": tool_name}) is True

    # Expanded credential shapes redact properly
    samples = [
        "AIza" + "A" * 35,
        "gsk_" + "B" * 24,
        "nvapi-" + "C" * 24,
        "xoxb-" + "1234567890-abcdef",
        "sk_live_" + "D" * 24,
        "glpat-" + "E" * 24,
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature123456",
        "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----",
    ]
    for sample in samples:
        assert security.redact_text(sample) == "[redacted]", sample

    # sensitive_name strips MCP/custom *_KEY vars from child_env
    assert security.sensitive_name("COMPOSIO_MCP_KEY") is True
    assert security.sensitive_name("CUSTOM_VOICE_KEY") is True
    assert security.sensitive_name("PATH") is False

    # workflow_dag execute rejects actions without explicit plan + approval_digest
    res = Executor(Config())._tool_workflow_dag(
        action="execute",
        actions=[{"action_id": "s1", "tool": "system_query", "args": {"topic": "uptime"}}],
    )
    assert res.ok is False
    assert "plan object and owner approval_digest" in res.output

    # mask is treated as destructive (pre-change Btrfs snapshot)
    with patch("control.privileged.run_privileged_action", return_value={"ok": True, "output": "", "code": 0}) as priv:
        execute_manage_system_service("dummy", "mask", "system")
        assert priv.call_args.kwargs["destructive"] is True

    # _session_is_locked fails closed when omarchy-shell is missing or errors
    ex = Executor(Config())
    with patch("control.tools.shutil.which", return_value=None):
        assert ex._session_is_locked() is True
    with patch("control.tools.shutil.which", return_value="/usr/bin/omarchy-shell"), \
            patch.object(ex, "_shell", return_value=MagicMock(ok=False, output="")):
        assert ex._session_is_locked() is True
    with patch("control.tools.shutil.which", return_value="/usr/bin/omarchy-shell"), \
            patch.object(ex, "_shell", return_value=MagicMock(ok=True, output="false\n")):
        assert ex._session_is_locked() is False

    # EventScheduler.fire refuses unapproved execution
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        store = dag_workflows.WorkflowStore(Path(td) / "wf.sqlite")
        store.register_workflow(
            "no_self_sign",
            [{"action_id": "s1", "tool": "system_query", "args": {"topic": "uptime"}}],
            {"kind": "manual"},
        )
        sched = dag_workflows.EventScheduler(store, dag_workflows.DAGEngine(store), lambda: ex)
        with pytest.raises(dag_workflows.WorkflowError, match="approval_required"):
            sched.fire("no_self_sign")

    # run_privileged_action preserves already-muted mic state
    with patch("control.privileged.subprocess.run", return_value=MagicMock(returncode=0, stdout="", stderr="")), \
            patch("control.privileged.speak_explanation"), \
            patch("control.privileged.get_voice_listening_muted", return_value=True), \
            patch("control.privileged.set_voice_listening_paused") as pause:
        run_privileged_action(["systemctl", "restart", "bluetooth"])
        pause.assert_not_called()


def test_get_admin_tier_fails_closed_for_unknown_and_legacy_subactions():
    from control import security

    assert security.get_admin_tier("completely_unknown_tool") == security.TIER_FORBIDDEN
    assert security.get_admin_tier("system_control_extension", {"category": "media", "action": "bogus"}) == security.TIER_FORBIDDEN
    assert security.get_admin_tier("system_control_extension", {"category": "user_service", "action": "enable"}) == security.TIER_FORBIDDEN
    assert security.get_admin_tier("system_control_extension", {"category": "audio_output", "action": "delete"}) == security.TIER_FORBIDDEN
    assert security.get_admin_tier("system_control_extension", {"category": "audio_output", "action": "list"}) == security.TIER_SAFE
    assert security.get_admin_tier("system_control_extension", {"category": "media", "action": "status"}) == security.TIER_SAFE
    assert security.get_admin_tier("system_control_extension", {"category": "media", "action": "stop"}) == security.TIER_SAFE
    assert security.get_admin_tier("system_control_extension", {"category": "user_service", "action": "stop"}) == security.TIER_DANGEROUS


@pytest.mark.parametrize("code", [1, 126])
def test_sudo_authentication_denial_never_reports_success_or_retries(code):
    with patch("control.privileged.subprocess.run",
               return_value=MagicMock(returncode=code, stdout="", stderr="")) as run, \
            patch("control.privileged.speak_explanation"), \
            patch("control.privileged.get_voice_listening_muted", return_value=None), \
            patch("control.privileged.set_voice_listening_paused"):
        result = run_privileged_action(["systemctl", "start", "disposable-test.service"])
        assert result["ok"] is False
        assert result["code"] == code
        run.assert_called_once()
        assert run.call_args.args[0][:2] == ["sudo", "-A"]


def test_privileged_timeout_is_a_failure_and_is_not_replayed():
    with patch("control.privileged.subprocess.run",
               side_effect=subprocess.TimeoutExpired("sudo", 1)) as run, \
            patch("control.privileged.speak_explanation"), \
            patch("control.privileged.get_voice_listening_muted", return_value=False), \
            patch("control.privileged.set_voice_listening_paused", return_value=True) as pause:
        result = run_privileged_action(["systemctl", "start", "disposable-test.service"], timeout=1)
        assert result["ok"] is False
        assert result["code"] == 124
        run.assert_called_once()
        assert pause.call_args_list == [call(True), call(False)]


def test_privileged_workflow_stop_terminates_and_reaps_process_group():
    from control import lifecycle

    proc = MagicMock(pid=321, returncode=-signal.SIGTERM)
    proc.communicate.side_effect = [
        subprocess.TimeoutExpired("sudo", 0.1),
        ("", ""),
    ]
    cancelled = MagicMock(side_effect=[False, True])
    token = lifecycle.workflow_cancelled.set(cancelled)
    try:
        with patch("control.privileged.subprocess.Popen", return_value=proc) as popen, \
                patch("control.privileged.os.killpg") as killpg, \
                patch("control.privileged.speak_explanation"), \
                patch("control.privileged.get_voice_listening_muted", return_value=False), \
                patch("control.privileged.set_voice_listening_paused", return_value=True) as pause:
            result = run_privileged_action(["systemctl", "start", "disposable-test.service"])
    finally:
        lifecycle.workflow_cancelled.reset(token)

    assert result["ok"] is False
    assert result["code"] == 130
    assert "outcome unknown" in result["output"]
    popen.assert_called_once()
    assert popen.call_args.kwargs["start_new_session"] is True
    killpg.assert_called_once_with(proc.pid, signal.SIGTERM)
    assert proc.communicate.call_count == 2
    assert pause.call_args_list == [call(True), call(False)]
