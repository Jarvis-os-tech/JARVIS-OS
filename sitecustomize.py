"""Universal Import Aliasing Bootstrapper for JARVIS OS Modular Restructure.

Enables seamless transition between legacy package names and normalized pillars:
- core -> kernel
- voice_layer -> voice
- audio -> voice
- jarvis_control -> control
- jarvis_os_bridge -> control.bridge
- jarvis_memory -> memory
- orchestration -> harness
- departments -> department_agents
- widget_engine -> widgets
"""
import sys
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent

ALIASES = {
    "core": "kernel",
    "voice_layer": "voice",
    "audio": "voice",
    "jarvis_control": "control",
    "jarvis_os_bridge": "control.bridge",
    "jarvis_memory": "memory",
    "orchestration": "harness",
    "departments": "department_agents",
    "widget_engine": "widgets",
    "proactive": "kernel.proactive",
}


class AliasLoader(importlib.abc.Loader):
    def __init__(self, fullname, target_fullname):
        self.fullname = fullname
        self.target_fullname = target_fullname

    def create_module(self, spec):
        # Return None so _init_module_attrs mutates a throwaway module,
        # preserving target_mod.__spec__ (canonical name & real loader).
        return None

    def exec_module(self, module):
        mod = importlib.import_module(self.target_fullname)
        sys.modules[self.fullname] = mod
        parts = self.fullname.split(".")
        if len(parts) > 1:
            parent_name = ".".join(parts[:-1])
            if parent_name in sys.modules:
                setattr(sys.modules[parent_name], parts[-1], mod)


class UniversalAliasFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        parts = fullname.split(".")
        root_pkg = parts[0]

        # Only intercept known legacy alias roots; never intercept canonical
        # modules (including during importlib.reload()).
        if root_pkg not in ALIASES:
            return None

        root_dir = ROOT / root_pkg
        if (root_dir / "__init__.py").exists() or (ROOT / f"{root_pkg}.py").exists():
            return None

        # If a real non-alias package with this name is already loaded or
        # exists on sys.path, do not shadow it.
        if root_pkg in sys.modules and getattr(sys.modules[root_pkg], "__name__", None) == root_pkg:
            return None
        if len(parts) == 1:
            real_spec = importlib.machinery.PathFinder.find_spec(root_pkg, path)
            if real_spec is not None and real_spec.has_location:
                return None

        target_root = ALIASES[root_pkg]
        target_fullname = ".".join([target_root] + parts[1:])

        if target_fullname in sys.modules:
            target_mod = sys.modules[target_fullname]
            target_spec = getattr(target_mod, "__spec__", None)
            if target_spec is None:
                is_pkg = hasattr(target_mod, "__path__")
                spec = importlib.machinery.ModuleSpec(
                    fullname,
                    AliasLoader(fullname, target_fullname),
                    origin=getattr(target_mod, "__file__", None),
                    is_package=is_pkg,
                )
                if is_pkg:
                    spec.submodule_search_locations = list(target_mod.__path__)
                return spec
        else:
            target_spec = importlib.util.find_spec(target_fullname)

        if target_spec is None:
            return None

        is_pkg = target_spec.submodule_search_locations is not None
        spec = importlib.machinery.ModuleSpec(
            fullname,
            AliasLoader(fullname, target_fullname),
            origin=getattr(target_spec, "origin", None),
            is_package=is_pkg,
        )
        if is_pkg:
            spec.submodule_search_locations = list(target_spec.submodule_search_locations)
        return spec


if not any(isinstance(finder, UniversalAliasFinder) for finder in sys.meta_path):
    sys.meta_path.insert(0, UniversalAliasFinder())
