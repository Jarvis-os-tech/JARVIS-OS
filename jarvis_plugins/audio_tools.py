"""
Example plugin: Audio control tools.
"""

from jarvis_framework.apis import audio
from jarvis_framework.base import tool


@tool(
    name="audio.sinks",
    description="List audio output devices",
    capabilities=frozenset({"audio"}),
)
async def list_sinks() -> list[dict]:
    sinks = await audio.audio_controller.get_sinks()
    return [
        {
            "id": s.id,
            "name": s.name,
            "volume": s.volume,
            "mute": s.mute,
            "default": s.default,
        }
        for s in sinks
    ]


@tool(
    name="audio.sources",
    description="List audio input devices",
    capabilities=frozenset({"audio"}),
)
async def list_sources() -> list[dict]:
    sources = await audio.audio_controller.get_sources()
    return [
        {
            "id": s.id,
            "name": s.name,
            "volume": s.volume,
            "mute": s.mute,
            "default": s.default,
        }
        for s in sources
    ]


@tool(
    name="audio.volume_set",
    description="Set volume for a device (0.0-1.0)",
    capabilities=frozenset({"audio"}),
)
async def set_volume(device_id: int, volume: float) -> str:
    return await audio.audio_controller.set_volume(device_id, volume)


@tool(
    name="audio.volume_up",
    description="Increase volume",
    capabilities=frozenset({"audio"}),
)
async def volume_up(device_id: int, step: float = 0.05) -> str:
    return await audio.audio_controller.volume_up(device_id, step)


@tool(
    name="audio.volume_down",
    description="Decrease volume",
    capabilities=frozenset({"audio"}),
)
async def volume_down(device_id: int, step: float = 0.05) -> str:
    return await audio.audio_controller.volume_down(device_id, step)


@tool(
    name="audio.mute_toggle",
    description="Toggle mute",
    capabilities=frozenset({"audio"}),
)
async def toggle_mute(device_id: int) -> str:
    return await audio.audio_controller.toggle_mute(device_id)


@tool(
    name="audio.default_sink",
    description="Set default output device",
    capabilities=frozenset({"audio"}),
)
async def set_default_sink(device_id: int) -> str:
    return await audio.audio_controller.set_default_sink(device_id)


@tool(
    name="audio.streams",
    description="List active audio streams",
    capabilities=frozenset({"audio"}),
)
async def list_streams() -> list[dict]:
    streams = await audio.audio_controller.list_streams()
    return [
        {
            "id": s.id,
            "name": s.name,
            "device_id": s.device_id,
            "volume": s.volume,
            "mute": s.mute,
        }
        for s in streams
    ]


@tool(
    name="audio.bluetooth_profile",
    description="Set Bluetooth audio profile",
    capabilities=frozenset({"audio", "bluetooth"}),
)
async def set_bt_profile(mac: str, profile: str) -> str:
    return await audio.audio_controller.set_bluetooth_profile(mac, profile)