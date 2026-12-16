"""
Bluetooth management tools - BlueZ via bluetoothctl.
"""

from jarvis_framework.apis import bluetooth
from jarvis_framework.base import tool


@tool(
    name="bluetooth.adapters",
    description="List Bluetooth adapters",
    capabilities=frozenset({"bluetooth"}),
)
async def list_adapters() -> list[dict]:
    adapters = await bluetooth.bluetooth_controller.get_adapters()
    return [
        {
            "mac": a.mac,
            "name": a.name,
            "powered": a.powered,
            "discoverable": a.discoverable,
            "pairable": a.pairable,
            "discovering": a.discovering,
        }
        for a in adapters
    ]


@tool(
    name="bluetooth.adapter_power",
    description="Power adapter on/off",
    capabilities=frozenset({"bluetooth"}),
)
async def set_adapter_power(powered: bool, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.set_powered(powered, adapter)


@tool(
    name="bluetooth.adapter_discoverable",
    description="Set adapter discoverable",
    capabilities=frozenset({"bluetooth"}),
)
async def set_discoverable(discoverable: bool, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.set_discoverable(discoverable, adapter)


@tool(
    name="bluetooth.scan_start",
    description="Start device discovery",
    capabilities=frozenset({"bluetooth"}),
)
async def scan_start(adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.start_scan(adapter)


@tool(
    name="bluetooth.scan_stop",
    description="Stop device discovery",
    capabilities=frozenset({"bluetooth"}),
)
async def scan_stop(adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.stop_scan(adapter)


@tool(
    name="bluetooth.devices",
    description="List known Bluetooth devices",
    capabilities=frozenset({"bluetooth"}),
)
async def list_devices() -> list[dict]:
    devices = await bluetooth.bluetooth_controller.get_devices()
    return [
        {
            "mac": d.mac,
            "name": d.name,
            "paired": d.paired,
            "trusted": d.trusted,
            "connected": d.connected,
            "battery": d.battery,
            "rssi": d.rssi,
            "uuids": d.uuids,
        }
        for d in devices
    ]


@tool(
    name="bluetooth.device_info",
    description="Get detailed device info",
    capabilities=frozenset({"bluetooth"}),
)
async def device_info(mac: str) -> dict | None:
    info = await bluetooth.bluetooth_controller._get_device_info(mac)
    if not info:
        return None
    return {
        "mac": info.mac,
        "name": info.name,
        "paired": info.paired,
        "trusted": info.trusted,
        "connected": info.connected,
        "battery": info.battery,
        "rssi": info.rssi,
        "uuids": info.uuids,
    }


@tool(
    name="bluetooth.pair",
    description="Pair with device",
    capabilities=frozenset({"bluetooth"}),
)
async def pair(mac: str, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.pair(mac, adapter)


@tool(
    name="bluetooth.unpair",
    description="Remove/unpair device",
    capabilities=frozenset({"bluetooth"}),
)
async def unpair(mac: str, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.unpair(mac, adapter)


@tool(
    name="bluetooth.trust",
    description="Trust device",
    capabilities=frozenset({"bluetooth"}),
)
async def trust(mac: str, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.trust(mac, adapter)


@tool(
    name="bluetooth.untrust",
    description="Untrust device",
    capabilities=frozenset({"bluetooth"}),
)
async def untrust(mac: str, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.untrust(mac, adapter)


@tool(
    name="bluetooth.connect",
    description="Connect to device",
    capabilities=frozenset({"bluetooth"}),
)
async def connect(mac: str, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.connect(mac, adapter)


@tool(
    name="bluetooth.disconnect",
    description="Disconnect device",
    capabilities=frozenset({"bluetooth"}),
)
async def disconnect(mac: str, adapter: str | None = None) -> str:
    return await bluetooth.bluetooth_controller.disconnect(mac, adapter)


@tool(
    name="bluetooth.profile",
    description="Set audio profile (a2dp-sink, hsp-hs, off)",
    capabilities=frozenset({"bluetooth"}),
)
async def set_profile(mac: str, profile: str) -> str:
    return await bluetooth.bluetooth_controller.set_profile(mac, profile)


@tool(
    name="bluetooth.battery",
    description="Get device battery level",
    capabilities=frozenset({"bluetooth"}),
)
async def get_battery(mac: str) -> int | None:
    return await bluetooth.bluetooth_controller.get_battery(mac)