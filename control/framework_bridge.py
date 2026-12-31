"""Bridge between jarvis_framework plugin system and JARVIS control policy."""
from __future__ import annotations

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis_framework.dispatcher import Dispatcher

from .config import Config
from .security import TIER_DANGEROUS, TIER_FORBIDDEN, get_admin_tier
from .tools import Denied, NeedsConfirmation, Policy, Result

log = logging.getLogger("jarvis.framework_bridge")


# Capability -> policy tier mapping
CAPABILITY_TIER = {
    # SAFE (tier 0) - read-only, no side effects
    "files.read": 0,
    "files.list": 0,
    "files.find": 0,
    "files.grep": 0,
    "files.locate": 0,
    "files.trash_list": 0,
    "files.xdg_dirs": 0,
    "files.mounts": 0,
    "audio.sinks": 0,
    "audio.sources": 0,
    "audio.streams": 0,
    "bluetooth.adapters": 0,
    "bluetooth.devices": 0,
    "bluetooth.device_info": 0,
    "bluetooth.battery": 0,
    "network.devices": 0,
    "network.wifi_list": 0,
    "network.connections": 0,
    "network.vpn_list": 0,
    "packages.installed": 0,
    "packages.explicit": 0,
    "packages.search": 0,
    "packages.search_aur": 0,
    "packages.info": 0,
    "packages.files": 0,
    "packages.updates": 0,
    "packages.updates_aur": 0,
    "packages.kernels": 0,
    "power.battery": 0,
    "power.brightness_get": 0,
    "power.sessions": 0,
    "power.thermal": 0,
    "window.list": 0,
    "workspace.list": 0,
    
    # ELEVATED (tier 1) - modifications with limited scope
    "files.copy": 1,
    "files.move": 1,
    "files.mkdir": 1,
    "files.mount": 1,
    "files.unmount": 1,
    "audio.volume_set": 1,
    "audio.volume_up": 1,
    "audio.volume_down": 1,
    "audio.mute_toggle": 1,
    "audio.default_sink": 1,
    "audio.bluetooth_profile": 1,
    "bluetooth.adapter_power": 1,
    "bluetooth.adapter_discoverable": 1,
    "bluetooth.scan_start": 1,
    "bluetooth.scan_stop": 1,
    "bluetooth.pair": 1,
    "bluetooth.trust": 1,
    "bluetooth.connect": 1,
    "bluetooth.profile": 1,
    "network.wifi_scan": 1,
    "network.wifi_connect": 1,
    "network.connection_up": 1,
    "network.connection_down": 1,
    "network.vpn_connect": 1,
    "network.vpn_disconnect": 1,
    "network.networking_toggle": 1,
    "network.wifi_toggle": 1,
    "packages.install": 1,
    "packages.install_aur": 1,
    "packages.upgrade": 1,
    "packages.upgrade_aur": 1,
    "packages.remove_orphans": 1,
    "power.brightness_set": 1,
    
    # DANGEROUS (tier 2) - destructive or system-wide
    "files.delete": 2,
    "files.trash_empty": 2,
    "bluetooth.unpair": 2,
    "bluetooth.untrust": 2,
    "bluetooth.disconnect": 2,
    "network.wifi_disconnect": 2,
    "packages.remove": 2,
    "packages.clean_cache": 2,  # can be dangerous with keep=0
    "power.suspend": 2,
    "power.hibernate": 2,
    "power.reboot": 2,
    "power.poweroff": 2,
    "power.lock": 2,
    
    # FORBIDDEN (tier 3) - never allowed
}


def capability_tier(capability: str) -> int:
    """Get policy tier for a framework capability."""
    return CAPABILITY_TIER.get(capability, 1)  # default ELEVATED


def framework_tool_name(capability: str, tool_name: str) -> str:
    """Map framework tool to control tool name for policy checking."""
    return f"framework:{capability}.{tool_name}"


