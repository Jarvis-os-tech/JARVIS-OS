#!/usr/bin/env python3
"""
Jarvis OS Control Framework - Main Entry Point
Demonstrates dynamic plugin discovery and tool dispatch.
"""

import asyncio
import logging
from pathlib import Path

from jarvis_framework import create_dispatcher

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


async def main():
    # Define plugin directories (can be multiple)
    plugin_dirs = [
        Path(__file__).parent / "jarvis_plugins",
        Path.home() / ".config" / "jarvis" / "plugins",
    ]

    # Capabilities granted to this session (simulating user consent)
    allowed_caps = {"hyprland", "audio", "power", "network", "bluetooth", "files", "packages"}

    print("🔍 Discovering plugins...")
    dispatcher = await create_dispatcher(plugin_dirs, allowed_caps)

    tools = dispatcher.list_tools()
    print(f"\n📦 Loaded {len(tools)} tools:")
    for tool in tools:
        caps = f" [{', '.join(sorted(tool.capabilities))}]" if tool.capabilities else ""
        print(f"  • {tool.name}{caps}: {tool.description}")

    print("\n🧪 Testing a few tools...")

    # Test window listing (requires Hyprland)
    try:
        result = await dispatcher.execute("window.list")
        print(f"\n🪟 Windows: {len(result)} open")
        for w in result[:3]:
            print(f"  - {w['class']}: {w['title'][:50]} (ws: {w['workspace']})")
    except Exception as e:
        print(f"\n🪟 window.list: {e}")

    # Test audio sinks
    try:
        result = await dispatcher.execute("audio.sinks")
        print(f"\n🔊 Audio sinks: {len(result)}")
        for s in result:
            def_mark = " ⭐" if s["default"] else ""
            print(f"  - [{s['id']}] {s['name']}: {int(s['volume']*100)}%{' MUTED' if s['mute'] else ''}{def_mark}")
    except Exception as e:
        print(f"\n🔊 audio.sinks: {e}")

    # Test battery
    try:
        result = await dispatcher.execute("power.battery")
        if result:
            print(f"\n🔋 Battery: {result['percentage']:.0f}% ({result['state']})")
        else:
            print("\n🔋 No battery found")
    except Exception as e:
        print(f"\n🔋 power.battery: {e}")

    # Test capability gating
    print("\n🔒 Testing capability gating...")
    dispatcher.revoke_capability("power")
    ok, reason = dispatcher.can_execute("power.reboot")
    print(f"  power.reboot without 'power' cap: {ok} ({reason})")
    dispatcher.grant_capability("power")
    ok, reason = dispatcher.can_execute("power.reboot")
    print(f"  power.reboot with 'power' cap: {ok}")

    print("\n✅ Framework demo complete")


if __name__ == "__main__":
    asyncio.run(main())