import json
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import pytest

from widgets import backend, store


@pytest.fixture(autouse=True)
def private_session(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def test_workspace_persists_native_panels_without_a_running_shell():
    widget = backend.make_widget("workspace", "Project", {
        "revision": 2, "brief": "A brief",
        "files": [{"path": "/tmp/notes.md", "detail": "Notes"}],
        "tasks": [{"id": "review", "label": "Review", "done": True}],
    }, widget_id="project", presentation="canvas", expires_seconds=0)
    with patch("widgets.backend.subprocess.run", side_effect=AssertionError("unexpected IPC")):
        receipt = backend.shell_call("present", widget)
        assert receipt["persisted"] and receipt["mounted"] == 3
        status = backend.shell_call("status")
    assert [card["id"] for card in status["widgets"]] == ["project__brief", "project__files", "project__tasks"]
    assert status["widgets"][-1]["state"] == {"review": True}
    panels = json.loads(store.snapshot_path().read_text())["visible"]
    assert all(not card["floating"] and not card["expires_at"] for card in panels)
    assert all(card["revision"] == 2 for card in panels)


@pytest.mark.parametrize("kind", ["image", "pip"])
def test_local_image_survives_reload_and_removal_does_not_break_other_cards(tmp_path, kind):
    assets = store.runtime_dir() / "assets"
    assets.mkdir(mode=0o700)
    path = assets / "camera #1.jpg"
    path.touch()
    widget = backend.make_widget(kind, "Camera", {"path": str(path), "caption": "Frame"}, widget_id="frame")
    assert widget["data"]["source"] == path.as_uri()
    backend.shell_call("present", widget)
    backend.shell_call("present", backend.make_widget("text", "Notes", {"text": "Keep me"}, widget_id="note"))
    assert backend.shell_call("status")["mounted"] == 2
    path.unlink()
    assert [card["id"] for card in backend.shell_call("status")["widgets"]] == ["note"]
    widget["data"]["source"] = "https://example.invalid/frame.jpg"
    with pytest.raises(RuntimeError, match="local image"):
        backend.shell_call("present", widget)


def test_qr_compiles_to_private_png_without_plaintext_or_argv():
    with patch("widgets.backend.subprocess.run", side_effect=AssertionError("unexpected IPC")):
        widget = backend.make_widget("qr", "Scan", {"content": "sample QR payload"})
        assert widget["kind"] == "image"
        image = Path(unquote(urlsplit(widget["data"]["source"]).path))
        assert image.parent == store.runtime_dir() / "assets"
        assert image.stat().st_mode & 0o777 == 0o600
        assert image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        backend.shell_call("present", widget)
        assert backend.shell_call("status")["mounted"] == 1
        assert "sample QR payload" not in store.state_path().read_text()
        assert "sample QR payload" not in store.snapshot_path().read_text()