class FrameworkBridge:
    """
    Integrates jarvis_framework Dispatcher into JARVIS control system.
    All tool executions go through Policy.check() before dispatch.
    """
    
    def __init__(self, config: Config, plugin_dirs: list[str] | None = None):
        self.config = config
        self.policy = Policy(config)
        import pathlib
        repo_root = pathlib.Path(__file__).resolve().parents[1]
        default_plugin_dirs = [repo_root / "jarvis_plugins"]
        self.plugin_dirs: list[Path | str] = [pathlib.Path(d) for d in (plugin_dirs or default_plugin_dirs)]
        self._dispatcher: Dispatcher | None = None
        self._initialized = False

    
    async def initialize(self) -> None:
        """Discover and load framework plugins."""
        if self._initialized:
            return
        
        # Import here to avoid circular deps
        from jarvis_framework.dispatcher import create_dispatcher
        
        # Grant read, install, remove, and upgrade rights separately.
        high_level_capabilities = {
            "audio", "bluetooth", "files", "network", "power", "hyprland",
            "packages.read", "packages.install", "packages.aur", "packages.remove",
            "packages.upgrade", "packages.maintenance",
        }
        self._dispatcher = await create_dispatcher(
            plugin_dirs=self.plugin_dirs,
            allowed_capabilities=high_level_capabilities
        )
        self._initialized = True
        log.info("Framework bridge initialized with %d tools", 
                len(self._dispatcher.list_tools()))
    
    def list_tools(self) -> list[dict]:
        """List available framework tools with policy info."""
        if not self._initialized:
            return []
        
        tools = []
        assert self._dispatcher is not None
        for spec in self._dispatcher.list_tools():
            # Extract capability from tool name (e.g., "audio.volume_set" -> "audio")
            cap = spec.name.split(".")[0] if "." in spec.name else "unknown"
            tier = max(capability_tier(spec.name), get_admin_tier(spec.name))
            tools.append({
                "name": spec.name,
                "description": spec.description,
                "capability": cap,
                "tier": tier,
                "params": spec.params,
            })
        return tools
    
    async def execute(self, tool_name: str, args: dict, dry_run: bool = False) -> Result:
        """Execute a framework tool through policy check."""
        if not self._initialized:
            await self.initialize()
        
        # Parse capability from tool name
        if "." not in tool_name:
            return Result(False, f"Invalid framework tool name: {tool_name}")
        
        capability, actual_tool = tool_name.split(".", 1)
        tier = max(capability_tier(tool_name), get_admin_tier(tool_name, args))
        
        # Policy check (deny_patterns and TIER_FORBIDDEN take precedence over confirmation)
        try:
            control_tool_name = framework_tool_name(capability, actual_tool)
            from .guardian import check_action
            check_action(control_tool_name, args)
            self.policy.check(
                description=f"Framework tool: {tool_name}",
                tool_name=control_tool_name,
                args=args
            )
            if tier >= TIER_FORBIDDEN:
                raise Denied(f"Forbidden framework tool: {tool_name} (tier={tier})")
            if tier == TIER_DANGEROUS:
                raise NeedsConfirmation(f"Framework tool: {tool_name}")
        except (Denied, PermissionError) as e:
            return Result(False, f"Policy denied: {e}")
        except NeedsConfirmation as e:
            if tier >= TIER_FORBIDDEN:
                return Result(False, f"Policy denied: Forbidden framework tool: {tool_name} (tier={tier})")
            return Result(False, f"Needs confirmation: {e}")
        
        if dry_run:
            return Result(True, f"[dry-run] Would execute {tool_name} with {args}")
        
        # Execute via dispatcher (use full tool name as registered)
        try:
            assert self._dispatcher is not None
            result = await self._dispatcher.execute(tool_name, **args)
            if tool_name in ("audio.sinks", "audio.sources") and (not result or result == []):
                kind = "sink" if tool_name == "audio.sinks" else "source"
                parsed = await asyncio.to_thread(_parse_wpctl_audio, kind)
                if parsed:
                    result = parsed
            return Result(True, str(result))
        except PermissionError as e:
            return Result(False, f"Capability denied: {e}")
        except Exception as e:
            log.exception("Framework tool execution failed: %s", tool_name)
            return Result(False, f"Execution error: {e}")
    
    def get_tool_schema(self, tool_name: str) -> dict | None:
        """Get JSON schema for a framework tool."""
        if not self._initialized:
            return None
        
        if "." not in tool_name:
            return None
        
        assert self._dispatcher is not None
        spec = self._dispatcher.get_tool(tool_name)
        if not spec:
            return None
        
        return {
            "name": f"framework.{tool_name}",
            "description": spec.description,
            "parameters": spec.params,
        }


