"""
Jarvis OS Control Framework
Modular, auto-registering tools with direct system API bindings.
"""

from .apis import audio, bluetooth, files, hyprland, network, packages, power
from .base import Tool, requires_capability, tool
from .dispatcher import Dispatcher, ToolSpec, create_dispatcher

__all__ = [
    "Dispatcher",
    "Tool",
    "ToolSpec",
    "audio",
    "bluetooth",
    "create_dispatcher",
    "files",
    "hyprland",
    "network",
    "packages",
    "power",
    "requires_capability",
    "tool",
]