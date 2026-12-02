"""
Bluetooth API bindings - BlueZ via bluetoothctl and DBus.
"""

from __future__ import annotations
import asyncio
import re
from dataclasses import dataclass
from typing import Any


@dataclass
class BluetoothDevice:
    mac: str
    name: str
    paired: bool
    trusted: bool
    connected: bool
    uuids: list[str]
    battery: int | None = None
    rssi: int | None = None


@dataclass
class BluetoothAdapter:
    mac: str
    name: str
    powered: bool
    discoverable: bool
    pairable: bool
    discovering: bool


class BluetoothController:
    """Control Bluetooth via bluetoothctl."""

    def __init__(self):
        self._proc: asyncio.Process | None = None

    async def _run(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "bluetoothctl", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"bluetoothctl {' '.join(args)} failed: {stderr.decode().strip()}")
        return stdout.decode().strip()

    async def _run_interactive(self, commands: list[str]) -> str:
        """Run multiple commands in one bluetoothctl session."""
        proc = await asyncio.create_subprocess_exec(
            "bluetoothctl",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        input_data = "\n".join(commands) + "\n"
        stdout, stderr = await proc.communicate(input_data.encode())
        if proc.returncode != 0:
            raise RuntimeError(f"bluetoothctl failed: {stderr.decode().strip()}")
        return stdout.decode().strip()

    # --- Adapter ---
    async def get_adapters(self) -> list[BluetoothAdapter]:
        output = await self._run("list")
        adapters = []
        for line in output.splitlines():
            match = re.match(r"Controller\s+(\S+)\s+(.+)", line)
            if match:
                mac, name = match.groups()
                info = await self._get_adapter_info(mac)
                if info:
                    adapters.append(info)
        return adapters

    async def _get_adapter_info(self, mac: str) -> BluetoothAdapter | None:
        output = await self._run("show", mac)
        data = {}
        for line in output.splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                data[key.strip().lower()] = val.strip()

        return BluetoothAdapter(
            mac=mac,
            name=data.get("name", ""),
            powered=data.get("powered", "no") == "yes",
            discoverable=data.get("discoverable", "no") == "yes",
            pairable=data.get("pairable", "no") == "yes",
            discovering=data.get("discovering", "no") == "yes",
        )

    async def set_powered(self, powered: bool, adapter: str | None = None) -> str:
        args = ["power", "on" if powered else "off"]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def set_discoverable(self, discoverable: bool, adapter: str | None = None) -> str:
        args = ["discoverable", "on" if discoverable else "off"]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def set_pairable(self, pairable: bool, adapter: str | None = None) -> str:
        args = ["pairable", "on" if pairable else "off"]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    # --- Device discovery ---
    async def start_scan(self, adapter: str | None = None) -> str:
        args = ["scan", "on"]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def stop_scan(self, adapter: str | None = None) -> str:
        args = ["scan", "off"]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def get_devices(self) -> list[BluetoothDevice]:
        output = await self._run("devices")
        devices = []
        for line in output.splitlines():
            match = re.match(r"Device\s+(\S+)\s+(.+)", line)
            if match:
                mac, name = match.groups()
                info = await self._get_device_info(mac)
                if info:
                    devices.append(info)
        return devices

    async def _get_device_info(self, mac: str) -> BluetoothDevice | None:
        output = await self._run("info", mac)
        data = {}
        uuids = []
        for line in output.splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                key = key.strip().lower()
                val = val.strip()
                if key == "uuids":
                    uuids.append(val)
                else:
                    data[key] = val

        return BluetoothDevice(
            mac=mac,
            name=data.get("name", ""),
            paired=data.get("paired", "no") == "yes",
            trusted=data.get("trusted", "no") == "yes",
            connected=data.get("connected", "no") == "yes",
            uuids=uuids,
            battery=self._parse_battery(data.get("battery.percentage", "")),
            rssi=self._parse_rssi(data.get("rssi", "")),
        )

    def _parse_battery(self, val: str) -> int | None:
        match = re.search(r"\((\d+)%\)", val)
        return int(match.group(1)) if match else None

    def _parse_rssi(self, val: str) -> int | None:
        try:
            return int(val)
        except ValueError:
            return None

    # --- Pairing/connection ---
    async def pair(self, mac: str, adapter: str | None = None) -> str:
        args = ["pair", mac]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def unpair(self, mac: str, adapter: str | None = None) -> str:
        args = ["remove", mac]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def trust(self, mac: str, adapter: str | None = None) -> str:
        args = ["trust", mac]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def untrust(self, mac: str, adapter: str | None = None) -> str:
        args = ["untrust", mac]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def connect(self, mac: str, adapter: str | None = None) -> str:
        args = ["connect", mac]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    async def disconnect(self, mac: str, adapter: str | None = None) -> str:
        args = ["disconnect", mac]
        if adapter:
            args = [adapter] + args
        return await self._run(*args)

    # --- Profiles ---
    async def set_profile(self, mac: str, profile: str) -> str:
        """Set audio profile: a2dp-sink, hsp-hs, off"""
        return await self._run("select", mac, ";", "profile", profile)

    async def get_battery(self, mac: str) -> int | None:
        info = await self._get_device_info(mac)
        return info.battery if info else None


bluetooth_controller = BluetoothController()