"""One-shot OpenAI planner for `omarchy-voice say`.

The daemon itself is speech-to-speech over the Realtime API. This module is
the typed equivalent: the same tools, the same policy gate, no microphone.
It talks to Chat Completions over HTTPS so a command can be tried without
opening a websocket.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field

import httpx

from kernel.awareness import prompt_context, read_snapshot
from kernel.workspace_observer import current_workspace

from . import budget, capabilities
from .config import Config
from .nlu import NLUEngine, workspace_action
from .persona import PERSONA
from .tools import TOOL_SCHEMAS, Executor, model_terminal_output, tools_for

_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "nim": "https://integrate.api.nvidia.com/v1",
}


@dataclass
class Turn:
    """One request and everything that came of it."""
    text: str
    reply: str = ""
    actions: list[str] = field(default_factory=list)
    error: str = ""
    elapsed: float = 0.0
    tokens: dict = field(default_factory=dict)


def to_chat_tools(schemas: list[dict] | None = None) -> list[dict]:
    converted = []
    for schema in schemas if schemas is not None else TOOL_SCHEMAS:
        converted.append({
            "type": "function",
            "function": {
                "name": schema["name"],
                "description": schema["description"],
                "parameters": schema["input_schema"],
            },
        })
    return converted


def _system_prompt(config=None) -> str:
    from .tasks import ROUTING
    from .vision import ROUTING as VISION_ROUTING
    return "\n\n".join([
        PERSONA,
        ROUTING if config is not None and config.tasks_enabled else "",
        VISION_ROUTING if config is not None and config.vision_enabled else "",
        capabilities.manifest(),
        prompt_context(),
    ])


def _local_action(text: str):
    """Only complete, unambiguous typed requests can skip the provider."""
    from .command_values import parse_control_command

    request = text.strip()
    launch = re.fullmatch(r'(?i:(?:please )?(?:open|launch) (?:a |the )?(terminal|editor|browser|file manager))[.!]?', request)
    if launch:
        app = launch[1].lower()
        if app == 'file manager':
            return 'launch_app', {'app': 'file manager'}
        return 'omarchy_cli', {'command': 'launch ' + app}
    # The colon is an explicit boundary. Never reinterpret general prose as shell input.
    terminal = re.fullmatch(
        r'(?i:(?:please )?run (?:in (?:the )?terminal|(?:this |the )?terminal command):)[ \t]*(.+)',
        request,
    )
    if terminal:
        return 'run_in_terminal', {'command': terminal[1]}
    simple = re.fullmatch(r'(?i:(?:please )?run )(pwd|date|uptime|whoami|ls|git status)(?i: in (?:the )?terminal)[.!]?', request)
    if simple:
        return 'run_in_terminal', {'command': simple[1]}
    literal = re.fullmatch(r'''(?i:(?:please )?type )(["'])(.+)\1''', request)
    if literal and literal[1] not in literal[2] and literal[2].isprintable():
        return 'type_text', {'text': literal[2]}
    from .nlu import NLUEngine
    power = NLUEngine.resolve_local_command(request)
    if power and power[0] in {'shutdown_system', 'restart_system', 'lock_screen'}:
        return power
    parsed = parse_control_command(request)
    if parsed is not None:
        return parsed
    # Direct imperative PC controls (never intercept open questions like "What is the volume?")
    if (not request.endswith('?')
            and not re.match(r'(?i)^(?:what|why|how|when|where|who|explain)\b', request)
            and re.fullmatch(r'(?i)(?:please\s+)?(?:(?:turn\s+(?:the\s+)?)?(?:volume|brightness)\s+(?:up|down)(?:\s+(?:by\s+)?\d{1,2}\s*%?)?|(?:increase|raise|decrease|lower|reduce)\s+(?:the\s+)?(?:volume|brightness)(?:\s+by\s+\d{1,2}\s*%?)?|(?:un)?mute\s+(?:the\s+)?(?:audio|sound|volume|speaker|output)|(?:center|float|fullscreen)\s+(?:the\s+)?(?:active\s+)?window|list\s+(?:windows|monitors|displays|workspaces|audio\s+(?:sinks|sources|devices)|processes)|(?:search|find)\s+(?:for\s+)?package\s+[a-z0-9@._+-]{1,64}|(?:read|ocr)\s+(?:the\s+)?screen|(?:battery|bluetooth|bt|wifi|network|memory|disk|uptime|os|temperature|audio|media|night\s*light|dnd)\s+status)[.!]?', request)):
        resolved = NLUEngine.resolve_local_command(request)
        if resolved is not None:
            return resolved
    return None


class PlannerUnavailable(RuntimeError):
    """Something the one-shot planner needs is missing."""


class Planner:
    def __init__(self, config: Config, executor: Executor):
        self.config = config
        self.executor = executor

    def think(self, text: str) -> Turn:
        turn = Turn(text=text)
        started = time.monotonic()
        try:
            turn.reply = self._loop(text, turn)
        except PlannerUnavailable as exc:
            turn.error = str(exc)
            turn.reply = ("My planner isn't configured yet." if "is not set" in turn.error
                          else "The planner is unavailable. Check the action status before retrying."
                          if turn.actions else "The planner is unavailable right now.")
        except Exception as exc:  # noqa: BLE001 - keep one bad turn from killing voice control
            turn.error = f"{type(exc).__name__}: {exc}"
            turn.reply = "Something went wrong with that."
        turn.elapsed = time.monotonic() - started
        return turn

    def _loop(self, text: str, turn: Turn) -> str:
        action = _local_action(text)
        if action is not None:
            name, args = action
            allowed, reason = NLUEngine.validate_tool_intent(name, args, text)
            if not allowed:
                turn.error = reason
                return reason
            outcome = self.executor.call(name, args)
            turn.actions.append(self.executor.describe(name, args))
            if not outcome.ok and not self.executor.pending:
                turn.error = outcome.output
            if outcome.ok and name in {'type_text', 'run_in_terminal'} and not self.config.dry_run:
                receipt = json.loads(outcome.output)
                return receipt['message']
            return outcome.output

        if self.config.provider == "gemini":
            api_key_env = self.config.gemini_api_key_env
            base_url = self.config.gemini_base_url.rstrip("/")
            model = self.config.gemini_planner_model
            max_turns = self.config.gemini_max_turns
            label = "Gemini"
        elif self.config.provider in ("openai", "nim"):
            nim = self.config.provider == "nim"
            api_key_env = "NVIDIA_NIM_API_KEY" if nim else self.config.api_key_env
            base_url = (self.config.base_url or _BASE_URLS[self.config.provider]).rstrip("/")
            model = self.config.planner_model
            max_turns = self.config.max_turns
            label = "NIM" if nim else "OpenAI"
        else:
            raise PlannerUnavailable("Unknown planner provider.")
        if base_url != _BASE_URLS[self.config.provider]:
            raise PlannerUnavailable("Unverified planner endpoint.")

        key = os.environ.get(api_key_env, "")
        if not key:
            raise PlannerUnavailable(
                f"{api_key_env} is not set — "
                "put it in ~/.config/omarchy-voice/env")

        messages: list[dict] = [
            {"role": "system", "content": _system_prompt(self.config)},
            {"role": "user", "content": text},
        ]
        tools = to_chat_tools(tools_for(self.config))
        reply = ""
        url = f"{base_url}/chat/completions"
        terminal_snapshot = None

        for _ in range(max_turns):
            # The provider receives the entire history, including any earlier tool results.
            if terminal_snapshot is not None and (not terminal_snapshot or current_workspace() != terminal_snapshot):
                return "Terminal access changed. Please request a fresh read."
            data = _chat(messages, tools, model, url, key, label)
            usage = data.get("usage") or {}
            if usage:
                turn.tokens = {
                    "in": usage.get("prompt_tokens", 0),
                    "out": usage.get("completion_tokens", 0),
                }
            choices = data.get("choices")
            if not choices or not choices[0].get("message"):
                raise PlannerUnavailable(f"{label} returned no answer.")
            message = choices[0]["message"]
            said = (message.get("content") or "").strip()
            if said:
                reply = said
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                if not said:
                    raise PlannerUnavailable(f"{label} returned an empty reply.")
                return said

            messages.append({
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": tool_calls,
            })
            for call in tool_calls:
                fn = call.get("function") or {}
                name = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError as exc:
                    outcome_text = f"ERROR: could not parse arguments: {exc}"
                else:
                    if not isinstance(args, dict):
                        return "Tool arguments must be an object."
                    if (workspace_action(name, args) is not None or name in {'start_task', 'type_text'}
                            or name == 'execute_domain_tool' and args.get('tool_name') == 'type_text'):
                        allowed, reason = NLUEngine.validate_tool_intent(name, args, text)
                        if not allowed:
                            return reason
                    if name == 'read_terminal':
                        if terminal_snapshot is None:
                            terminal_snapshot = read_snapshot('workspace')
                        outcome = model_terminal_output(args)
                    else:
                        outcome = self.executor.call(name, args)
                    turn.actions.append(self.executor.describe(name, args))
                    outcome_text = outcome.as_tool_result()
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "content": outcome_text,
                })
            if self.executor.pending:
                return reply or "That needs confirmation."

        return reply or "Ran out of steps on that one."


def _chat(
    messages: list[dict],
    tools: list[dict],
    model: str,
    url: str,
    key: str,
    label: str,
) -> dict:
    body = json.dumps({
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
    }, ensure_ascii=False, separators=(",", ":")).encode()
    try:
        budget.reserve(label.lower(), model)
    except PermissionError as exc:
        raise PlannerUnavailable(str(exc)) from None
    try:
        response = httpx.post(url, content=body, timeout=20, follow_redirects=False,
                              headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    except (httpx.TimeoutException, TimeoutError):
        raise PlannerUnavailable(f"{label} timed out waiting for a reply.") from None
    except httpx.RequestError:
        raise PlannerUnavailable(f"Could not reach {label}.") from None
    if not response.is_success:
        raise PlannerUnavailable(f"{label} HTTP {response.status_code}.")
    return response.json()

