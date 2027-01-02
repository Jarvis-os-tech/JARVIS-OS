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
from functools import cache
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
        if not isinstance(value, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
            return False
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            return False
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            return False
        return not any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)
    return False


@cache
def handlers():
    from . import (
        cap_admin,
        cap_apps,
        cap_browser,
        cap_desktop,
        cap_files,
        cap_host,
        cap_media,
        cap_network,
        cap_session,
        cap_window,
    )
    routes = {}
    for module in (cap_admin, cap_apps, cap_browser, cap_desktop, cap_files,
                   cap_host, cap_media, cap_network, cap_session, cap_window):
        for name in module.CAPABILITIES:
            if name in routes or name in HARD_DENY_VOICE:
                raise ValueError(f'Duplicate or restricted route: {name}')
            routes[name] = module
    return routes


def checked_request(capability, target='local', params=None):
    spec = ALL_CAPABILITIES.get(capability) if isinstance(capability, str) else None
    if spec is None or spec.hard_deny:
        raise ValueError('Unknown or restricted capability')
    if error := spec.validate(target, params):
        raise ValueError(error)
    if missing := spec.missing_tools():
        raise ValueError('Missing capability dependencies: ' + ', '.join(missing))
    return spec


_FALLBACK_READ_ONLY = frozenset({
    "audio.state", "audio.active", "battery.state", "display.brightness_state",
    "desktop.state", "desktop.displays", "desktop.workspaces", "system.uptime",
})

_QUERY_MAX_CHARS = 4000
_SUGGEST_SCORE_THRESHOLD = 3.0
_STOP_WORDS = frozenset({
    "a", "an", "the", "to", "for", "of", "in", "on", "is", "are", "was", "were",
    "be", "me", "my", "our", "your", "i", "we", "you", "it", "this", "that",
    "these", "those", "with", "from", "by", "at", "as", "and", "or", "but",
    "if", "can", "could", "would", "should", "will", "please", "kindly", "hey",
    "jarvis", "hi", "hello", "how", "what", "when", "where", "why", "who",
    "which", "do", "does", "did", "have", "has", "had", "about", "into", "some",
    "any",
})
_WEAK_WORDS = frozenset({
    "set", "get", "list", "show", "tell", "check", "find", "make", "give",
    "put", "run", "use", "switch", "toggle", "change", "turn", "start", "stop",
    "enable", "disable", "open", "close", "apply", "current", "active", "local",
    "system", "state", "status", "info",
})
_SYNONYM_GROUPS = (
    ("theme", "palette", "colorscheme", "appearance", "skin"),
    ("wallpaper", "background"),
    ("wifi", "wireless", "network", "wlan", "internet"),
    ("sound", "audio", "volume", "speaker"),
    ("mic", "microphone"),
    ("screen", "display", "monitor", "backlight", "brightness"),
    ("bt", "bluetooth"),
    ("workspace", "space"),
    ("shortcut", "keybinding", "hotkey", "binding"),
    ("app", "application", "program"),
    ("file", "folder", "directory"),
    ("notification", "notif", "alert", "dnd"),
    ("power", "shutdown", "poweroff", "reboot", "restart", "sleep", "suspend"),
    ("bar", "topbar", "panel", "waybar"),
    ("battery", "charge", "charging"),
    ("camera", "webcam"),
    ("screenshot", "capture"),
    ("dns", "nameserver", "resolver"),
)
_SYNONYMS: dict[str, frozenset[str]] = {
    word: frozenset(w for w in group if w != word)
    for group in _SYNONYM_GROUPS
    for word in group
}


