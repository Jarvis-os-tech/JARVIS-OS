"""
Tool dispatcher with dynamic plugin discovery and capability gating.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import logging
import os
import stat
import sys
from copy import deepcopy
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .base import ToolSpec, clear_registry, get_capabilities, get_registry

log = logging.getLogger(__name__)


class Dispatcher:
    """
    Discovers, loads, and executes tools.
    - Scans plugin directories for modules
    - Auto-registers tools via @tool decorator or Tool subclasses
    - Gates execution on declared capabilities
    """

    def __init__(
        self,
        plugin_dirs: list[Path | str] | None = None,
        allowed_capabilities: set[str] | None = None,
    ):
        self.plugin_dirs = [Path(d).expanduser().resolve() for d in (plugin_dirs or [])]
        self.allowed_capabilities = allowed_capabilities or set()
        self._loaded_modules: set[str] = set()
        self._context: dict[str, Any] = {}

    def discover(self) -> dict[str, ToolSpec]:
        """Scan plugin directories and import modules to trigger registration."""
        clear_registry()
        self._loaded_modules.clear()

        for plugin_dir in self.plugin_dirs:
            if not plugin_dir.exists():
                log.warning("Plugin directory does not exist: %s", plugin_dir)
                continue

            self._load_from_directory(plugin_dir)

        return get_registry()

    def _load_from_directory(self, directory: Path) -> None:
        for py_file in directory.rglob("*.py"):
            if py_file.name.startswith("_") or py_file.is_symlink():
                continue
            resolved = py_file.resolve()
            if not resolved.is_relative_to(directory):
                continue
            trusted = True
            for candidate in (resolved, *resolved.parents):
                if candidate == directory.parent:
                    break
                metadata = candidate.stat()
                if (
                    metadata.st_uid not in (0, os.getuid())
                    or metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
                ):
                    trusted = False
                    break
            if not trusted or not stat.S_ISREG(resolved.stat().st_mode):
                log.warning("Skipping untrusted plugin: %s", py_file)
                continue
            module_name = self._path_to_module_name(resolved, directory)
            if module_name in self._loaded_modules:
                continue
            try:
                spec = importlib.util.spec_from_file_location(module_name, resolved)
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    sys.modules[module_name] = module
                    spec.loader.exec_module(module)
                    self._loaded_modules.add(module_name)
                    log.debug("Loaded plugin module: %s", module_name)
            except Exception as e:  # noqa: BLE001 - plugin loading isolates any broken module.
                log.error("Failed to load plugin %s: %s", py_file, e)

    def _path_to_module_name(self, path: Path, root: Path) -> str:
        rel = path.relative_to(root).with_suffix("")
        namespace = hashlib.sha256(os.fspath(root).encode()).hexdigest()[:12]
        return f"jarvis_plugins._{namespace}.{rel.as_posix().replace('/', '.')}"

    def list_tools(self) -> list[ToolSpec]:
        return list(get_registry().values())

    def get_tool(self, name: str) -> ToolSpec | None:
        return get_registry().get(name)

    def can_execute(self, tool_name: str) -> tuple[bool, str]:
        """Check if tool can run given allowed capabilities."""
        spec = get_registry().get(tool_name)
        if not spec:
            return False, f"Tool '{tool_name}' not found"
        missing = spec.capabilities - self.allowed_capabilities
        if missing:
            return False, f"Missing capabilities: {', '.join(sorted(missing))}"
        return True, ""

    async def execute(self, tool_name: str, **kwargs) -> Any:
        """Execute a tool by name with capability check."""
        ok, reason = self.can_execute(tool_name)
        if not ok:
            raise PermissionError(reason)

        spec = get_registry()[tool_name]
        log.info("Executing tool: %s", tool_name)

        # Inject a read-only snapshot so plugins cannot mutate dispatcher state.
        import inspect
        sig = inspect.signature(spec.handler)
        if "context" in sig.parameters:
            kwargs["context"] = MappingProxyType(deepcopy(self._context))
        return await spec.handler(**kwargs)

    def grant_capability(self, cap: str) -> None:
        self.allowed_capabilities.add(cap)

    def revoke_capability(self, cap: str) -> None:
        self.allowed_capabilities.discard(cap)

    def set_context(self, key: str, value: Any) -> None:
        self._context[key] = value

    def get_context(self, key: str, default: Any = None) -> Any:
        return self._context.get(key, default)

    def available_capabilities(self) -> set[str]:
        return get_capabilities()


async def create_dispatcher(
    plugin_dirs: list[Path | str] | None = None,
    allowed_capabilities: set[str] | None = None,
) -> Dispatcher:
    """Factory to create and discover plugins in one call."""
    dispatcher = Dispatcher(plugin_dirs, allowed_capabilities)
    dispatcher.discover()
    return dispatcher