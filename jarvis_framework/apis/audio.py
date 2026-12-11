"""
Audio API bindings - PipeWire/WirePlumber via wpctl and pw-cli.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any


@dataclass
class AudioDevice:
    id: int
    name: str
    description: str
    type: str  # "sink" | "source"
    volume: float  # 0.0-1.0+
    mute: bool
    default: bool
    ports: list[dict[str, Any]] | None = None


@dataclass
class AudioStream:
    id: int
    name: str
    device_id: int
    volume: float
    mute: bool


class AudioController:
    """Control PipeWire audio via wpctl (WirePlumber CLI)."""

    def __init__(self):
        self._cache: dict[str, Any] = {}

    async def _run(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "wpctl", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"wpctl {' '.join(args)} failed: {stderr.decode().strip()}")
        return stdout.decode().strip()

    async def _run_json(self, *args: str) -> Any:
        # wpctl doesn't have JSON output, parse text
        return await self._run(*args)

    # --- Device enumeration ---
    async def get_sinks(self) -> list[AudioDevice]:
        output = await self._run("status", "-n")
        return self._parse_status(output, "sink")

    async def get_sources(self) -> list[AudioDevice]:
        output = await self._run("status", "-n")
        return self._parse_status(output, "source")

    def _parse_status(self, output: str, filter_type: str) -> list[AudioDevice]:
        devices = []
        current_type = None

        for line in output.splitlines():
            line = line.strip()
            if line.startswith("Audio"):
                current_type = "sink" if "Sink" in line else "source"
                continue

            match = re.match(r"(\d+)\.\s+(.+?)\s+\[vol:\s+([\d.]+)\]", line)
            if match and current_type == filter_type:
                dev_id = int(match.group(1))
                name = match.group(2).strip()
                volume = float(match.group(3))
                mute = "[MUTED]" in line
                default = "*" in line

                devices.append(
                    AudioDevice(
                        id=dev_id,
                        name=name,
                        description=name,
                        type=filter_type,
                        volume=volume,
                        mute=mute,
                        default=default,
                    )
                )
        return devices

    async def get_default_sink(self) -> AudioDevice | None:
        sinks = await self.get_sinks()
        return next((s for s in sinks if s.default), None)

    async def get_default_source(self) -> AudioDevice | None:
        sources = await self.get_sources()
        return next((s for s in sources if s.default), None)

    # --- Volume control ---
    async def set_volume(self, device_id: int, volume: float) -> str:
        """Volume 0.0-1.0 (can exceed 1.0 for overamplification)."""
        return await self._run("set-volume", str(device_id), f"{volume:.2f}")

    async def set_volume_percent(self, device_id: int, percent: int) -> str:
        return await self._run("set-volume", str(device_id), f"{percent}%")

    async def volume_up(self, device_id: int, step: float = 0.05) -> str:
        return await self._run("set-volume", str(device_id), f"{step:+}")

    async def volume_down(self, device_id: int, step: float = 0.05) -> str:
        return await self._run("set-volume", str(device_id), f"{-step:+}")

    async def toggle_mute(self, device_id: int) -> str:
        return await self._run("set-mute", str(device_id), "toggle")

    async def set_mute(self, device_id: int, mute: bool) -> str:
        return await self._run("set-mute", str(device_id), "1" if mute else "0")

    # --- Default device ---
    async def set_default_sink(self, device_id: int) -> str:
        return await self._run("set-default", str(device_id))

    async def set_default_source(self, device_id: int) -> str:
        return await self._run("set-default", str(device_id))

    # --- Per-stream control (requires pw-cli) ---
    async def list_streams(self) -> list[AudioStream]:
        proc = await asyncio.create_subprocess_exec(
            "pw-cli", "ls", "Node",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        return self._parse_streams(stdout.decode())

    def _parse_streams(self, output: str) -> list[AudioStream]:
        streams: list[AudioStream] = []
        current: dict[str, int | str] = {}
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("id "):
                if current:
                    stream = self._make_stream(current)
                    if stream is not None:
                        streams.append(stream)
                current = {"id": int(line.split()[1])}
            elif "=" in line and current:
                key, val = line.split("=", 1)
                current[key.strip()] = val.strip().strip('"')
        if current:
            stream = self._make_stream(current)
            if stream is not None:
                streams.append(stream)
        return streams

    def _make_stream(self, data: dict[str, int | str]) -> AudioStream | None:
        try:
            return AudioStream(
                id=int(data.get("id", 0)),
                name=str(data.get("node.name", "")),
                device_id=int(data.get("node.target", 0)),
                volume=float(data.get("node.volume", "1.0")),
                mute=data.get("node.mute", "false") == "true",
            )
        except (ValueError, KeyError):
            return None

    async def set_stream_volume(self, stream_id: int, volume: float) -> str:
        proc = await asyncio.create_subprocess_exec(
            "pw-cli", "s", "Node", str(stream_id), "Props", f'{{"volume": {volume}}}',
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        return "ok"

    # --- Bluetooth profiles (via bluez) ---
    async def set_bluetooth_profile(self, mac: str, profile: str) -> str:
        """profile: a2dp-sink, hsp-hs, off"""
        proc = await asyncio.create_subprocess_exec(
            "bluetoothctl", "select", mac, ";", "profile", profile,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(stderr.decode().strip())
        return stdout.decode().strip()


audio_controller = AudioController()