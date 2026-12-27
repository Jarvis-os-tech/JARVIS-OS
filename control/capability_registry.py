"""Tiered capability registry (282 capabilities) ported from Jarvis control_core.

Preserves closed-by-default voice policy tiers:
- ROUTINE: safe everyday desktop controls
- AUTONOMOUS_VOICE: risk=0 observations + ROUTINE, minus HARD_DENY_VOICE
- REVIEWED_VOICE: higher-risk or state-mutating capabilities requiring review/confirmation
- HARD_DENY_VOICE: sensitive capabilities blocked from autonomous voice execution
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_DATA_PATH = Path(__file__).with_name("capabilities_data.json")

ROUTINE = frozenset((
    "audio.volume", "audio.mute", "display.brightness", "display.brightness_delta",
    "display.nightlight", "display.temperature", "workspace.switch",
    "window.focus", "window.move", "window.float", "window.fullscreen", "window.maximize",
    "window.minimize", "window.position", "window.resize", "window.center", "window.snap",
    "window.cycle", "media.set", "media.next", "media.previous", "media.seek",
    "session.lock", "omarchy.dnd", "omarchy.menu", "power.profile",
))

HARD_DENY_VOICE = frozenset((
    "account.password", "file.create", "file.edit", "file.read", "file.search", "file.properties",
    "file.find_ext", "file.find_size", "file.find_recent", "file.trash_list",
    "clipboard.read", "clipboard.write", "window.type", "window.type_visual", "window.fill",
    "window.text", "window.copy", "window.cut", "window.paste", "file.paste",
    "environment.read", "environment.set", "environment.unset",
))


def _tool_executable_exists(tool: str) -> bool:
    if shutil.which(tool):
        return True
    for prefix in ("/usr/bin/", "/usr/local/bin/", "/usr/share/omarchy/bin/"):
        if os.access(prefix + tool, os.X_OK):
            return True
    if tool.startswith("../share/omarchy/bin/"):
        return os.access("/usr/share/omarchy/bin/" + tool.split("/")[-1], os.X_OK)
    return False


def _valid_value(value: Any, schema: dict[str, Any]) -> bool:
    if not isinstance(schema, dict):
        return True
    kind = schema.get("type")
    if kind == "integer":
        return (
            type(value) is int
            and schema.get("minimum", value) <= value <= schema.get("maximum", value)
        )
    if kind == "string":
        if not isinstance(value, str) or "\0" in value:
            return False
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            return False
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            return False
        return not any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)
    return True


@dataclass(frozen=True)
class CapabilitySpec:
    name: str
    description: str
    risk: int
    source: str
    tools: tuple[str, ...] = ()
    params: dict[str, Any] = field(default_factory=dict)
    target: dict[str, Any] = field(default_factory=lambda: {"type": "string", "pattern": "^local$", "maxLength": 128})
    routine: bool = False
    hard_deny: bool = False

    def available(self) -> bool:
        return all(_tool_executable_exists(tool) for tool in self.tools)

    @property
    def tier(self) -> str:
        if self.hard_deny:
            return "hard_deny"
        if self.routine or (self.risk == 0 and self.name not in ("session.list", "file.snapshot", "file.trash_list")):
            return "autonomous"
        return "reviewed"

    def validate(self, target: str = "local", parameters: dict[str, Any] | None = None) -> str | None:
        params = {} if parameters is None else parameters
        if not _valid_value(target, self.target):
            return f"invalid target {target!r} for {self.name}"
        if not isinstance(params, dict):
            return "parameters must be a JSON object"
        expected_keys = set(self.params.keys())
        if set(params.keys()) != expected_keys:
            return f"expected parameters {sorted(expected_keys)} for {self.name}"
        for key, schema in self.params.items():
            if not _valid_value(params[key], schema):
                return f"invalid parameter {key!r} for {self.name}"
        return None

    def to_dict(self, *, check_availability: bool = True) -> dict[str, Any]:
        return {
            "id": self.name,
            "domain": self.name.split(".", 1)[0] if "." in self.name else "core",
            "description": self.description,
            "risk": self.risk,
            "tier": self.tier,
            "routine": self.routine,
            "source": self.source,
            "tools": list(self.tools),
            "available": self.available() if check_availability else None,
            "target_schema": self.target,
            "parameters": self.params,
        }


def _load_capabilities() -> dict[str, CapabilitySpec]:
    if not _DATA_PATH.is_file():
        return {}
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    specs: dict[str, CapabilitySpec] = {}
    for name, item in raw.items():
        specs[name] = CapabilitySpec(
            name=name,
            description=str(item.get("description", "")),
            risk=int(item.get("risk", 0)),
            source=str(item.get("source", "")),
            tools=tuple(item.get("tools") or ()),
            params=dict(item.get("params") or {}),
            target=dict(item.get("target") or {"type": "string", "pattern": "^local$", "maxLength": 128}),
            routine=name in ROUTINE or bool(item.get("routine")),
            hard_deny=name in HARD_DENY_VOICE or bool(item.get("hard_deny")),
        )
    return specs


ALL_CAPABILITIES: dict[str, CapabilitySpec] = _load_capabilities()
AUTONOMOUS_VOICE = frozenset(
    name for name, spec in ALL_CAPABILITIES.items() if spec.tier == "autonomous"
)
REVIEWED_VOICE = frozenset(
    name for name, spec in ALL_CAPABILITIES.items() if spec.tier == "reviewed"
)


def tier_for(capability: str) -> str:
    spec = ALL_CAPABILITIES.get(capability)
    if spec is None:
        return "unknown"
    return spec.tier


def summary() -> dict[str, Any]:
    domains: dict[str, int] = {}
    avail_count = 0
    for name, spec in ALL_CAPABILITIES.items():
        dom = name.split(".", 1)[0] if "." in name else "core"
        domains[dom] = domains.get(dom, 0) + 1
        if spec.available():
            avail_count += 1
    return {
        "total": len(ALL_CAPABILITIES),
        "available": avail_count,
        "tiers": {
            "autonomous": len(AUTONOMOUS_VOICE),
            "reviewed": len(REVIEWED_VOICE),
            "hard_deny": len(HARD_DENY_VOICE & set(ALL_CAPABILITIES)),
        },
        "domains": dict(sorted(domains.items())),
    }


def catalog(
    query: str = "",
    tier: str = "",
    available_only: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    terms = [t for t in re.findall(r"[a-z0-9_]+", query.casefold()) if t]
    rows: list[dict[str, Any]] = []
    for name in sorted(ALL_CAPABILITIES):
        spec = ALL_CAPABILITIES[name]
        if tier and spec.tier != tier:
            continue
        if available_only and not spec.available():
            continue
        if terms:
            corpus = f"{name} {spec.description} {spec.source}".casefold()
            if not all(t in corpus for t in terms):
                continue
        rows.append(spec.to_dict(check_availability=True))
        if len(rows) >= max(1, min(int(limit), 500)):
            break
    return rows


def map_to_executor_call(
    capability: str,
    target: str = "local",
    parameters: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """Map a tiered capability ID to a bounded Executor tool + args, or None if unmapped."""
    params = dict(parameters or {})
    if capability == "audio.state":
        return "system_control", {"action": "volume_get"}
    if capability in ("audio.active", "audio.devices"):
        return "system_query", {"topic": "audio"}
    if capability == "audio.output":
        return "framework_execute", {"tool": "audio.sinks", "args": {}}
    if capability == "audio.input":
        return "framework_execute", {"tool": "audio.sources", "args": {}}
    if capability == "audio.volume":
        return "system_control", {"action": "volume_set", "value": params["percent"]}
    if capability == "audio.mute":
        state = params.get("state", "toggle")
        if state == "toggle":
            return "omarchy_cli", {"command": "audio output volume mute-toggle"}
        return "system_control", {"action": "mute_set", "enabled": state == "on"}
    if capability == "battery.state":
        return "system_query", {"topic": "battery"}
    if capability == "display.brightness_state":
        return "system_control", {"action": "brightness_get"}
    if capability == "display.brightness":
        return "system_control", {"action": "brightness_set", "value": params["percent"]}
    if capability == "display.brightness_delta":
        return "system_control", {"action": "brightness_adjust", "value": params["delta"]}
    if capability == "display.nightlight":
        state = params.get("state", "toggle")
        if state == "toggle":
            return "system_control", {"action": "nightlight_toggle"}
        return "system_control", {"action": "nightlight_set", "enabled": state == "on"}
    if capability == "workspace.switch":
        return "system_control", {"action": "workspace_switch", "workspace": str(target)}
    if capability == "desktop.state":
        return "hypr_query", {"kind": "clients"}
    if capability in ("desktop.displays", "display.list"):
        return "hypr_query", {"kind": "monitors"}
    if capability == "desktop.workspaces":
        return "hypr_query", {"kind": "workspaces"}
    if capability == "window.focus":
        return "hypr_dispatch", {"lua": f'hl.dsp.focus({{ window = "address:{target}" }})'}
    if capability == "window.close":
        return "hypr_dispatch", {"lua": f'hl.dsp.window.close({{ window = "address:{target}" }})'}
    if capability == "window.fullscreen":
        return "system_control", {"action": "window_fullscreen"}
    if capability == "window.float":
        return "system_control", {"action": "window_toggle_float"}
    if capability == "window.center":
        return "system_control", {"action": "window_center"}
    if capability == "window.minimize":
        return "system_control", {"action": "window_minimize"}
    if capability == "media.state":
        return "system_control", {"action": "media_status"}
    if capability == "media.next":
        return "system_control", {"action": "media_next"}
    if capability == "media.previous":
        return "system_control", {"action": "media_previous"}
    if capability == "media.set":
        st = {"Playing": "media_play", "Paused": "media_pause"}.get(params.get("state", ""))
        if st:
            return "system_control", {"action": st}
    if capability == "session.lock":
        return "system_power", {"action": "lock"}
    if capability in ("power.shutdown", "power.poweroff"):
        return "system_power", {"action": "shutdown"}
    if capability == "power.reboot":
        return "system_power", {"action": "restart"}
    if capability in ("network.state", "network.ip", "network.ssid", "network.diagnose", "network.dns"):
        return "system_control_extension", {"action": "network_status"}
    if capability == "network.scan":
        return "system_control_extension", {"action": "wifi_scan"}
    if capability == "network.wifi":
        st = params.get("state", "")
        if st == "off":
            return "system_control_extension", {"action": "wifi_disconnect"}
    if capability == "bluetooth.power":
        st = params.get("state", "toggle")
        if st == "toggle":
            return "system_control", {"action": "bluetooth_toggle"}
        return "system_control", {"action": "bluetooth_set", "enabled": st == "on"}
    if capability in ("bluetooth.connected", "bluetooth.list"):
        return "system_control_extension", {"action": "bt_status"}
    if capability == "hardware.state":
        return "system_query", {"topic": "memory"}
    if capability == "system.state":
        return "system_query", {"topic": "os"}
    if capability == "system.uptime":
        return "system_query", {"topic": "uptime"}
    if capability == "process.list":
        return "system_control_extension", {"action": "process_list"}
    if capability == "package.state":
        return "manage_packages", {"action": "list_installed", "packages": [target]}
    if capability == "omarchy.dnd":
        state = params.get("state", "toggle")
        if state == "toggle":
            return "system_control", {"action": "dnd_toggle"}
        return "system_control", {"action": "dnd_set", "enabled": state == "on"}
    if capability == "omarchy.themes":
        return "omarchy_cli", {"command": "theme list"}
    if capability == "omarchy.theme":
        return "omarchy_cli", {"command": f"theme set {target}"}
    if capability == "screenshot.capture":
        return "system_control_extension", {"action": "screenshot_full"}
    if capability == "file.trash_list":
        return "file_operation", {"action": "trash_list", "path": "."}
    return None
