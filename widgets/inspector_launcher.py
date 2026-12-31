"""Action dispatcher for 3D widget interactions."""
from __future__ import annotations

import os
import shutil
import webbrowser
from pathlib import Path


def _allowed_model_dir() -> Path:
    return (
        Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".local/state")
        / "jarvis"
        / "widgets"
        / "3d"
    ).resolve()


def _validate_model_path(raw_path: str) -> tuple[Path | None, str | None]:
    if not raw_path:
        return None, "Model file not found"
    allowed_dir = _allowed_model_dir()
    candidate = Path(raw_path)
    if candidate.is_symlink():
        return None, "Model file must not be a symlink"
    try:
        resolved = candidate.resolve()
    except OSError:
        return None, "Model file not found"
    if not resolved.is_relative_to(allowed_dir):
        return None, "Model file is outside the allowed directory"
    if resolved.suffix.lower() != ".glb":
        return None, "Model file must be a .glb file"
    for part in candidate.parents:
        if part == allowed_dir:
            break
        if part.is_symlink():
            return None, "Model file must not be a symlink"
    if not resolved.is_file():
        return None, "Model file not found"
    return resolved, None


def handle_widget_action(action_str: str) -> dict:
    """Handle widget action string (e.g. export_glb:<path>, inspect_3d:<path>)."""
    if action_str.startswith("export_glb:"):
        source, error = _validate_model_path(action_str.split(":", 1)[1])
        if error:
            return {"ok": False, "error": error}
        downloads = Path.home() / "Downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        dest = downloads / source.name
        shutil.copy2(source, dest)
        return {"ok": True, "exported_path": str(dest)}

    if action_str.startswith("inspect_3d:"):
        model_path, error = _validate_model_path(action_str.split(":", 1)[1])
        if error:
            return {"ok": False, "error": error}
        viewer_html = (Path(__file__).parent / "inspector" / "viewer.html").resolve()
        file_url = f"{viewer_html.as_uri()}?model={model_path.as_uri()}"
        webbrowser.open(file_url)
        return {"ok": True, "url": file_url}

    return {"ok": False, "error": f"Unknown action: {action_str}"}
