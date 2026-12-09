"""Skill loader import-order and compatibility bindings, without starting skills."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

SCRIPT = """
import builtins
import importlib
import sys
from types import ModuleType

sys.path.insert(0, sys.argv[1])
legacy = sys.argv[2] == "legacy"
trace = []
original_import = builtins.__import__
package_bindings = {
    ("memory.config", ("MemoryConfig",)),
    ("skills.input_bar", ("TestBar",)),
    ("skills", ("system_control",)),
}
legacy_bindings = {
    ("config", ("MemoryConfig",)),
    ("test_bar", ("TestBar",)),
    ("system_control", ()),
}
connector_bindings = {
    ("connectors", ("google_workspace",)),
    ("connectors", ("github",)),
    ("connectors", ("internet_search",)),
    ("connectors", ("credentials",)),
}

def observe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if globals and globals.get("__name__") == "skills.skills":
        key = name, tuple(fromlist or ())
        if key in package_bindings | legacy_bindings | connector_bindings:
            trace.append(key)
        if legacy and key in package_bindings:
            raise ImportError("simulate legacy dependency layout")
    return original_import(name, globals, locals, fromlist, level)

if legacy:
    legacy_config = ModuleType("config")
    legacy_config.MemoryConfig = type("MemoryConfig", (), {})
    sys.modules["config"] = legacy_config
    legacy_bar = ModuleType("test_bar")
    legacy_bar.TestBar = type("TestBar", (), {})
    sys.modules["test_bar"] = legacy_bar

builtins.__import__ = observe_import
try:
    skills = importlib.import_module("skills.skills")
finally:
    builtins.__import__ = original_import

assert skills.google_workspace is importlib.import_module("connectors.google_workspace")
assert skills.github is importlib.import_module("connectors.github")
assert skills.system_control is importlib.import_module("skills.system_control")
assert trace[:4] == [
    ("connectors", ("google_workspace",)), ("connectors", ("github",)),
    ("connectors", ("internet_search",)), ("connectors", ("credentials",)),
]
if legacy:
    assert skills.MemoryConfig is legacy_config.MemoryConfig
    assert skills.TestBar is legacy_bar.TestBar
    assert skills.system_control is sys.modules["system_control"]
    assert trace[4:] == [
        ("memory.config", ("MemoryConfig",)), ("config", ("MemoryConfig",)),
        ("skills.input_bar", ("TestBar",)), ("test_bar", ("TestBar",)),
        ("skills", ("system_control",)), ("system_control", ()),
    ]
else:
    assert skills.MemoryConfig is importlib.import_module("memory.config").MemoryConfig
    assert skills.TestBar is importlib.import_module("skills.input_bar").TestBar
    assert trace[4:] == [
        ("memory.config", ("MemoryConfig",)), ("skills.input_bar", ("TestBar",)),
        ("skills", ("system_control",)),
    ]
"""


@pytest.mark.parametrize("layout", ["package", "legacy"])
def test_skill_loader_keeps_compatibility_bindings_and_import_order(layout, tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-c", SCRIPT, str(ROOT), layout],
        cwd=tmp_path,
        env={"HOME": str(tmp_path), "PATH": os.defpath, "LANG": "C.UTF-8"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
