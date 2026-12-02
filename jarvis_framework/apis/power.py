"""
Power and session management API bindings - systemd, loginctl, UPower.
"""

from __future__ import annotations
import asyncio
from dataclasses import dataclass
from typing import Any


@dataclass
class BatteryInfo:
    device: str
    percentage: float
    state: str  # charging, discharging, full, empty
    time_to_empty: str | None
    time_to_full: str | None
    capacity: float
    technology: str
    vendor: str
    model: str


@dataclass
class SessionInfo:
    id: str
    user: str
    seat: str
    type: str  # wayland, x11, tty
    class_: str  # user, greeter, lock-screen
    active: bool
    state: str  # active, online, closing, etc.
    idle_hint: bool
    idle_since_hint: int


class PowerManager:
    """System power and session control via systemd/loginctl/UPower."""

    async def _run(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"{' '.join(args)} failed: {stderr.decode().strip()}")
        return stdout.decode().strip()

    # --- System power ---
    async def suspend(self) -> str:
        return await self._run("systemctl", "suspend")

    async def hibernate(self) -> str:
        return await self._run("systemctl", "hibernate")

    async def hybrid_sleep(self) -> str:
        return await self._run("systemctl", "hybrid-sleep")

    async def reboot(self) -> str:
        return await self._run("systemctl", "reboot")

    async def poweroff(self) -> str:
        return await self._run("systemctl", "poweroff")

    async def lock(self) -> str:
        return await self._run("loginctl", "lock-session")

    async def unlock(self) -> str:
        return await self._run("loginctl", "unlock-session")

    # --- Session management ---
    async def list_sessions(self) -> list[SessionInfo]:
        output = await self._run("loginctl", "list-sessions", "--no-legend")
        sessions = []
        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 7:
                sessions.append(
                    SessionInfo(
                        id=parts[0],
                        user=parts[1],
                        seat=parts[2],
                        type=parts[3],
                        class_=parts[4],
                        active=parts[5] == "yes",
                        state=parts[6],
                        idle_hint=False,
                        idle_since_hint=0,
                    )
                )
        return sessions

    async def get_session(self, session_id: str | None = None) -> SessionInfo:
        if session_id is None:
            # Get current session
            output = await self._run("loginctl", "session-status", "--no-legend")
            # Parse current session from output
            pass
        output = await self._run("loginctl", "show-session", session_id or "", "-p", "Id,User,Seat,Type,Class,Active,State,IdleHint,IdleSinceHint")
        # Parse key=value output
        data = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        return SessionInfo(
            id=data.get("Id", ""),
            user=data.get("User", ""),
            seat=data.get("Seat", ""),
            type=data.get("Type", ""),
            class_=data.get("Class", ""),
            active=data.get("Active", "no") == "yes",
            state=data.get("State", ""),
            idle_hint=data.get("IdleHint", "no") == "yes",
            idle_since_hint=int(data.get("IdleSinceHint", "0")),
        )

    async def terminate_session(self, session_id: str) -> str:
        return await self._run("loginctl", "terminate-session", session_id)

    async def kill_session(self, session_id: str) -> str:
        return await self._run("loginctl", "kill-session", session_id)

    # --- Battery (UPower) ---
    async def get_batteries(self) -> list[BatteryInfo]:
        output = await self._run("upower", "-e")
        batteries = []
        for line in output.splitlines():
            line = line.strip()
            if "battery" in line or "BAT" in line:
                info = await self._get_battery_detail(line)
                if info:
                    batteries.append(info)
        return batteries

    async def _get_battery_detail(self, device_path: str) -> BatteryInfo | None:
        output = await self._run("upower", "-i", device_path)
        data = {}
        for line in output.splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                data[key.strip()] = val.strip()

        try:
            return BatteryInfo(
                device=device_path,
                percentage=float(data.get("percentage", "0%").replace("%", "")),
                state=data.get("state", "unknown"),
                time_to_empty=data.get("time to empty") or None,
                time_to_full=data.get("time to full") or None,
                capacity=float(data.get("capacity", "0%").replace("%", "")),
                technology=data.get("technology", ""),
                vendor=data.get("vendor", ""),
                model=data.get("model", ""),
            )
        except ValueError:
            return None

    async def get_primary_battery(self) -> BatteryInfo | None:
        batteries = await self.get_batteries()
        return batteries[0] if batteries else None

    # --- Brightness ---
    async def get_brightness(self) -> dict[str, Any]:
        """Get brightness for all backlights."""
        import glob
        result = {}
        for path in glob.glob("/sys/class/backlight/*"):
            name = path.split("/")[-1]
            try:
                with open(f"{path}/brightness") as f:
                    current = int(f.read().strip())
                with open(f"{path}/max_brightness") as f:
                    max_b = int(f.read().strip())
                result[name] = {"current": current, "max": max_b, "percent": round(current / max_b * 100)}
            except Exception:
                pass
        return result

    async def set_brightness(self, device: str, percent: int) -> str:
        """Set brightness percentage (0-100)."""
        import glob
        for path in glob.glob("/sys/class/backlight/*"):
            if path.split("/")[-1] == device:
                with open(f"{path}/max_brightness") as f:
                    max_b = int(f.read().strip())
                value = int(max_b * percent / 100)
                proc = await asyncio.create_subprocess_exec(
                    "brightnessctl", "--device", device, "set", f"{percent}%",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await proc.communicate()
                return f"Set {device} to {percent}%"
        raise ValueError(f"Backlight device {device} not found")

    # --- CPU/thermal ---
    async def get_cpu_freq(self) -> dict[str, Any]:
        output = await self._run("cpupower", "frequency-info", "-f")
        return {"current_mhz": int(output.strip())} if output.strip().isdigit() else {}

    async def get_thermal(self) -> dict[str, Any]:
        """Get thermal zones."""
        import glob
        result = {}
        for path in glob.glob("/sys/class/thermal/thermal_zone*"):
            name = path.split("/")[-1]
            try:
                with open(f"{path}/type") as f:
                    t = f.read().strip()
                with open(f"{path}/temp") as f:
                    temp = int(f.read().strip()) / 1000
                result[name] = {"type": t, "temp_c": temp}
            except Exception:
                pass
        return result


power_manager = PowerManager()