"""
Example plugin: Hyprland window management tools.
"""

from jarvis_framework.base import tool
from jarvis_framework.apis import hyprland


@tool(
    name="window.list",
    description="List all open windows",
    capabilities=frozenset({"hyprland"}),
)
async def list_windows() -> list[dict]:
    client = hyprland.get_client()
    windows = await client.get_clients()
    return [
        {
            "address": w.address,
            "class": w.class_name,
            "title": w.title,
            "workspace": w.workspace.get("name", ""),
            "floating": w.floating,
            "fullscreen": w.fullscreen,
        }
        for w in windows
    ]


@tool(
    name="window.focus",
    description="Focus a window by address",
    capabilities=frozenset({"hyprland"}),
)
async def focus_window(address: str) -> str:
    client = hyprland.get_client()
    return await client.focus_window(address)


@tool(
    name="window.close",
    description="Close a window by address",
    capabilities=frozenset({"hyprland"}),
)
async def close_window(address: str) -> str:
    client = hyprland.get_client()
    return await client.close_window(address)


@tool(
    name="window.move_to_workspace",
    description="Move window to workspace",
    capabilities=frozenset({"hyprland"}),
)
async def move_window_to_workspace(address: str, workspace: str) -> str:
    client = hyprland.get_client()
    return await client.move_to_workspace(address, workspace)


@tool(
    name="window.toggle_floating",
    description="Toggle floating state",
    capabilities=frozenset({"hyprland"}),
)
async def toggle_floating(address: str) -> str:
    client = hyprland.get_client()
    return await client.toggle_floating(address)


@tool(
    name="window.toggle_fullscreen",
    description="Toggle fullscreen",
    capabilities=frozenset({"hyprland"}),
)
async def toggle_fullscreen(address: str) -> str:
    client = hyprland.get_client()
    return await client.toggle_fullscreen(address)


@tool(
    name="workspace.list",
    description="List all workspaces",
    capabilities=frozenset({"hyprland"}),
)
async def list_workspaces() -> list[dict]:
    client = hyprland.get_client()
    workspaces = await client.get_workspaces()
    return [
        {
            "id": w.id,
            "name": w.name,
            "monitor": w.monitor,
            "windows": w.windows,
        }
        for w in workspaces
    ]


@tool(
    name="workspace.switch",
    description="Switch to workspace",
    capabilities=frozenset({"hyprland"}),
)
async def switch_workspace(name: str) -> str:
    client = hyprland.get_client()
    return await client.workspace(name)


@tool(
    name="workspace.next",
    description="Next workspace",
    capabilities=frozenset({"hyprland"}),
)
async def next_workspace() -> str:
    client = hyprland.get_client()
    return await client.workspace_next()


@tool(
    name="workspace.prev",
    description="Previous workspace",
    capabilities=frozenset({"hyprland"}),
)
async def prev_workspace() -> str:
    client = hyprland.get_client()
    return await client.workspace_prev()