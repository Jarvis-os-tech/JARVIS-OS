"""Exercise the attachment-capable input surface without starting a desktop."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from skills.skills import DesktopSkills
from widgets import backend


@pytest.mark.asyncio
async def test_input_bar_preserves_attachments_when_canvas_is_available():
    registry = DesktopSkills.__new__(DesktopSkills)
    registry.test_bar = MagicMock()
    registry.test_bar.start.return_value = "http://127.0.0.1:12345/#test-token"
    registry._launch = AsyncMock()
    probe = MagicMock()
    probe.wait = AsyncMock(return_value=0)

    with (
        patch.object(backend, "shell_call") as shell_call,
        patch("skills.skills.os.path.isfile", return_value=True),
        patch("skills.skills.sanitized_subprocess_env", return_value={}),
        patch("skills.skills.asyncio.create_subprocess_exec", AsyncMock(return_value=probe)),
    ):
        result = await registry._adapter_open_input_bar()

    registry.test_bar.start.assert_called_once_with()
    shell_call.assert_not_called()
    registry._launch.assert_awaited_once()
    assert registry._launch.await_args.args[1].endswith("overlay_client.py")
    assert registry._launch.await_args.args[2] == registry.test_bar.start.return_value
    assert result["accepts"] == ["text", "image", "audio", "pdf", "file"]


@pytest.mark.asyncio
async def test_closing_input_also_closes_attachment_server_and_legacy_window():
    registry = DesktopSkills.__new__(DesktopSkills)
    registry.test_bar = MagicMock()
    registry.test_bar.close.return_value = True
    registry._adapter_list_windows = AsyncMock(return_value={"windows": [
        {"title": "JARVIS Input Bar", "class": "JarvisInputBar", "address": "0x123"},
        {"title": "Unrelated window", "class": "UnrelatedApp", "address": "0x456"},
    ]})
    registry._command = MagicMock(return_value="hyprctl")
    registry._run = AsyncMock()

    async def inline_worker(func, *args, **kwargs):
        return func(*args, **kwargs)

    with (
        patch("asyncio.to_thread", inline_worker),
        patch.object(backend, "shell_call", return_value={"ok": True, "mode": "hidden"}) as shell_call,
    ):
        result = await registry._adapter_close_input_bar()

    shell_call.assert_called_once_with("closeInput")
    registry.test_bar.close.assert_called_once_with()
    registry._run.assert_awaited_once_with(
        "hyprctl", "dispatch", 'hl.dsp.window.close({ window = "address:0x123" })',
    )
    assert result == {"status": "closed", "windows_closed": 1}