def _light_stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith(("ses", "xes", "zes", "ches", "shes")):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def _tokenize_text(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def _capability_backend(spec: CapabilitySpec) -> str:
    module = handlers().get(spec.name)
    if module is not None:
        return module.__name__.rsplit(".", 1)[-1]
    if not spec.hard_deny:
        mapped = map_to_executor_call(spec.name, "local", dict.fromkeys(spec.params, 0))
        if mapped is not None:
            return mapped[0]
    return "unmapped"


def _capability_readonly(spec: CapabilitySpec) -> bool:
    module = handlers().get(spec.name)
    if module is not None:
        return spec.name in module.READ_ONLY
    return spec.name in _FALLBACK_READ_ONLY


def needs_review(capability):
    if not isinstance(capability, str):
        return True
    module = handlers().get(capability)
    if module is None:
        return capability not in _FALLBACK_READ_ONLY
    return (capability not in module.READ_ONLY
            or capability in {'window.vision', 'window.controls', 'window.ui', 'notification.history',
                              'system.errors', 'network.firewall', 'account.logins', 'security.login_history'})


def _mapping_status(spec, missing):
    if spec.hard_deny:
        return "restricted"
    if missing:
        return "missing_dependencies"
    return "executable" if map_to_executor_call(spec.name, "local", dict.fromkeys(spec.params, 0)) else "unmapped"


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

    @property
    def dependencies(self):
        module = handlers().get(self.name)
        return getattr(module, 'DEPENDENCIES', {}).get(self.name, self.tools)

    def missing_tools(self) -> list[str]:
        return [tool for tool in self.dependencies if not _tool_executable_exists(tool)]

    def available(self) -> bool:
        return _mapping_status(self, self.missing_tools()) == "executable"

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
        missing = self.missing_tools()
        status = _mapping_status(self, missing)
        return {
            "id": self.name,
            "domain": self.name.split(".", 1)[0] if "." in self.name else "core",
            "description": self.description,
            "risk": self.risk,
            "tier": self.tier,
            "routine": self.routine,
            "source": self.source,
            "tools": list(self.dependencies),
            "requires_confirmation": self.hard_deny or needs_review(self.name),
            "missing_tools": missing,
            "status": status,
            "available": status == "executable" if check_availability else None,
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
    statuses = {"restricted": 0, "missing_dependencies": 0, "unmapped": 0, "executable": 0}
    for name, spec in ALL_CAPABILITIES.items():
        dom = name.split(".", 1)[0] if "." in name else "core"
        domains[dom] = domains.get(dom, 0) + 1
        statuses[_mapping_status(spec, spec.missing_tools())] += 1
    return {
        "total": len(ALL_CAPABILITIES),
        "available": statuses["executable"],
        "catalogued": len(ALL_CAPABILITIES),
        **statuses,
        "tiers": {
            "autonomous": len(AUTONOMOUS_VOICE),
            "reviewed": len(REVIEWED_VOICE),
            "hard_deny": statuses["restricted"],
        },
        "domains": dict(sorted(domains.items())),
    }


@cache
def _suggestion_index() -> tuple[dict[str, Any], ...]:
    entries: list[dict[str, Any]] = []
    for name in sorted(ALL_CAPABILITIES):
        spec = ALL_CAPABILITIES[name]
        backend = _capability_backend(spec)
        readonly = _capability_readonly(spec)
        id_parts = _tokenize_text(name)
        desc_parts = _tokenize_text(spec.description)
        backend_parts = _tokenize_text(backend)
        param_parts = [tok for key in spec.params for tok in _tokenize_text(key)]
        entries.append({
            "spec": spec,
            "backend": backend,
            "readonly": readonly,
            "id_segments": frozenset(name.casefold().split(".")),
            "id_raw": frozenset(id_parts),
            "id_stem": frozenset(_light_stem(t) for t in id_parts),
            "param_raw": frozenset(param_parts),
            "param_stem": frozenset(_light_stem(t) for t in param_parts),
            "desc_raw": frozenset(desc_parts),
            "desc_stem": frozenset(_light_stem(t) for t in desc_parts),
            "backend_raw": frozenset(backend_parts),
            "backend_stem": frozenset(_light_stem(t) for t in backend_parts),
        })
    return tuple(entries)


def _token_field_score(
    token: str,
    stem: str,
    syns: frozenset[str],
    raw_terms: frozenset[str],
    stem_terms: frozenset[str],
    weights: tuple[float, float, float],
    *,
    allow_prefix: bool = False,
) -> float:
    exact_w, stem_w, syn_w = weights
    if token in raw_terms:
        return exact_w
    if stem in stem_terms:
        return stem_w
    if syns and (syns & raw_terms or syns & stem_terms):
        return syn_w
    if allow_prefix and len(token) >= 4 and any(
            w.startswith(token) or (len(w) >= 4 and token.startswith(w)) for w in raw_terms):
        return 2.5
    return 0.0


def suggest_capabilities(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Return top matching capabilities scored dynamically across the registry.

    Handles empty, non-string, and overly long queries safely without raising.
    """
    if not isinstance(query, str):
        return []
    clipped = query[:_QUERY_MAX_CHARS].strip()
    if not clipped:
        return []
    try:
        clamped_limit = 5 if isinstance(limit, bool) else max(1, min(int(limit), 20))
    except (TypeError, ValueError):
        clamped_limit = 5

    tokens: list[str] = []
    seen: set[str] = set()
    for tok in _tokenize_text(clipped):
        if tok in _STOP_WORDS or (len(tok) < 2 and not tok.isdigit()) or tok in seen:
            continue
        seen.add(tok)
        tokens.append(tok)
    if not tokens:
        return []

    scored: list[tuple[float, str, dict[str, Any]]] = []
    for entry in _suggestion_index():
        total = 0.0
        has_strong_hit = False
        for tok in tokens:
            stem = _light_stem(tok)
            syns = _SYNONYMS.get(tok, frozenset()) | _SYNONYMS.get(stem, frozenset())
            best = max(
                _token_field_score(tok, stem, syns, entry["id_raw"], entry["id_stem"], (6.0, 5.0, 3.5), allow_prefix=True),
                _token_field_score(tok, stem, syns, entry["param_raw"], entry["param_stem"], (3.0, 2.5, 1.5)),
                _token_field_score(tok, stem, syns, entry["desc_raw"], entry["desc_stem"], (2.0, 1.5, 1.0)),
                _token_field_score(tok, stem, syns, entry["backend_raw"], entry["backend_stem"], (1.5, 1.2, 0.75)),
            )
            if best <= 0.0:
                continue
            if tok in _WEAK_WORDS:
                total += best * 0.25
            else:
                total += best
                if tok in entry["id_segments"]:
                    total += 0.5
                has_strong_hit = True
        if has_strong_hit and total >= _SUGGEST_SCORE_THRESHOLD:
            spec: CapabilitySpec = entry["spec"]
            scored.append((
                total,
                spec.name,
                {
                    "id": spec.name,
                    "description": spec.description,
                    "tier": spec.tier,
                    "backend": entry["backend"],
                    "readonly": entry["readonly"],
                    "params": {k: dict(v) for k, v in spec.params.items()},
                    "score": round(total, 2),
                },
            ))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [row for _, _, row in scored[:clamped_limit]]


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
        if terms:
            corpus = f"{name} {spec.description} {spec.source}".casefold()
            if not all(t in corpus for t in terms):
                continue
        row = spec.to_dict()
        if not available_only or row["available"]:
            rows.append(row)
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
    spec = ALL_CAPABILITIES.get(capability)
    if spec is None or spec.hard_deny:
        return None
    if capability in handlers():
        return "capability_run", {"capability": capability, "target": target, "params": params}
    if capability == "audio.state":
        return "system_control", {"action": "volume_get"}
    if capability == "audio.active":
        return "system_query", {"topic": "audio"}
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
        return "system_control", {"action": "window_focus", "target": target}
    if capability == "window.close":
        return "system_control", {"action": "window_close", "target": target}
    if capability == "window.fullscreen":
        state = params.get("state")
        return "system_control", {"action": "window_fullscreen", "target": target, "enabled": state == "on" if state in ("on", "off") else None}
    if capability == "window.float":
        state = params.get("state")
        return "system_control", {"action": "window_toggle_float", "target": target, "enabled": state == "on" if state in ("on", "off") else None}
    if capability == "window.center":
        return "system_control", {"action": "window_center", "target": target}
    if capability == "window.minimize":
        return "system_control", {"action": "window_minimize", "target": target}
    if capability == "session.lock":
        return "system_power", {"action": "lock"}
    if capability in ("power.shutdown", "power.poweroff"):
        return "system_power", {"action": "shutdown"}
    if capability == "power.reboot":
        return "system_power", {"action": "restart"}
    if capability == "bluetooth.power":
        st = params.get("state", "toggle")
        if st == "toggle":
            return "system_control", {"action": "bluetooth_toggle"}
        return "system_control", {"action": "bluetooth_set", "enabled": st == "on"}
    if capability == "system.uptime":
        return "system_query", {"topic": "uptime"}
    return None
