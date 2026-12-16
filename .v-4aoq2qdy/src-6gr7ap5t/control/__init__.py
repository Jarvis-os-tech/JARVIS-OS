"""JARVIS OS Control & Information Retrieval Core.

Provides desktop control, policy gating, execution, key translation,
system discovery, browser retrieval, and Gemini tool schemas.
"""
from __future__ import annotations

__version__ = "0.1.0"

from typing import Any

from .config import Config
from .discovery import TOPICS, lookup
from .framework_bridge import (
    FRAMEWORK_TOOLS_SCHEMA,
    FrameworkBridge,
    _framework_execute,
    _framework_list,
    _framework_schema,
)
from .keys import normalise_key, normalise_mods
from .tools import (
    TOOL_SCHEMAS,
    Denied,
    Executor,
    NeedsConfirmation,
    Policy,
    Result,
    tools_for,
)

omarchy_help = lookup
from .grounding import background_google_grounding, format_grounding_result
from .page_text import SelectionError, paste_text, read_selection
from .security import child_env, redact_text

GATE_TOOLS = [
    {
        "name": "confirm_last",
        "description": "Confirm the held action after the user verbally assented or confirmed. Accepts natural conversational assents, colloquial expressions, and multilingual confirmations (e.g., 'yes', 'go ahead', 'proceed', 'sure', 'sounds good', 'do it', 'haan kar do', 'kar do'). Pass the exact phrase heard.",
        "parameters": {
            "type": "object",
            "properties": {
                "heard_phrase": {
                    "type": "string",
                    "description": "The exact affirmation phrase spoken by the user (e.g. 'yes', 'go ahead', 'proceed', 'sounds good', 'kar do')."
                }
            },
            "required": ["heard_phrase"],
        }
    },
    {
        "name": "cancel_last",
        "description": "Cancel the held action waiting for confirmation because the user explicitly declined or cancelled.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        }
    }
]


def clean_schema(s: Any) -> Any:
    """Strip properties unsupported by Gemini's schema parser."""
    if not isinstance(s, dict):
        return s
    cleaned: dict[str, Any] = {}
    for k, v in s.items():
        if k in ("additionalProperties", "$schema"):
            continue
        if k == "enum" and isinstance(v, list):
            non_empty = [x for x in v if x != ""]
            cleaned[k] = non_empty if non_empty else ["none"]
        elif isinstance(v, dict):
            cleaned[k] = clean_schema(v)
        elif isinstance(v, list):
            cleaned[k] = [clean_schema(x) for x in v]
        else:
            cleaned[k] = v
    return cleaned


def to_gemini_tools(schemas: list[dict] | None = None) -> list[dict]:
    """Convert executor schemas to Gemini functionDeclarations."""
    fns = []
    for schema in schemas if schemas is not None else TOOL_SCHEMAS:
        fns.append({
            "name": schema["name"],
            "description": schema["description"],
            "parameters": clean_schema(schema["input_schema"]),
        })
    for tool in GATE_TOOLS:
        fns.append({
            "name": tool["name"],
            "description": tool["description"],
            "parameters": clean_schema(tool["parameters"]),
        })
    return [{"function_declarations": fns}]


__all__ = [
    "FRAMEWORK_TOOLS_SCHEMA",
    "GATE_TOOLS",
    "TOOL_SCHEMAS",
    "TOPICS",
    "Config",
    "Denied",
    "Executor",
    "FrameworkBridge",
    "NeedsConfirmation",
    "Policy",
    "Result",
    "SelectionError",
    "_framework_execute",
    "_framework_list",
    "_framework_schema",
    "background_google_grounding",
    "child_env",
    "clean_schema",
    "format_grounding_result",
    "normalise_key",
    "normalise_mods",
    "omarchy_help",
    "paste_text",
    "read_selection",
    "redact_text",
    "to_gemini_tools",
    "tools_for",
]
