"""
Network API bindings - NetworkManager via nmcli and DBus.
"""

from __future__ import annotations
import asyncio
import json
from dataclasses import dataclass
from typing import Any


@dataclass
class WifiNetwork:
    ssid: str
    bssid: str
    signal: int  # 0-100
    security: str
    frequency: int
    active: bool
    in_use: bool


@dataclass
class NetworkDevice:
    name: str
    type: str  # wifi, ethernet, loopback, etc.
    state: str  # connected, disconnected, connecting, etc.
    connection: str | None
    ip4_address: str | None
    ip6_address: str | None


@dataclass
class NetworkConnection:
    name: str
    uuid: str
    type: str
    device: str | None
    autoconnect: bool


class NetworkManager:
    """Control NetworkManager via nmcli."""

    async def _run(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "nmcli", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"nmcli {' '.join(args)} failed: {stderr.decode().strip()}")
        return stdout.decode().strip()

    async def _run_json(self, *args: str) -> Any:
        output = await self._run(*args, "--terse", "--mode", "tabular", "--fields", "all")
        return self._parse_tabular(output)

    def _parse_tabular(self, output: str) -> list[dict]:
        lines = output.strip().split("\n")
        if not lines:
            return []
        headers = lines[0].split(":")
        result = []
        for line in lines[1:]:
            values = line.split(":")
            if len(values) == len(headers):
                result.append(dict(zip(headers, values)))
        return result

    # --- Device management ---
    async def get_devices(self) -> list[NetworkDevice]:
        data = await self._run_json("device")
        return [
            NetworkDevice(
                name=d.get("DEVICE", ""),
                type=d.get("TYPE", ""),
                state=d.get("STATE", ""),
                connection=d.get("CONNECTION") or None,
                ip4_address=d.get("IP4.ADDRESS[1]") or None,
                ip6_address=d.get("IP6.ADDRESS[1]") or None,
            )
            for d in data
        ]

    async def get_device(self, name: str) -> NetworkDevice | None:
        devices = await self.get_devices()
        return next((d for d in devices if d.name == name), None)

    async def connect_device(self, device: str) -> str:
        return await self._run("device", "connect", device)

    async def disconnect_device(self, device: str) -> str:
        return await self._run("device", "disconnect", device)

    async def reapply_device(self, device: str) -> str:
        return await self._run("device", "reapply", device)

    # --- WiFi ---
    async def wifi_rescan(self, device: str | None = None) -> str:
        args = ["device", "wifi", "rescan"]
        if device:
            args.extend(["ifname", device])
        return await self._run(*args)

    async def list_wifi(self, device: str | None = None) -> list[WifiNetwork]:
        args = ["device", "wifi", "list"]
        if device:
            args.extend(["ifname", device])
        data = await self._run_json(*args)
        return [
            WifiNetwork(
                ssid=d.get("SSID", ""),
                bssid=d.get("BSSID", ""),
                signal=int(d.get("SIGNAL", "0")),
                security=d.get("SECURITY", ""),
                frequency=int(d.get("FREQ", "0")),
                active=d.get("IN-USE", "") == "*",
                in_use=d.get("IN-USE", "") == "*",
            )
            for d in data
            if d.get("SSID")
        ]

    async def connect_wifi(self, ssid: str, password: str | None = None, device: str | None = None) -> str:
        args = ["device", "wifi", "connect", ssid]
        if password:
            args.extend(["password", password])
        if device:
            args.extend(["ifname", device])
        return await self._run(*args)

    async def disconnect_wifi(self, device: str | None = None) -> str:
        args = ["device", "disconnect"]
        if device:
            args.extend(["ifname", device])
        return await self._run(*args)

    # --- Connections ---
    async def list_connections(self) -> list[NetworkConnection]:
        data = await self._run_json("connection", "show")
        return [
            NetworkConnection(
                name=d.get("NAME", ""),
                uuid=d.get("UUID", ""),
                type=d.get("TYPE", ""),
                device=d.get("DEVICE") or None,
                autoconnect=d.get("AUTOCONNECT", "yes") == "yes",
            )
            for d in data
        ]

    async def up_connection(self, name: str) -> str:
        return await self._run("connection", "up", name)

    async def down_connection(self, name: str) -> str:
        return await self._run("connection", "down", name)

    async def delete_connection(self, name: str) -> str:
        return await self._run("connection", "delete", name)

    async def modify_connection(self, name: str, **properties) -> str:
        args = ["connection", "modify", name]
        for k, v in properties.items():
            args.extend([k, str(v)])
        return await self._run(*args)

    # --- VPN ---
    async def list_vpn(self) -> list[NetworkConnection]:
        conns = await self.list_connections()
        return [c for c in conns if c.type == "vpn"]

    async def connect_vpn(self, name: str) -> str:
        return await self.up_connection(name)

    async def disconnect_vpn(self, name: str) -> str:
        return await self.down_connection(name)

    # --- Status ---
    async def get_networking_enabled(self) -> bool:
        output = await self._run("networking")
        return "enabled" in output.lower()

    async def set_networking(self, enabled: bool) -> str:
        return await self._run("networking", "on" if enabled else "off")

    async def get_wifi_enabled(self) -> bool:
        output = await self._run("radio", "wifi")
        return "enabled" in output.lower()

    async def set_wifi(self, enabled: bool) -> str:
        return await self._run("radio", "wifi", "on" if enabled else "off")

    async def get_ethernet_enabled(self) -> bool:
        # No direct command, check device states
        devices = await self.get_devices()
        eth = [d for d in devices if d.type == "ethernet"]
        return any(d.state == "connected" for d in eth)

    # --- DNS ---
    async def get_dns_servers(self, device: str) -> list[str]:
        output = await self._run("device", "show", device, "|", "grep", "IP4.DNS")
        return [line.split(":")[1].strip() for line in output.splitlines() if "IP4.DNS" in line]


network_manager = NetworkManager()