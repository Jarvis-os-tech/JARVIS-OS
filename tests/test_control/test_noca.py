import json
import struct
import zlib
from unittest.mock import Mock

import pytest

from control import noca


def png(width=12, height=9):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress((b"\x00" + b"\x00" * width * 3) * height)) + chunk(b"IEND", b""))


class FakeClient:
    def __init__(self):
        self.click = Mock()

    def observe(self):
        return "state_test", png()


def setup(monkeypatch, tmp_path, epoch=8):
    monkeypatch.setattr(noca, "_runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(noca.sys, "stdin", Mock(isatty=lambda: True, readline=Mock(return_value="y")))
    monkeypatch.setattr(noca.sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(noca.guardian, "check_action", Mock(return_value=epoch))
    client = FakeClient()
    monkeypatch.setattr(noca, "Client", lambda: client)
    result = noca.observe()
    return client, result


def test_observe_keeps_png_private_and_reports_only_path_and_id(monkeypatch, tmp_path):
    _, result = setup(monkeypatch, tmp_path)
    assert result["state_id"] == "state_test"
    assert result["path"] == str(tmp_path / "latest.png")
    assert (tmp_path / "latest.png").read_bytes() == png()
    assert (tmp_path / "latest.png").stat().st_mode & 0o777 == 0o600
    assert "epoch" not in result


def test_denial_preserves_state_but_never_dispatches(monkeypatch, tmp_path):
    client, result = setup(monkeypatch, tmp_path)
    noca.sys.stdin.readline.return_value = "no"
    with pytest.raises(RuntimeError, match="denied"):
        noca.click(result["state_id"], 1, 2)
    client.click.assert_not_called()
    assert json.loads((tmp_path / "latest.json").read_text())["state_id"] == "state_test"


def test_expired_state_does_not_prompt_or_dispatch(monkeypatch, tmp_path):
    client, result = setup(monkeypatch, tmp_path)
    path = tmp_path / "latest.json"
    state = json.loads(path.read_text())
    state["timestamp"] -= noca.MAX_AGE + 1
    path.write_text(json.dumps(state))
    with pytest.raises(RuntimeError, match="stale"):
        noca.click(result["state_id"], 1, 2)
    noca.sys.stdin.readline.assert_not_called()
    client.click.assert_not_called()


def test_stop_after_confirmation_is_denied(monkeypatch, tmp_path):
    client, result = setup(monkeypatch, tmp_path)
    check = Mock(side_effect=[8, PermissionError("stopped")])
    monkeypatch.setattr(noca.guardian, "check_action", check)
    with pytest.raises(PermissionError):
        noca.click(result["state_id"], 1, 2)
    client.click.assert_not_called()


def test_state_expires_during_confirmation(monkeypatch, tmp_path):
    client, result = setup(monkeypatch, tmp_path)
    monkeypatch.setattr(noca.time, "time", Mock(side_effect=[result["timestamp"], result["timestamp"] + 30]))
    with pytest.raises(RuntimeError, match="stale"):
        noca.click(result["state_id"], 1, 2)
    client.click.assert_not_called()


def test_success_dispatches_once_with_epoch_and_is_unverified(monkeypatch, tmp_path):
    client, result = setup(monkeypatch, tmp_path)
    outcome = noca.click(result["state_id"], 11, 8)
    assert outcome == {"dispatched": True, "verified": False}
    client.click.assert_called_once_with("state_test", 11, 8, epoch=8)
    with pytest.raises(RuntimeError, match="unavailable"):
        noca.click(result["state_id"], 11, 8)
    client.click.assert_called_once()


def test_non_tty_never_accepts_piped_approval(monkeypatch, tmp_path):
    client, result = setup(monkeypatch, tmp_path)
    monkeypatch.setattr(noca.sys.stdin, "isatty", lambda: False)
    with pytest.raises(RuntimeError, match="interactive"):
        noca.click(result["state_id"], 1, 2)
    client.click.assert_not_called()


def test_observer_cannot_capture_or_dispatch(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTONOMY_MODE", "Observer")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    factory = Mock()
    monkeypatch.setattr(noca, "Client", factory)
    with pytest.raises(PermissionError, match="Observer"):
        noca.observe()
    factory.assert_not_called()