def _parse_wpctl_audio(filter_type: str) -> list[dict]:
    """Parse `wpctl status -n` reliably for Audio Sinks, Sources, or Streams."""
    import re
    import shutil
    import subprocess

    wpctl = shutil.which("wpctl")
    if not wpctl:
        return []
    proc = subprocess.run([wpctl, "status", "-n"], capture_output=True, text=True, timeout=5, check=False)
    if proc.returncode != 0 or not proc.stdout:
        return []
    in_audio = False
    section = None
    devices: list[dict] = []
    for raw_line in proc.stdout.splitlines():
        stripped = raw_line.strip()
        if stripped == "Audio":
            in_audio = True
            section = None
            continue
        if stripped in ("Video", "Settings"):
            in_audio = False
            section = None
            continue
        if not in_audio:
            continue
        if "Sinks:" in stripped:
            section = "sink"
            continue
        if "Sources:" in stripped:
            section = "source"
            continue
        if "Streams:" in stripped:
            section = "stream"
            continue
        if any(tag in stripped for tag in ("Devices:", "Filters:")):
            section = None
            continue
        if section != filter_type:
            continue
        clean = stripped.lstrip("│├└─ ").strip()
        is_default = clean.startswith("*")
        if is_default:
            clean = clean[1:].strip()
        match = re.match(r"^(\d+)\.\s+(.+?)(?:\s+\[vol:\s+([\d.]+)(.*?)\])?$", clean)
        if match:
            dev_id = int(match.group(1))
            name = match.group(2).strip()
            vol = float(match.group(3)) if match.group(3) else 1.0
            extra = match.group(4) or ""
            devices.append({
                "id": dev_id,
                "name": name,
                "volume": vol,
                "mute": "[MUTED]" in extra or "[MUTED]" in clean,
                "default": is_default,
            })
    return devices


# Tool schemas for the model
FRAMEWORK_TOOLS_SCHEMA = [
    {
        "name": "framework_execute",
        "description": "Execute a jarvis_framework plugin tool. Tools are organized by capability: audio, bluetooth, files, network, packages, power, window. All executions go through JARVIS policy (tiers SAFE/ELEVATED/DANGEROUS/FORBIDDEN).",
        "input_schema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "description": "Tool name in format 'capability.tool_name', e.g., 'audio.volume_set', 'files.list', 'network.wifi_connect'"},
                "args": {"type": "object", "description": "Tool arguments as JSON object"},
            },
            "required": ["tool", "args"],
            "additionalProperties": False,
        },
    },
    {
        "name": "framework_list",
        "description": "List all available framework tools with their capabilities and policy tiers.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "framework_schema",
        "description": "Get JSON schema for a specific framework tool.",
        "input_schema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "description": "Tool name in format 'capability.tool_name'"},
            },
            "required": ["tool"],
            "additionalProperties": False,
        },
    },
]


def _run_coro_sync(coro):
    """Run a coroutine from synchronous code, safe even inside a running event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def _framework_execute(executor, tool: str, args: dict) -> Result:
    """Executor entry point for framework.execute tool."""
    if not hasattr(executor, "_framework_bridge"):
        executor._framework_bridge = FrameworkBridge(getattr(executor, "config", None) or Config())
    
    bridge = executor._framework_bridge
    return await bridge.execute(tool, args, dry_run=executor.dry_run)


def _framework_list(executor) -> Result:
    """Executor entry point for framework.list tool."""
    if not hasattr(executor, "_framework_bridge"):
        executor._framework_bridge = FrameworkBridge(getattr(executor, "config", None) or Config())
    
    bridge = executor._framework_bridge
    _run_coro_sync(bridge.initialize())
    
    tools = bridge.list_tools()
    return Result(True, json.dumps(tools, indent=2))


def _framework_schema(executor, tool: str) -> Result:
    """Executor entry point for framework.schema tool."""
    if not hasattr(executor, "_framework_bridge"):
        executor._framework_bridge = FrameworkBridge(getattr(executor, "config", None) or Config())
    
    bridge = executor._framework_bridge
    _run_coro_sync(bridge.initialize())
    
    schema = bridge.get_tool_schema(tool)
    if not schema:
        return Result(False, f"Tool not found: {tool}")
    
    return Result(True, json.dumps(schema, indent=2))