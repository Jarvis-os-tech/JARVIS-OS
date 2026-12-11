"""
Tool dispatcher with dynamic plugin discovery and capability gating.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import sys
from pathlib import Path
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

        for plugin_dir in self.plugin_dirs:
            if not plugin_dir.exists():
                log.warning("Plugin directory does not exist: %s", plugin_dir)
                continue

            self._load_from_directory(plugin_dir)

        return get_registry()

    def _load_from_directory(self, directory: Path) -> None:
        for py_file in directory.rglob("*.py"):
            if py_file.name.startswith("_"):
                continue
            module_name = self._path_to_module_name(py_file, directory)
            if module_name in self._loaded_modules:
                continue
            try:
                spec = importlib.util.spec_from_file_location(module_name, py_file)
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
        return f"jarvis_plugins.{rel.as_posix().replace('/', '.')}"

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

        # Inject context if handler accepts it
        import inspect
        sig = inspect.signature(spec.handler)
        if "context" in sig.parameters:
            kwargs["context"] = self._context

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