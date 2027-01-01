"""Privileged command execution engine with SUDO_ASKPASS Wayland popup,
spoken voice rationale, microphone mute protection, and automatic pre-change Btrfs snapshots.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from kernel.ipc import user_socket

from . import lifecycle
from .security import child_env, redact_text, validate_package_removal

log = logging.getLogger('jarvis.privileged')

def _resolve_askpass_bin() -> Path:
    override = os.environ.get("JARVIS_ASKPASS_PATH")
    if override:
        return Path(override)
    which_bin = shutil.which("jarvis-askpass")
    if which_bin:
        return Path(which_bin)
    repo_candidate = Path(__file__).resolve().parents[1] / "bin" / "jarvis-askpass"
    if repo_candidate.exists():
        return repo_candidate
    return Path.home() / ".local" / "bin" / "jarvis-askpass"


ASKPASS_BIN = _resolve_askpass_bin()
SPEAK_SOCK = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "jarvis-voice-speak.sock"
_STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
CONTROL_SOCK = Path(os.environ.get("XDG_RUNTIME_DIR", _STATE_HOME)) / "jarvis" / "control.sock"

CRITICAL_SYSTEM_SERVICES = frozenset({
    "dbus.service",
    "pipewire.service",
    "wireplumber.service",
    "systemd-journald.service",
    "systemd-logind.service",
    "jarvis-voice.service",
    "hyprland.service",
})


def speak_explanation(text: str) -> None:
    """Send spoken explanation aloud to user so they know why administrator privileges are needed."""
    if not text or not text.strip():
        return
    payload = json.dumps({
        "command": "speak",
        "text": text.strip(),
        "priority": "critical",
        "source": "privileged_control",
        "dedup_key": f"priv_{abs(hash(text)) % 100000}",
        "silent": False,
        "speak": True
    }) + "\n"

    for sock_path in (SPEAK_SOCK, CONTROL_SOCK):
        if sock_path.exists():
            try:
                with user_socket(sock_path, 0.5) as s:
                    s.sendall(payload.encode())
                    _ = s.recv(1024)
                    return
            except OSError as err:
                log.debug("Speech socket error on %s: %s", sock_path, err)


def _voice_mute_request(request: dict[str, Any]) -> bool | None:
    """Read a complete control reply; desktop context can make status several KiB."""
    try:
        with user_socket(CONTROL_SOCK, 0.5) as s:
            s.sendall((json.dumps(request) + "\n").encode())
            with s.makefile("rb") as stream:
                line = stream.readline(1024 * 1024)
        if not line.endswith(b"\n"):
            return None
        data = json.loads(line.decode("utf-8"))
        if isinstance(data, dict) and data.get("status") == "ok" and type(data.get("muted")) is bool:
            return data["muted"]
    except (OSError, ValueError) as err:
        log.debug("Voice mute IPC failed on %s: %s", CONTROL_SOCK, err)
    return None


def get_voice_listening_muted() -> bool | None:
    """Query current voice mute state; returns None when unavailable."""
    return _voice_mute_request({"command": "status"})


def set_voice_listening_paused(paused: bool) -> bool:
    """Return whether the voice daemon acknowledged the requested mute state."""
    return _voice_mute_request({"command": "set_mute", "muted": paused}) is paused


def _pause_for_askpass() -> bool:
    """Only a confirmed transition from unmuted gives us permission to resume."""
    was_muted = get_voice_listening_muted()
    if was_muted is not False:
        return False
    return set_voice_listening_paused(True) is True


def build_btrfs_snapshot_command(target_cmd: list[str]) -> list[str]:
    """Wraps target command with a pre-change Btrfs snapshot in a single root batch."""
    escaped_target = " ".join(shlex.quote(c) for c in target_cmd)
    batch_script = (
        'if command -v snapper >/dev/null 2>&1; then '
        'snapper -c root create -d "jarvis-pre-$(date +%Y%m%d%H%M%S)" -t pre || true; '
        'elif [ -d /.snapshots ]; then '
        'btrfs subvolume snapshot -r / "/.snapshots/jarvis-pre-$(date +%Y%m%d%H%M%S)" 2>/dev/null || true; '
        'fi </dev/null; '
        f'exec {escaped_target}'
    )
    return ["bash", "-c", batch_script]


def run_privileged_action(
    command: list[str],
    reason: str = "Administrative privileges are required for this action.",
    destructive: bool = False,
    timeout: float = 300.0,
    *,
    input_text: str | None = None,
) -> dict[str, Any]:
    """Execute a command with root privileges using SUDO_ASKPASS, voice explanations,
    listening suppression, and automated safety snapshots.
    """
    if not command:
        return {"ok": False, "output": "Empty command provided", "code": 1}

    cmd_str = " ".join(shlex.quote(c) for c in command)

    # Step A: Spoken explanation first so the user knows WHY access is requested
    if reason:
        speak_explanation(reason)

    # Step B: Pause microphone listening during typing to prevent VAD false triggers
    resume_listening = _pause_for_askpass()

    try:
        # Step C: Prepare command batch (prepending Btrfs snapshot if destructive)
        final_cmd = build_btrfs_snapshot_command(command) if destructive else command

        # Step D: Execute via sudo -A with sanitized desktop environment
        env = child_env()
        if ASKPASS_BIN.exists():
            env["SUDO_ASKPASS"] = str(ASKPASS_BIN)
        env["JARVIS_SUDO_REASON"] = reason
        env["JARVIS_SUDO_CMD"] = redact_text(cmd_str)

        full_argv = ["sudo", "-A", *final_cmd]
        running: subprocess.Popen[str] | None = None

        cancelled = lifecycle.workflow_cancelled.get()
        if cancelled is None:
            proc = subprocess.run(
                full_argv,
                input=input_text,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout, check=False
            )
        else:
            deadline = lifecycle.workflow_deadline.get()
            started = time.monotonic()
            process = subprocess.Popen(
                full_argv,
                stdin=subprocess.PIPE if input_text is not None else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                text=True,
                start_new_session=True,
            )
            running = process
            sent_input = False
            while True:
                if cancelled() or (deadline is not None and time.monotonic() >= deadline):
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        stdout, stderr = process.communicate(timeout=1)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        stdout, stderr = process.communicate()
                    return {
                        "ok": False,
                        "output": "Privileged action cancelled; effect may have partially completed (outcome unknown).",
                        "code": 130,
                        "command": redact_text(cmd_str),
                        "destructive": destructive,
                    }
                remaining = timeout - (time.monotonic() - started)
                if deadline is not None:
                    remaining = min(remaining, deadline - time.monotonic())
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(full_argv, timeout)
                try:
                    stdout, stderr = process.communicate(
                        input=input_text if input_text is not None and not sent_input else None,
                        timeout=min(0.1, remaining),
                    )
                    break
                except subprocess.TimeoutExpired:
                    sent_input = True

            proc = subprocess.CompletedProcess(full_argv, process.returncode, stdout, stderr)

        ok = (proc.returncode == 0)
        output = redact_text((proc.stdout + ("\n" + proc.stderr if proc.stderr else "")).strip())

        if ok:
            log.info("Privileged action succeeded: %s", redact_text(cmd_str))
        else:
            log.warning("Privileged action failed (code %d): %s", proc.returncode, redact_text(output))
            if proc.returncode == 1 and not output:
                output = "Authentication cancelled or timed out."

        return {
            "ok": ok,
            "output": output,
            "code": proc.returncode,
            "command": redact_text(cmd_str),
            "destructive": destructive
        }

    except subprocess.TimeoutExpired:
        if running is not None:
            try:
                os.killpg(running.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                running.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(running.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                running.communicate()
        log.warning("Privileged action timed out after %ds: %s", timeout, redact_text(cmd_str))
        return {"ok": False, "output": f"Command timed out after {timeout} seconds", "code": 124}
    except (OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        log.error("Privileged execution error: %s", redact_text(str(exc)))
        return {"ok": False, "output": redact_text(str(exc)), "code": 1}
    finally:
        # Step B resume: Restore prior mute state after dialog dismisses
        if resume_listening:
            set_voice_listening_paused(False)


# --- Full-Range System Tool Handlers ---

def execute_manage_packages(
    action: str,
    packages: list[str] | str | None = None,
    reason: str = ""
) -> dict[str, Any]:
    """Execute package management (install, remove, search, list_installed, update_system)."""
    action = str(action).strip().lower()
    if packages is None:
        pkg_list = []
    elif isinstance(packages, str):
        pkg_list = [p.strip() for p in re.split(r'[\s,]+', packages) if p.strip()]
    else:
        pkg_list = [str(p).strip() for p in packages if str(p).strip()]

    if action == "remove":
        if not pkg_list:
            return {"ok": False, "output": "No packages specified for removal", "code": 1}
        # Check core OS package protection denylist and reject flag arguments
        err = validate_package_removal(pkg_list)
        if err:
            return {"ok": False, "output": f"ERROR: {err}", "code": 1}

        pending = list(dict.fromkeys(pkg_list))
        out_lines = []
        code = 0

        def run_removal_command(cmd, timeout):
            try:
                return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
            except subprocess.TimeoutExpired:
                return subprocess.CompletedProcess(cmd, 124, "", "Timed out; outcome unknown.")
            except OSError as error:
                return subprocess.CompletedProcess(cmd, 125, "", f"Could not start command: {error}")

        def probe(manager, option):
            nonlocal code
            found = []
            for pkg in pending[:]:
                result = run_removal_command([manager, option, pkg], 5)
                if result.returncode == 0:
                    found.append(pkg)
                elif result.returncode in (124, 125):
                    code = code or result.returncode
                    out_lines.append(f"Could not check {pkg} via {manager}: {result.stderr}")
                    pending.remove(pkg)
            return found

        # 1. Check if any package is managed by mise (user-space CLI developer tools)
        mise_bin = shutil.which("mise")
        if mise_bin:
            mise_installed = probe(mise_bin, "which")
            if mise_installed:
                for pkg in mise_installed:
                    unuse = run_removal_command([mise_bin, "unuse", "-g", pkg], 10)
                    proc_mise = (unuse if unuse.returncode in (124, 125)
                                 else run_removal_command([mise_bin, "uninstall", "--all", pkg], 30))
                    if unuse.returncode == 0 and proc_mise.returncode == 0:
                        out_lines.append(f"Successfully uninstalled {pkg} from mise.")
                    else:
                        failure = proc_mise if proc_mise.returncode else unuse
                        code = code or failure.returncode
                        out_lines.append(f"mise removal of {pkg}: {failure.stderr.strip() or failure.stdout.strip() or 'failed'}")
                pending = [pkg for pkg in pending if pkg not in mise_installed]

        # 2. Check if installed via flatpak
        flatpak_bin = shutil.which("flatpak")
        if flatpak_bin:
            flatpak_installed = probe(flatpak_bin, "info")
            if flatpak_installed:
                proc_flatpak = run_removal_command([flatpak_bin, "uninstall", "-y", *flatpak_installed], 60)
                code = code or proc_flatpak.returncode
                output = (proc_flatpak.stdout + "\n" + proc_flatpak.stderr).strip()
                action_label = "Failed to uninstall" if proc_flatpak.returncode else "Uninstalled"
                out_lines.append(f"{action_label} {', '.join(flatpak_installed)} via flatpak."
                                 + (f" {output}" if output else ""))
                pending = [pkg for pkg in pending if pkg not in flatpak_installed]

        # 3. Check if installed via pacman (system packages)
        pacman_bin = shutil.which("pacman")
        pacman_installed = probe(pacman_bin, "-Q") if pacman_bin else []

        if pacman_installed:
            spk_reason = reason or f"I need administrator access to remove package(s): {', '.join(pacman_installed)}."
            cmd = ["pacman", "-Rns", "--noconfirm", *pacman_installed]
            result = run_privileged_action(cmd, reason=spk_reason, destructive=True)
            code = code or result["code"] or (0 if result["ok"] else 1)
            out_lines.append(result["output"] + ("; outcome unknown." if result["code"] == 124 else ""))
            pending = [pkg for pkg in pending if pkg not in pacman_installed]

        # 4. Check if installed via yay (AUR packages)
        yay_bin = shutil.which("yay")
        if yay_bin:
            yay_installed = probe(yay_bin, "-Q")
            if yay_installed:
                cmd_yay = [yay_bin, "-Rns", "--noconfirm", *yay_installed]
                proc_yay = run_removal_command(cmd_yay, 60)
                code = code or proc_yay.returncode
                output = (proc_yay.stdout + "\n" + proc_yay.stderr).strip()
                action_label = "Failed to uninstall" if proc_yay.returncode else "Uninstalled"
                out_lines.append(f"{action_label} {', '.join(yay_installed)} via yay."
                                 + (f" {output}" if output else ""))
                pending = [pkg for pkg in pending if pkg not in yay_installed]

        # 5. Not installed in any package manager:
        if pending:
            code = code or 1
            out_lines.append(f"Package '{', '.join(pending)}' is not installed (checked pacman, yay, flatpak, and mise).")
        return {"ok": code == 0, "output": "\n".join(out_lines), "code": code}

    elif action == "install":
        if not pkg_list:
            return {"ok": False, "output": "No packages specified for installation", "code": 1}
        # Filter out flag arguments to prevent option injection
        clean_pkgs = [p for p in pkg_list if not p.startswith('-')]
        if not clean_pkgs:
            return {"ok": False, "output": "No valid package names provided", "code": 1}
        spk_reason = reason or f"I need administrator access to install package(s): {', '.join(clean_pkgs)}."
        cmd = ["pacman", "-S", "--noconfirm", "--needed", *clean_pkgs]
        res = run_privileged_action(cmd, reason=spk_reason, destructive=False)
        # Fallback to yay unprivileged (with SUDO_ASKPASS) for AUR packages if pacman fails to find target
        if not res["ok"] and any("target not found" in res["output"].lower() for _ in [1]):
            log.info("Pacman could not find target, attempting unprivileged yay for %s", clean_pkgs)
            cmd_yay = ["yay", "-S", "--noconfirm", "--needed", *clean_pkgs]
            env_yay = child_env()
            if ASKPASS_BIN.exists():
                env_yay["SUDO_ASKPASS"] = str(ASKPASS_BIN)
            env_yay["JARVIS_SUDO_REASON"] = spk_reason
            env_yay["JARVIS_SUDO_CMD"] = redact_text(" ".join(cmd_yay))
            resume_listening = _pause_for_askpass()
            try:
                proc_yay = subprocess.run(cmd_yay, env=env_yay, capture_output=True, text=True, timeout=300, check=False)
                return {
                    "ok": proc_yay.returncode == 0,
                    "output": redact_text((proc_yay.stdout + "\n" + proc_yay.stderr).strip()),
                    "code": proc_yay.returncode
                }
            except (OSError, subprocess.SubprocessError) as yay_err:
                return {"ok": False, "output": f"yay execution failed: {yay_err}", "code": 1}
            finally:
                if resume_listening:
                    set_voice_listening_paused(False)
        return res

    elif action == "update_system":
        spk_reason = reason or "I need administrator access to perform a full system update."
        cmd = ["pacman", "-Syu", "--noconfirm"]
        return run_privileged_action(cmd, reason=spk_reason, destructive=True)

    elif action == "search":
        query = " ".join(pkg_list) if pkg_list else ""
        if not query:
            return {"ok": False, "output": "No search query provided", "code": 1}
        proc = subprocess.run(["pacman", "-Ss", query], capture_output=True, text=True, timeout=30, check=False)
        return {"ok": proc.returncode == 0, "output": proc.stdout[:4000].strip(), "code": proc.returncode}

    elif action in ("list_installed", "query"):
        if pkg_list:
            if not all(re.fullmatch(r'[a-z0-9][a-z0-9+_.-]{0,127}', pkg) for pkg in pkg_list):
                return {'ok': False, 'output': 'Invalid package name', 'code': 1}
            proc = subprocess.run(['pacman', '-Qi', '--', *pkg_list], capture_output=True, text=True,
                                  timeout=30, check=False)
            return {'ok': proc.returncode == 0, 'output': (proc.stdout + proc.stderr).strip(), 'code': proc.returncode}
        proc = subprocess.run(["pacman", "-Qe"], capture_output=True, text=True, timeout=30, check=False)
        return {"ok": proc.returncode == 0, "output": proc.stdout[:4000].strip(), "code": proc.returncode}

    else:
        return {"ok": False, "output": f"Unknown package action: {action}", "code": 1}


def execute_manage_system_service(
    unit: str,
    action: str,
    scope: str = "system",
    reason: str = ""
) -> dict[str, Any]:
    """Execute systemd unit management."""
    if not all(isinstance(value, str) for value in (unit, action, scope)):
        return {"ok": False, "output": "Service unit, action and scope must be strings", "code": 1}
    unit = unit.strip()
    action = action.strip().lower()
    scope = scope.strip().lower()
    if scope not in ("system", "user"):
        return {"ok": False, "output": "Service scope must be system or user", "code": 1}
    if action not in ("start", "stop", "restart", "reload", "enable", "disable",
                      "mask", "unmask", "status", "logs", "is-active", "is-enabled"):
        return {"ok": False, "output": "Unsupported service action", "code": 1}
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,254}", unit):
        return {"ok": False, "output": "Invalid exact service unit name", "code": 1}

    if not unit.endswith(('.service', '.socket', '.timer', '.target')):
        unit = f"{unit}.service"
    if action in ("stop", "disable", "mask") and unit in CRITICAL_SYSTEM_SERVICES:
        return {
            "ok": False,
            "output": f"Refusing to {action} protected core system service: {unit}. This service is critical to system operation.",
            "code": 1,
        }

    if scope == "user":
        if action == "logs":
            cmd = ["journalctl", "--user", "-u", unit, "-n", "50", "--no-pager"]
        elif action == "status":
            cmd = ["systemctl", "--user", "status", unit]
        else:
            cmd = ["systemctl", "--user", action, unit]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        return {"ok": proc.returncode == 0, "output": (proc.stdout + proc.stderr).strip(), "code": proc.returncode}

    # System scope
    if action in ("status", "is-active", "is-enabled"):
        proc = subprocess.run(["systemctl", action, unit], capture_output=True, text=True, timeout=30, check=False)
        return {"ok": proc.returncode == 0, "output": (proc.stdout + proc.stderr).strip(), "code": proc.returncode}
    elif action == "logs":
        proc = subprocess.run(["journalctl", "-u", unit, "-n", "50", "--no-pager"], capture_output=True, text=True, timeout=30, check=False)
        return {"ok": proc.returncode == 0, "output": (proc.stdout + proc.stderr).strip(), "code": proc.returncode}
    else:
        # State-modifying actions require sudo
        spk_reason = reason or f"I need administrator access to {action} {unit}."
        destructive = (action in ("stop", "disable", "mask"))
        return run_privileged_action(["systemctl", action, unit], reason=spk_reason, destructive=destructive)


# Run the same file transaction on either side of sudo. Keep content out of argv,
# and stage both files next to the target so each rename stays on one filesystem.
_CONFIG_UPDATE = r'''
set -eu
trap 'echo "Configuration update failed" >&2' ERR
cd -P -- "$1"
test "$PWD" = "$1"
target=./$2
backup=$target.jarvis.bak
test ! -L "$target"
test ! -L "$backup"
if test -e "$backup"; then test -f "$backup"; fi
stage=$(mktemp -d ./.jarvis-update.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
if test -e "$target"; then
    test -f "$target"
    test -w "$target"
    cp -PT --preserve=mode,ownership,timestamps -- "$target" "$stage/backup"
    test ! -L "$stage/backup"
    test -f "$stage/backup"
    if test "$3" = append; then cat "$stage/backup" > "$stage/content"; fi
fi
cat >> "$stage/content"
if test -f "$stage/backup"; then
    cp --attributes-only --preserve=mode,ownership -- "$stage/backup" "$stage/content"
    mv -fT -- "$stage/backup" "$backup"
else
    chmod 600 "$stage/content"
fi
mv -fT -- "$stage/content" "$target"
'''


def execute_modify_system_config(
    path: str,
    patch_or_content: str,
    reason: str = "",
    append: bool = False
) -> dict[str, Any]:
    """Safely back up and modify user or system configurations."""
    try:
        raw_path = str(path).strip()
        if not raw_path or not isinstance(patch_or_content, str):
            raise ValueError("Expected a configuration file path and text content")
        target_path = Path(raw_path).expanduser().absolute()
        if not target_path.name or ".." in target_path.parts:
            raise ValueError("Expected a configuration file path")
        backup_path = target_path.with_name(f"{target_path.name}.jarvis.bak")
        if target_path.resolve() != target_path or backup_path.is_symlink():
            raise ValueError("Configuration and backup paths must not contain symlinks")

        parent = target_path.parent
        is_system = target_path == Path('/etc') or Path('/etc') in target_path.parents or not os.access(parent, os.W_OK)
        command = ["bash", "-c", _CONFIG_UPDATE, "jarvis-config", str(parent), target_path.name,
                   "append" if append else "replace", "system" if is_system else "user"]
        if is_system:
            spk_reason = reason or f"I need administrator access to modify system configuration {target_path}."
            res = run_privileged_action(command, reason=spk_reason, destructive=True, input_text=patch_or_content)
        else:
            proc = subprocess.run(command, input=patch_or_content, capture_output=True,
                                  encoding="utf-8", env={"PATH": os.defpath}, check=False)
            res = {"ok": proc.returncode == 0, "output": proc.stderr.strip(), "code": proc.returncode}
        if res["ok"]:
            res["output"] = f"Successfully updated {target_path}"
        return res
    except (OSError, RuntimeError, ValueError) as exc:
        return {"ok": False, "output": f"Failed writing configuration: {exc}", "code": 1}


def execute_general_command(
    command: str,
    requires_sudo: bool = False,
    reason: str = ""
) -> dict[str, Any]:
    """Execute nonprivileged shell commands; root actions require typed tools."""
    if not isinstance(command, str) or type(requires_sudo) is not bool:
        return {"ok": False, "output": "Command must be a string and requires_sudo a boolean", "code": 1}
    cmd_str = command.strip()
    if not cmd_str:
        return {"ok": False, "output": "Empty command string", "code": 1}

    if requires_sudo:
        return {
            "ok": False,
            "output": "Arbitrary privileged shell commands are disabled; use typed package, service or configuration tools.",
            "code": 1,
        }
    proc = subprocess.run(["/usr/bin/setpriv", "--no-new-privs", "--", "bash", "-c", cmd_str],
                          env=child_env(), capture_output=True, text=True, timeout=120, check=False)
    return {
        "ok": proc.returncode == 0,
        "output": redact_text((proc.stdout + proc.stderr).strip()),
        "code": proc.returncode
    }
