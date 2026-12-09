"""Resolve the Omarchy shell installation without changing the caller's environment."""
from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from pathlib import Path


def omarchy_environment(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if environ is None else environ)
    configured = env.get("OMARCHY_PATH")
    if configured and (Path(configured) / "shell/shell.qml").is_file():
        return env
    command = shutil.which("omarchy-shell", path=env.get("PATH", os.defpath))
    candidates = []
    if command:
        candidates.append(Path(command).resolve().parent.parent)
    candidates.extend((Path("/usr/share/omarchy"), Path.home() / ".local/share/omarchy"))
    for root in candidates:
        if (root / "shell/shell.qml").is_file() and (root / "bin/omarchy-shell").is_file():
            env["OMARCHY_PATH"] = str(root)
            break
    return env
