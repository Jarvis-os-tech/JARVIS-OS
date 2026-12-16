#!/usr/bin/env python3
"""Prepare only the widget additions over the active release; activation is explicit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]


def replace_once(body, old, new):
    if body.count(old) != 1:
        raise RuntimeError("Installed source differs at a widget integration point; no activation attempted")
    return body.replace(old, new, 1)


def _runtime_root() -> Path:
    if os.environ.get("JARVIS_INSTALL_HOME"):
        return Path(os.environ["JARVIS_INSTALL_HOME"]).resolve() / ".local/share/jarvis-runtime"
    if os.environ.get("XDG_DATA_HOME"):
        return Path(os.environ["XDG_DATA_HOME"]) / "jarvis-runtime"
    return Path.home() / ".local/share/jarvis-runtime"


def prepare(destination):
    runtime = _runtime_root()
    parent = (runtime / "current").resolve(strict=True)
    if not parent.is_relative_to(runtime / "releases"):
        raise RuntimeError("Active runtime is not a managed release")
    destination = Path(destination)
    target = Path(tempfile.mkdtemp(prefix="jarvis-widgets-release-", dir=destination))
    shutil.copytree(parent, target, symlinks=True, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    changed = []

    def write(relative, content):
        path = target / relative
        if path.is_symlink():
            raise RuntimeError("Refusing to write through a release symlink: " + relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists(): path.chmod(0o600)
        path.write_text(content)
        changed.append(relative)

    relative = "skills/skills.py"
    body = (target / relative).read_text()
    addition = "from skills.domains.widgets import WidgetsDomain, ADAPTERS as WIDGET_ADAPTERS, ADAPTER_COMMANDS as WIDGET_COMMANDS\n"
    if "from skills.domains.widgets import WidgetsDomain" not in body:
        body = replace_once(body, "from harness.tool_tiers import CORE_TOOLS", addition + "from harness.tool_tiers import CORE_TOOLS")
    class_matches = list(re.finditer(r"^(class DesktopSkills\([^)\n]+)\):", body, re.MULTILINE))
    if len(class_matches) != 1:
        raise RuntimeError("Installed source differs at a widget integration point; no activation attempted")
    if "WidgetsDomain" not in class_matches[0].group(1):
        m = class_matches[0]
        body = body[:m.end(1)] + ", WidgetsDomain" + body[m.end(1):]
    if "**WIDGET_ADAPTERS" not in body:
        body = replace_once(body, "        **API_ANYTHING_ADAPTERS,", "        **API_ANYTHING_ADAPTERS,\n        **WIDGET_ADAPTERS,")
    if "**WIDGET_COMMANDS" not in body:
        body = replace_once(body, "        **API_ANYTHING_COMMANDS,", "        **API_ANYTHING_COMMANDS,\n        **WIDGET_COMMANDS,")
    # Copy only the two edited input handlers, not unrelated working-tree changes.
    local = (SOURCE / relative).read_text()
    for name, next_name in (("_adapter_open_input_bar", "_adapter_close_input_bar"),
                            ("_adapter_close_input_bar", None)):
        start = "    async def " + name + "(self):"
        source_start, target_start = local.index(start), body.index(start)
        if next_name:
            source_end = local.index("    async def " + next_name, source_start + 1)
            target_end = body.index("    async def " + next_name, target_start + 1)
        else:
            source_end = local.find("\n    async def ", source_start + len(start))
            target_end = body.find("\n    async def ", target_start + len(start))
            if source_end < 0 or target_end < 0:
                raise RuntimeError("Input handler boundary not found")
        body = body[:target_start] + local[source_start:source_end] + body[target_end:]
    write(relative, body)
    relative = "harness/tool_tiers.py"
    body = (target / relative).read_text()
    if not all(tool in body for tool in ("'show_widget'", "'manage_canvas'", "'manage_widget'", "'widget_schema'")):
        body = replace_once(body, "'cancel_task', 'open_input_bar', 'close_input_bar',",
                            "'cancel_task', 'open_input_bar', 'close_input_bar', 'show_widget', 'manage_canvas', 'manage_widget', 'widget_schema',")
        write(relative, body)
    cli_path = target / "bin/jarvis"
    if cli_path.is_symlink():
        resolved_cli = cli_path.resolve(strict=True)
        if not resolved_cli.is_relative_to(target) or resolved_cli.is_symlink():
            raise RuntimeError("Refusing to write through unsafe release symlink: bin/jarvis")
        relative = str(resolved_cli.relative_to(target))
    else:
        relative = "bin/jarvis"
    body = (target / relative).read_text()
    if "  jarvis widgets [cmd]" not in body or not re.search(r"^\s*widgets\)", body, re.MULTILINE):
        body = replace_once(body, "  jarvis control [cmd]", "  jarvis widgets [cmd] Canvas, QR, PiP and input widgets in the existing shell\n  jarvis control [cmd]")
        body = replace_once(body, 'case "$cmd" in', 'case "$cmd" in\n    widgets)\n        shift || true\n        exec "${SCRIPT_DIR}/bin/widgets" "$@"\n        ;;')
        write(relative, body)
        (target / relative).chmod(0o755)
    for relative in (
        "skills/domains/widgets.py", "skill_manifests/widgets.json", "bin/widgets",
        "widgets/backend.py", "widgets/environment.py", "widgets/native_cards.py", "widgets/three_compiler.py",
        "widgets/view_schema.py", "widgets/workspace.py",
    ):
        write(relative, (SOURCE / relative).read_text())
    (target / "bin/widgets").chmod(0o755)
    env = dict(os.environ, PYTHONPATH=str(target), PYTHONDONTWRITEBYTECODE="1")
    check = (
        "from pathlib import Path; from skills.skills import DesktopSkills; "
        "from harness.tool_tiers import CORE_TOOLS; "
        "from widgets.backend import make_widget; "
        "from widgets.three_compiler import compile_3d; "
        "assert make_widget('workspace', 'Check', {'brief':'Ready'})['data']['panels']; "
        "r=DesktopSkills.__new__(DesktopSkills); r.manifest_dirs=[Path('skill_manifests')]; "
        "s=r._load_manifests(); assert {'show_widget','manage_canvas','manage_widget'}<=set(s); "
        "assert {'show_widget','manage_canvas'}<=CORE_TOOLS; print('Widget adapters validated')"
    )
    python_candidates = (
        target / ".venv/bin/python",
        runtime / "venv/bin/python",
        Path(sys.executable),
    )
    python_bin = next((candidate for candidate in python_candidates if candidate.exists()), Path(sys.executable))
    subprocess.run([str(python_bin), "-c", check], cwd=target, env=env,
                   timeout=30, check=True)
    metadata = json.loads((target / "release.json").read_text())
    metadata["widget_extension"] = {"parent": str(parent), "created_at": datetime.now(UTC).isoformat(),
                                    "sha256": {name: hashlib.sha256((target / name).read_bytes()).hexdigest() for name in changed}}
    write("release.json", json.dumps(metadata, indent=2) + "\n")
    return target, parent


def activate(staged):
    staged = Path(staged).resolve(strict=True)
    metadata = json.loads((staged / "release.json").read_text())
    extension = metadata["widget_extension"]
    runtime = _runtime_root()
    parent = Path(extension["parent"])
    if (runtime / "current").resolve() != parent:
        raise RuntimeError("Active release changed; prepare again")
    for name, digest in extension["sha256"].items():
        if hashlib.sha256((staged / name).read_bytes()).hexdigest() != digest:
            raise RuntimeError("Staged file changed: " + name)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-existing-shell-widgets"
    sys.path.insert(0, str(SOURCE))
    from harness.release_manager import ReleaseManager
    manager = ReleaseManager(root_dir=runtime)
    # No data migration is involved; retain all prior releases and use the
    # manager's atomic pointers and automatic service-health rollback.
    target = manager.install_prepared_release(staged, name, expected_current=parent,
                                             timeout=20, expected_hashes=extension["sha256"])
    print(json.dumps({"activated": str(target), "previous": str(parent)}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", type=Path, help="Writable directory for a checked staging copy")
    parser.add_argument("--activate", type=Path, help="Explicitly activate a previously prepared staging copy")
    args = parser.parse_args()
    if args.prepare:
        target, parent = prepare(args.prepare)
        print(json.dumps({"prepared": str(target), "parent": str(parent)}))
    elif args.activate:
        activate(args.activate)
    else:
        parser.error("Choose --prepare or --activate")


if __name__ == "__main__": main()
