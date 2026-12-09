"""The same widget sources must run as a package and as installed scripts."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("backend", "environment", "native_cards", "view_schema", "workspace")

CHECK_WIDGET_BINDINGS = """
import importlib
import sys

sys.path.insert(0, sys.argv[1])
prefix = sys.argv[2]
backend, environment, cards, schema, workspace = [
    importlib.import_module(prefix + name)
    for name in ("backend", "environment", "native_cards", "view_schema", "workspace")
]
assert backend.validate_view is cards.validate_view is workspace.validate_view is schema.validate_view
assert cards.KEY is schema.KEY
assert cards.number is schema.number
assert cards.string is workspace.string is schema.string
assert backend.native_view is workspace.view is cards.view
assert backend.objects is cards.objects
assert backend.line_chart is cards.line_chart
assert backend.compile_workspace is workspace.compile_workspace
assert backend.legacy_view is workspace.legacy_view
assert backend.omarchy_environment is environment.omarchy_environment
"""


def _installed_sources(directory):
    for name in MODULES:
        filename = f"{name}.py"
        shutil.copyfile(ROOT / "widgets" / filename, directory / filename)


@pytest.mark.parametrize("layout", ["package", "standalone"])
def test_widget_helpers_bind_the_same_public_exports(layout, tmp_path):
    if layout == "standalone":
        _installed_sources(tmp_path)
        path, prefix = tmp_path, ""
    else:
        path, prefix = ROOT, "widgets."
    result = subprocess.run(
        [sys.executable, "-I", "-c", CHECK_WIDGET_BINDINGS, str(path), prefix],
        cwd=tmp_path, capture_output=True, text=True, timeout=10, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_installed_backend_help_runs_as_a_direct_script(tmp_path):
    _installed_sources(tmp_path)
    result = subprocess.run(
        [sys.executable, "-E", "-s", str(tmp_path / "backend.py"), "--help"],
        cwd=tmp_path, capture_output=True, text=True, timeout=10, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "usage: backend.py" in result.stdout
    assert "show" in result.stdout
