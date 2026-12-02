"""
Network management tools - NetworkManager via nmcli.
"""

from jarvis_framework.base import tool
from jarvis_framework.apis import network


@tool(
    name="network.devices",
    description="List network interfaces",
    capabilities=frozenset({"network"}),
)
async def list_devices() -> list[dict]:
    devices = await network.network_manager.get_devices()
    return [
        {
            "name": d.name,
            "type": d.type,
            "state": d.state,
            "connection": d.connection,
            "ip4": d.ip4_address,
            "ip6": d.ip6_address,
        }
        for d in devices
    ]


@tool(
    name="network.wifi_scan",
    description="Trigger WiFi rescan",
    capabilities=frozenset({"network"}),
)
async def wifi_scan(device: str | None = None) -> str:
    return await network.network_manager.wifi_rescan(device)


@tool(
    name="network.wifi_list",
    description="List available WiFi networks",
    capabilities=frozenset({"network"}),
)
async def list_wifi(device: str | None = None) -> list[dict]:
    nets = await network.network_manager.list_wifi(device)
    return [
        {
            "ssid": n.ssid,
            "bssid": n.bssid,
            "signal": n.signal,
            "security": n.security,
            "frequency": n.frequency,
            "active": n.active,
        }
        for n in nets
    ]


@tool(
    name="network.wifi_connect",
    description="Connect to WiFi network",
    capabilities=frozenset({"network"}),
)
async def wifi_connect(ssid: str, password: str | None = None, device: str | None = None) -> str:
    return await network.network_manager.connect_wifi(ssid, password, device)


@tool(
    name="network.wifi_disconnect",
    description="Disconnect WiFi",
    capabilities=frozenset({"network"}),
)
async def wifi_disconnect(device: str | None = None) -> str:
    return await network.network_manager.disconnect_wifi(device)


@tool(
    name="network.connections",
    description="List saved connections",
    capabilities=frozenset({"network"}),
)
async def list_connections() -> list[dict]:
    conns = await network.network_manager.list_connections()
    return [
        {
            "name": c.name,
            "uuid": c.uuid,
            "type": c.type,
            "device": c.device,
            "autoconnect": c.autoconnect,
        }
        for c in conns
    ]


@tool(
    name="network.connection_up",
    description="Activate a connection",
    capabilities=frozenset({"network"}),
)
async def connection_up(name: str) -> str:
    return await network.network_manager.up_connection(name)


@tool(
    name="network.connection_down",
    description="Deactivate a connection",
    capabilities=frozenset({"network"}),
)
async def connection_down(name: str) -> str:
    return await network.network_manager.down_connection(name)


@tool(
    name="network.vpn_list",
    description="List VPN connections",
    capabilities=frozenset({"network"}),
)
async def list_vpn() -> list[dict]:
    vpns = await network.network_manager.list_vpn()
    return [
        {
            "name": v.name,
            "uuid": v.uuid,
            "device": v.device,
            "autoconnect": v.autoconnect,
        }
        for v in vpns
    ]


@tool(
    name="network.vpn_connect",
    description="Connect to VPN",
    capabilities=frozenset({"network"}),
)
async def vpn_connect(name: str) -> str:
    return await network.network_manager.connect_vpn(name)


@tool(
    name="network.vpn_disconnect",
    description="Disconnect VPN",
    capabilities=frozenset({"network"}),
)
async def vpn_disconnect(name: str) -> str:
    return await network.network_manager.disconnect_vpn(name)


@tool(
    name="network.networking_toggle",
    description="Enable/disable networking",
    capabilities=frozenset({"network"}),
)
async def toggle_networking(enabled: bool) -> str:
    return await network.network_manager.set_networking(enabled)


@tool(
    name="network.wifi_toggle",
    description="Enable/disable WiFi radio",
    capabilities=frozenset({"network"}),
)
async def toggle_wifi(enabled: bool) -> str:
    return await network.network_manager.set_wifi(enabled)