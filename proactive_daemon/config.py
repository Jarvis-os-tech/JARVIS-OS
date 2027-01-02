"""Proactive Daemon Configuration."""
import math
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def _default_socket_path() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime_dir) / "jarvis-proactive" / "control.sock"


def default_state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return base / "jarvis" / "proactive"


@dataclass
class ProactiveConfig:
    """Configuration for the proactive daemon."""

    tick_interval_seconds: float = 30.0
    system_watch_interval_seconds: float = 10.0
    battery_low_threshold: int = 20
    battery_critical_threshold: int = 10
    battery_recover_threshold: int = 25
    disk_low_threshold: int = 5
    disk_recover_threshold: int = 8
    memory_low_threshold: int = 10
    memory_recover_threshold: int = 15
    socket_path: Path = field(default_factory=_default_socket_path)

    def __post_init__(self):
        for interval in (self.tick_interval_seconds, self.system_watch_interval_seconds):
            if type(interval) not in (float, int) or not 1 <= interval <= 86400 or not math.isfinite(interval):
                raise ValueError("Proactive intervals must be between 1 and 86400 seconds")
        for resource in ("battery", "disk", "memory"):
            low = getattr(self, f"{resource}_low_threshold")
            recover = getattr(self, f"{resource}_recover_threshold")
            if type(low) is not int or type(recover) is not int or not 0 <= low < recover <= 100:
                raise ValueError(f"{resource} thresholds require 0 <= low < recovery <= 100")
        if type(self.battery_critical_threshold) is not int or not 0 <= self.battery_critical_threshold < self.battery_low_threshold:
            raise ValueError("Battery critical threshold must be nonnegative and below low")

    def system_watch(self):
        from kernel.proactive.system_watch import SystemWatch
        return SystemWatch(
            battery_low=self.battery_low_threshold, battery_recover=self.battery_recover_threshold,
            battery_critical=self.battery_critical_threshold,
            disk_low=self.disk_low_threshold, disk_recover=self.disk_recover_threshold,
            memory_low=self.memory_low_threshold, memory_recover=self.memory_recover_threshold,
        )


def preferences_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "jarvis/proactive.toml"


def load_config() -> ProactiveConfig:
    """Read user preferences; the private IPC path is never a TOML override."""
    try:
        with preferences_path().open("rb") as stream:
            values = tomllib.load(stream)
    except FileNotFoundError:
        return ProactiveConfig()
    unknown = values.keys() - (ProactiveConfig.__dataclass_fields__.keys() - {"socket_path"})
    if unknown:
        raise ValueError("Unknown proactive setting: " + ", ".join(sorted(unknown)))
    return ProactiveConfig(**values)
