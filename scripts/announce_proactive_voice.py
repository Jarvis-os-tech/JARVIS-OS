#!/usr/bin/env python3
"""Voice announcer for JARVIS proactive system.

Sends spoken announcements for critical alerts and proactive notifications
via the JARVIS voice socket.
"""
import logging
import os
import socket
import struct
import time
from pathlib import Path

# Ensure project root in path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
import sys

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from memory.proactive.attention import QuietHours
from memory.proactive.runtime import ProactiveRuntime, default_root

log = logging.getLogger(__name__)


# Copied from kernel/ipc.py - SO_PEERCRED authentication
_UCRED = struct.Struct("iII")  # Linux struct ucred: pid, uid, gid


def same_user_socket(peer: socket.socket) -> bool:
    """Authenticate the connected peer, not the socket pathname."""
    try:
        credentials = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _UCRED.size)
        _, uid, _ = _UCRED.unpack(credentials)
    except (AttributeError, OSError, TypeError, struct.error):
        return False
    return uid == os.getuid()


def find_voice_socket() -> Path | None:
    """Find the JARVIS voice control socket."""
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    candidates = [
        runtime_dir / "jarvis" / "control.sock",
        runtime_dir / "jarvis.sock",
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "jarvis/control.sock",
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def send_voice_announcement(text: str, timeout: float = 2.0) -> bool:
    """Send a voice announcement to JARVIS voice daemon.

    Args:
        text: The text to speak
        timeout: Socket timeout in seconds

    Returns:
        True if announcement was sent successfully
    """
    socket_path = find_voice_socket()
    if not socket_path:
        return False

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(timeout)
        try:
            peer.connect(str(socket_path))
        except (ConnectionRefusedError, FileNotFoundError, OSError):
            return False

        if not same_user_socket(peer):
            return False

        prompt = f"tell Announcement for user: {text.strip()} Please state this concisely.\n"
        try:
            peer.sendall(prompt.encode("utf-8"))
            resp = peer.recv(512)
            return bool(resp)
        except (TimeoutError, OSError):
            return False


class ProactiveVoiceAnnouncer:
    """Announces proactive alerts and notifications via voice."""

    def __init__(
        self,
        quiet_hours: QuietHours | None = None,
        cooldown_seconds: int = 300,  # 5 min cooldown between announcements
        critical_only: bool = False,
    ):
        self.quiet_hours = quiet_hours
        self.cooldown_seconds = cooldown_seconds
        self.critical_only = critical_only
        self._last_announcement: dict[str, float] = {}  # key -> timestamp

    def _can_announce(self, now: float, key: str) -> bool:
        """Check if we can announce (respects cooldown)."""
        last = self._last_announcement.get(key, 0)
        return now - last >= self.cooldown_seconds

    def _mark_announced(self, now: float, key: str) -> None:
        """Mark that we announced this key."""
        self._last_announcement[key] = now

    def _is_quiet(self, now: float) -> bool:
        """Check if we're in quiet hours."""
        if self.quiet_hours is None:
            return False
        from datetime import UTC, datetime
        return self.quiet_hours.contains(datetime.fromtimestamp(now, UTC))

    def announce(self, text: str, key: str, is_critical: bool = False) -> bool:
        """Announce text if allowed.

        Args:
            text: Text to announce
            key: Unique key for deduplication/cooldown
            is_critical: Whether this is a critical alert

        Returns:
            True if announcement was sent
        """
        now = time.time()

        # Skip if quiet hours (unless critical)
        if self._is_quiet(now) and not is_critical:
            return False

        # Skip if critical_only mode and not critical
        if self.critical_only and not is_critical:
            return False

        # Skip if cooldown not elapsed
        if not self._can_announce(now, key):
            return False

        # Send announcement
        if send_voice_announcement(text):
            self._mark_announced(now, key)
            return True
        return False


def format_battery_alert(card: dict) -> tuple[str, bool]:
    """Format battery card for voice announcement."""
    percent = 0
    for cite in card.get("citations", []):
        if isinstance(cite, dict) and "percent" in cite:
            percent = cite["percent"]
            break
    if not percent and "entity_id" in card:
        try:
            percent = int(card["entity_id"].split("-")[1])
        except (ValueError, IndexError):
            pass

    kind = card.get("kind", "")
    if kind == "battery_critical":
        return f"Critical battery alert: {percent} percent remaining. Please connect your charger immediately.", True
    elif kind == "battery_low":
        return f"Battery low: {percent} percent. Consider connecting your charger.", False
    elif kind == "battery_full":
        return "Battery fully charged. You may unplug the charger.", False
    return f"Battery at {percent} percent.", False


def format_reminder_alert(card: dict) -> tuple[str, bool]:
    """Format reminder card for voice announcement."""
    what = card.get("what_changed", "")
    return f"Reminder: {what}", False


def format_schedule_alert(card: dict) -> tuple[str, bool]:
    """Format schedule card for voice announcement."""
    what = card.get("what_changed", "")
    return f"Schedule: {what}", False


def format_study_alert(card: dict) -> tuple[str, bool]:
    """Format study progress card for voice announcement."""
    what = card.get("what_changed", "")
    return f"Study update: {what}", False


def format_generic_alert(card: dict) -> tuple[str, bool]:
    """Format generic card for voice announcement."""
    what = card.get("what_changed", "")
    return what, False


FORMATTERS = {
    "battery_critical": format_battery_alert,
    "battery_low": format_battery_alert,
    "battery_full": format_battery_alert,
    "reminder": format_reminder_alert,
    "schedule": format_schedule_alert,
    "study_progress": format_study_alert,
}


def announce_proactive_cards(
    quiet_hours: QuietHours | None = None,
    cooldown_seconds: int = 300,
    critical_only: bool = False,
) -> int:
    """Read proactive inbox and announce critical/important cards via voice.

    Args:
        quiet_hours: Quiet hours configuration
        cooldown_seconds: Minimum seconds between same-type announcements
        critical_only: Only announce critical alerts

    Returns:
        Number of announcements made
    """
    runtime = ProactiveRuntime(default_root())
    announcer = ProactiveVoiceAnnouncer(
        quiet_hours=quiet_hours,
        cooldown_seconds=cooldown_seconds,
        critical_only=critical_only,
    )

    inbox = runtime.inbox()
    announced = 0

    for card in inbox:
        if card["status"] != "ready":
            continue

        kind = card.get("kind", "")
        formatter = FORMATTERS.get(kind, format_generic_alert)

        try:
            text, is_critical = formatter(card)
        except Exception as error:  # noqa: BLE001  # Isolate per-card formatter failures.
            log.warning("Skipping card %s: formatter failed: %s", card.get("id"), error)
            continue

        if not text:
            continue

        # Use card ID prefix as announcement key for deduplication
        key = f"{kind}:{card['id'][:8]}"

        if announcer.announce(text, key, is_critical=is_critical):
            announced += 1

    return announced


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Announce proactive cards via voice")
    parser.add_argument("--quiet-hours", default="", help="Quiet hours HH:MM-HH:MM")
    parser.add_argument("--timezone", default="UTC", help="Timezone for quiet hours")
    parser.add_argument("--cooldown", type=int, default=300, help="Cooldown seconds")
    parser.add_argument("--critical-only", action="store_true", help="Only critical alerts")
    args = parser.parse_args()

    quiet = None
    if args.quiet_hours:
        try:
            quiet = QuietHours.parse(args.quiet_hours, args.timezone)
        except ValueError as e:
            print(f"Invalid quiet hours: {e}", file=sys.stderr)
            sys.exit(1)

    count = announce_proactive_cards(
        quiet_hours=quiet,
        cooldown_seconds=args.cooldown,
        critical_only=args.critical_only,
    )
    print(f"Announced {count} proactive items")