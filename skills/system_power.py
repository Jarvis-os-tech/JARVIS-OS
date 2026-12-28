"""System Power & Session Lifecycle Management with Mandatory Confirmation.

Provides secure sequences for shutdown, restart, and screen locking with
spoken and programmatic confirmation gates to prevent accidental invocations.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

log = logging.getLogger("system_power")

# Expiration window for unconfirmed actions (seconds)
CONFIRMATION_TIMEOUT_SECONDS = 60.0



class SystemPowerManager:
    """Manages pending confirmation state and execution of power/session actions."""

    def __init__(self, run_cmd: Callable[..., Any] | None = None) -> None:
        self._pending: dict[str, Any] | None = None
        self._lock = threading.RLock()
        self._run_cmd = run_cmd or self._default_run_cmd

    @staticmethod
    def _default_run_cmd(cmd: list[str]) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, capture_output=True, text=True, check=False)

    def get_pending(self) -> dict[str, Any] | None:
        """Return the current active pending action, or None if empty or expired."""
        with self._lock:
            if self._pending is None:
                return None
            elapsed = time.monotonic() - self._pending["created_at"]
            if elapsed > CONFIRMATION_TIMEOUT_SECONDS:
                log.info("Pending power action '%s' expired after %.1fs", self._pending["action"], elapsed)
                self._pending = None
                return None
            return deepcopy(self._pending)

    def clear_pending(self) -> dict[str, Any] | None:
        """Clear and return any pending action."""
        with self._lock:
            prev = self.get_pending()
            self._pending = None
        self._dismiss_confirmation_widget()
        return prev

    def _show_confirmation_widget(self, action: str, friendly: str) -> None:
        """Mandatory visual confirmation overlay on screen."""
        try:
            from widgets import backend
            widget = backend.make_widget(
                "text",
                "⚠️ Confirmation Required",
                {
                    "text": f"Action: **{friendly.capitalize()}**\nSay 'confirm' or 'yes' to proceed, or 'cancel' to abort.",
                    "actions": [
                        {"label": "Confirm", "action": "confirm", "prompt": "confirm", "primary": True},
                        {"label": "Cancel", "action": "cancel", "prompt": "cancel", "primary": False}
                    ]
                },
                widget_id="jarvis-power-confirm",
                presentation="floating",
                expires_seconds=int(CONFIRMATION_TIMEOUT_SECONDS),
            )
            backend.shell_call("present", widget)
        except Exception as exc:  # noqa: BLE001 -- voice confirmation remains authoritative
            log.debug("Power confirmation widget display suppressed: %s", exc)

    def _dismiss_confirmation_widget(self) -> None:
        """Dismiss the visual confirmation overlay."""
        try:
            from widgets import backend
            backend.shell_call("manage", {"id": "jarvis-power-confirm", "action": "dismiss"})
        except Exception as exc:  # noqa: BLE001 -- dismissal is best-effort cleanup
            log.debug("Confirmation widget dismissal failed: %s", type(exc).__name__)

    def _get_action_command(self, action: str) -> list[str]:
        norm = action.lower().strip().replace("-", "_")
        if norm in ("shutdown", "poweroff", "power_off"):
            omarchy_sys = shutil.which("omarchy-system") or "/usr/share/omarchy/bin/omarchy-system"
            if os.path.exists(omarchy_sys) and os.access(omarchy_sys, os.X_OK):
                return [omarchy_sys, "shutdown"]
            systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
            return [systemctl, "poweroff"]
        if norm in ("restart", "reboot"):
            omarchy_sys = shutil.which("omarchy-system") or "/usr/share/omarchy/bin/omarchy-system"
            if os.path.exists(omarchy_sys) and os.access(omarchy_sys, os.X_OK):
                return [omarchy_sys, "reboot"]
            systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
            return [systemctl, "reboot"]
        if norm in ("lock", "lock_screen", "screen_lock"):
            jarvis_lock = shutil.which("jarvis-lock")
            if not jarvis_lock:
                candidate = str(Path(__file__).resolve().parents[1] / "bin" / "jarvis-lock")
                if os.path.exists(candidate) and os.access(candidate, os.X_OK):
                    jarvis_lock = candidate
            if jarvis_lock and os.path.exists(jarvis_lock) and os.access(jarvis_lock, os.X_OK):
                return [jarvis_lock]
            omarchy_lock = shutil.which("omarchy-system-lock") or "/usr/share/omarchy/bin/omarchy-system-lock"
            if os.path.exists(omarchy_lock) and os.access(omarchy_lock, os.X_OK):
                return [omarchy_lock]
            for locker in ("hyprlock", "swaylock", "waylock"):
                path = shutil.which(locker)
                if path:
                    return [path]
            loginctl = shutil.which("loginctl") or "/usr/bin/loginctl"
            return [loginctl, "lock-session"]
        raise ValueError(f"Unsupported system power action: {action}")

    def _get_friendly_name(self, action: str) -> str:
        norm = action.lower().strip().replace("-", "_")
        if norm in ("shutdown", "poweroff", "power_off"):
            return "shut down the computer"
        if norm in ("restart", "reboot"):
            return "restart the computer"
        if norm in ("lock", "lock_screen", "screen_lock"):
            return "lock the screen"
        return action

    def request_action(
        self,
        action: str,
        confirm: bool = False,
        delay: float = 2.0,
    ) -> dict[str, Any]:
        """Preview a power action; a boolean is never an approval receipt."""
        norm = action.lower().strip().replace("-", "_")
        if norm in ("cancel", "abort"):
            return self.cancel_action()
        if confirm or norm in ("confirm", "proceed"):
            return {"status": "error", "message": "Confirmation requires the original approval receipt."}

        from control.guardian import check_action
        try:
            generation = check_action('system_power', {'action': norm})
        except PermissionError as exc:
            return {'status': 'error', 'message': str(exc)}
        friendly = self._get_friendly_name(norm)
        cmd = self._get_action_command(norm)
        with self._lock:
            if self.get_pending():
                return {"status": "error", "message": "Another power action is waiting; confirm or cancel it first."}
            approval_id = f"power:{uuid.uuid4().hex}"
            self._pending = {
                "approval_id": approval_id,
                "guardian_epoch": generation,
                "action": norm,
                "command": cmd,
                "friendly": friendly,
                "created_at": time.monotonic(),
            }
        self._show_confirmation_widget(norm, friendly)
        return {
            "status": "needs_confirmation",
            "approval_id": approval_id,
            "action": norm,
            "confirmed": False,
            "prompt": f"Are you sure you want to {friendly}? Please confirm out loud to proceed, or say cancel.",
            "message": f"Confirmation required to {friendly}.",
        }

    def confirm_action(
        self, heard_phrase: str = "", delay: float = 2.0, *, approval_id: str | None = None,
    ) -> dict[str, Any]:
        """Consume exactly one unexpired receipt before dispatching its held command."""
        from control.nlu import ConfirmationDecision, NLUEngine

        with self._lock:
            pending = self.get_pending()
            if not pending or not approval_id or pending["approval_id"] != approval_id:
                return {"status": "error", "message": "The original approval receipt is unavailable or no longer pending."}
            decision = NLUEngine.evaluate_confirmation(heard_phrase, held_action=pending["friendly"])
            if decision == ConfirmationDecision.AMBIGUOUS:
                return {
                    "status": "error",
                    "message": f"'{heard_phrase}' did not clearly confirm or cancel the held action.",
                    "pending_action": pending["action"],
                }
            self._pending = None
        self._dismiss_confirmation_widget()
        if decision == ConfirmationDecision.DECLINED:
            return {"status": "cancelled", "action": pending["action"],
                    "message": f"Cancelled {pending['friendly']}."}
        from control.guardian import check_action
        try:
            check_action('system_power', {}, epoch=pending['guardian_epoch'])
        except PermissionError as exc:
            return {'status': 'error', 'message': str(exc)}
        return self._execute_action(pending["action"], pending["command"], pending['guardian_epoch'], delay=delay)

    def cancel_action(self) -> dict[str, Any]:
        """Cancel the currently pending power action."""
        pending = self.clear_pending()
        if not pending:
            return {
                "status": "ok",
                "message": "Nothing was waiting for confirmation.",
            }
        return {
            "status": "cancelled",
            "action": pending["action"],
            "message": f"Cancelled {pending['friendly']}.",
        }

    def _execute_action(self, action: str, cmd: list[str], generation: int, delay: float = 2.0) -> dict[str, Any]:
        """Execute or schedule execution of the power action command."""
        friendly = self._get_friendly_name(action)

        if action in ("shutdown", "poweroff", "restart", "reboot"):
            # Schedule execution with a brief delay so audio acknowledgements and IPC responses finish cleanly
            def _deferred_exec():
                if delay > 0:
                    time.sleep(delay)
                from control.guardian import check_action
                try:
                    check_action('system_power', {}, epoch=generation)
                except PermissionError:
                    return
                self._run_cmd(cmd)

            thread = threading.Thread(target=_deferred_exec, daemon=True)
            thread.start()

            return {
                "status": "executing",
                "action": action,
                "confirmed": True,
                "message": f"Confirmation received. {friendly.capitalize()} in {delay:.1f} seconds.",
            }

        # Lock screen executes immediately
        res = self._run_cmd(cmd)
        if isinstance(res, subprocess.CompletedProcess) and res.returncode != 0:
            return {
                "status": "error",
                "action": action,
                "message": f"Failed to {friendly}: {res.stderr or 'command exited with code ' + str(res.returncode)}",
            }
        return {
            "status": "locked",
            "action": action,
            "confirmed": True,
            "message": "Screen session locked.",
        }


# Global singleton instance
POWER_MANAGER = SystemPowerManager()
