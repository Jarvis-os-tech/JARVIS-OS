"""
Base tool classes and registration mechanism.
"""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar, get_type_hints

T = TypeVar("T", bound="Tool")

_registry: dict[str, ToolSpec] = {}
_capabilities: set[str] = set()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    handler: Callable[..., Any]
    params: dict[str, Any]  # JSON Schema for parameters
    capabilities: frozenset[str] = field(default_factory=frozenset)
    module: str = ""


class Tool(ABC):
    """Base class for tools. Subclasses auto-register on import."""

    name: str
    description: str
    capabilities: frozenset[str] = frozenset()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.__name__ != "Tool" and hasattr(cls, "name"):
            spec = ToolSpec(
                name=cls.name,
                description=cls.description or "",
                handler=cls.execute,
                params=cls._build_params_schema(),
                capabilities=cls.capabilities,
                module=cls.__module__,
            )
            _registry[cls.name] = spec
            _capabilities.update(cls.capabilities)

    @classmethod
    def _build_params_schema(cls) -> dict[str, Any]:
        sig = inspect.signature(cls.execute)
        hints = get_type_hints(cls.execute)
        properties = {}
        required = []

        for param_name, param in sig.parameters.items():
            if param_name in ("self", "cls", "context"):
                continue
            param_type = hints.get(param_name, Any)
            properties[param_name] = _type_to_json_schema(param_type)
            if param.default is inspect.Parameter.empty:
                required.append(param_name)

        return {"type": "object", "properties": properties, "required": required}

    @abstractmethod
    async def execute(self, **kwargs) -> Any:
        pass


def tool(
    name: str,
    description: str = "",
    capabilities: frozenset[str] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator to register a standalone async function as a tool."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(fn)
        hints = get_type_hints(fn)
        properties = {}
        required = []

        for param_name, param in sig.parameters.items():
            if param_name in ("context",):
                continue
            param_type = hints.get(param_name, Any)
            properties[param_name] = _type_to_json_schema(param_type)
            if param.default is inspect.Parameter.empty:
                required.append(param_name)

        spec = ToolSpec(
            name=name,
            description=description,
            handler=fn,
            params={"type": "object", "properties": properties, "required": required},
            capabilities=capabilities or frozenset(),
            module=fn.__module__,
        )
        _registry[name] = spec
        if capabilities:
            _capabilities.update(capabilities)
        return fn

    return decorator


def requires_capability(cap: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator to declare a required capability for a tool."""
    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        existing: frozenset[str] = getattr(fn, "_required_capabilities", frozenset())
        setattr(fn, "_required_capabilities", existing | {cap})  # noqa: B010 -- dynamic metadata is not declared by Callable
        return fn

    return decorator


def _type_to_json_schema(t: Any) -> dict[str, Any]:
    origin = getattr(t, "__origin__", None)
    args = getattr(t, "__args__", ())

    if t is str:
        return {"type": "string"}
    if t is int:
        return {"type": "integer"}
    if t is float:
        return {"type": "number"}
    if t is bool:
        return {"type": "boolean"}
    if t is list or origin is list:
        return {"type": "array", "items": _type_to_json_schema(args[0]) if args else {}}
    if t is dict or origin is dict:
        return {"type": "object"}
    if origin in (list, tuple):
        return {"type": "array", "items": _type_to_json_schema(args[0]) if args else {}}
    if hasattr(t, "__annotations__"):  # dataclass/pydantic
        return {"type": "object"}

    return {"type": "string"}


def get_registry() -> dict[str, ToolSpec]:
    return dict(_registry)


def get_capabilities() -> set[str]:
    return set(_capabilities)


def clear_registry() -> None:
    _registry.clear()
    _capabilities.clear()