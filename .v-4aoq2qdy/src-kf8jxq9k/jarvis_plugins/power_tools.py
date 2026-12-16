"""
Example plugin: Power and session management tools.
"""

from jarvis_framework.apis import power
from jarvis_framework.base import tool


@tool(
    name="power.suspend",
    description="Suspend system",
    capabilities=frozenset({"power"}),
)
async def suspend() -> str:
    return await power.power_manager.suspend()


@tool(
    name="power.hibernate",
    description="Hibernate system",
    capabilities=frozenset({"power"}),
)
async def hibernate() -> str:
    return await power.power_manager.hibernate()


@tool(
    name="power.reboot",
    description="Reboot system",
    capabilities=frozenset({"power"}),
)
async def reboot() -> str:
    return await power.power_manager.reboot()


@tool(
    name="power.poweroff",
    description="Power off system",
    capabilities=frozenset({"power"}),
)
async def poweroff() -> str:
    return await power.power_manager.poweroff()


@tool(
    name="power.lock",
    description="Lock session",
    capabilities=frozenset({"power"}),
)
async def lock() -> str:
    return await power.power_manager.lock()


@tool(
    name="power.battery",
    description="Get battery info",
    capabilities=frozenset({"power"}),
)
async def battery() -> dict | None:
    bat = await power.power_manager.get_primary_battery()
    if not bat:
        return None
    return {
        "percentage": bat.percentage,
        "state": bat.state,
        "time_to_empty": bat.time_to_empty,
        "time_to_full": bat.time_to_full,
        "capacity": bat.capacity,
    }


@tool(
    name="power.brightness_get",
    description="Get brightness for all backlights",
    capabilities=frozenset({"power"}),
)
async def get_brightness() -> dict:
    return await power.power_manager.get_brightness()


@tool(
    name="power.brightness_set",
    description="Set brightness percentage",
    capabilities=frozenset({"power"}),
)
async def set_brightness(device: str, percent: int) -> str:
    return await power.power_manager.set_brightness(device, percent)


@tool(
    name="power.sessions",
    description="List active sessions",
    capabilities=frozenset({"power"}),
)
async def list_sessions() -> list[dict]:
    sessions = await power.power_manager.list_sessions()
    return [
        {
            "id": s.id,
            "user": s.user,
            "seat": s.seat,
            "type": s.type,
            "class": s.class_,
            "active": s.active,
            "state": s.state,
        }
        for s in sessions
    ]


@tool(
    name="power.thermal",
    description="Get thermal zones",
    capabilities=frozenset({"power"}),
)
async def get_thermal() -> dict:
    return await power.power_manager.get_thermal()