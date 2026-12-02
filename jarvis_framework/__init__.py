"""
Jarvis OS Control Framework
Modular, auto-registering tools with direct system API bindings.
"""

from .dispatcher import Dispatcher, ToolSpec, create_dispatcher
from .base import Tool, tool, requires_capability
from .apis import hyprland, audio, power, notifications, input, network, bluetooth, files, packages

__all__ = [
    "Dispatcher",
    "ToolSpec",
    "create_dispatcher",
    "Tool",
    "tool",
    "requires_capability",
    "hyprland",
    "audio",
    "power",
    "notifications",
    "input",
    "network",
    "bluetooth",
    "files",
    "packages",
]