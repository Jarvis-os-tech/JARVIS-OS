"""Explicit-address and panel validation, without desktop side effects."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from control import tools
from control.tools import Executor, Result

ADDRESS_ERROR = "an explicit window address is required"


@pytest.mark.parametrize("target", ["address:0x0", "address:0x1", "address:0xA2b"])
def test_read_page_validator_accepts_existing_exact_address_syntax(target):
    executor = object.__new__(Executor)
    assert executor._validate_read_page_text(target) is None


@pytest.mark.parametrize("target", [None, 123, "", "activewindow", "0x1", "address:0x", "address:0X1", "address:0x1\n"])
def test_read_page_validator_rejects_other_targets(target):
    executor = object.__new__(Executor)
    assert executor._validate_read_page_text(target) == ADDRESS_ERROR


@pytest.mark.parametrize("panel", ["", "audio", "bluetooth", "network", "power", "monitor", "menu"])
def test_reveal_validator_accepts_existing_panels(panel):
    executor = object.__new__(Executor)
    assert executor._validate_reveal_window("address:0x1", panel) is None


def test_invalid_reveal_inputs_keep_error_precedence_and_do_not_dispatch(monkeypatch):
    executor = object.__new__(Executor)
    screen_check = Mock()
    monkeypatch.setattr(executor, "_screen_unavailable", screen_check)
    assert executor._tool_reveal_window("activewindow", "invalid") == Result(False, ADDRESS_ERROR)
    assert executor._tool_reveal_window("address:0x1", "invalid") == Result(False, "unknown shell panel")
    screen_check.assert_not_called()


def test_read_page_does_not_fallback_for_invalid_address_or_lost_focus(monkeypatch):
    executor = object.__new__(Executor)
    exact = Mock(return_value=Result(False, "synthetic selection unavailable"))
    screen = Mock(return_value=Result(True, "synthetic screenshot text"))
    monkeypatch.setattr(executor, "_exact_page_text", exact)
    monkeypatch.setattr(executor, "_tool_read_screen", screen)

    assert executor._tool_read_page_text("activewindow") == Result(False, ADDRESS_ERROR)
    exact.return_value = Result(False, "browser lost focus; no page text returned")
    assert executor._tool_read_page_text("address:0x1") == exact.return_value
    screen.assert_not_called()

    exact.return_value = Result(False, "synthetic selection unavailable")
    outcome = executor._tool_read_page_text("address:0x1")
    assert outcome == Result(True, "Exact text unavailable (synthetic selection unavailable); screen OCR fallback:\nsynthetic screenshot text")
    screen.assert_called_once_with("address:0x1")


def test_valid_reveal_applies_mocked_focus_panel_and_screen_read(monkeypatch):
    executor = object.__new__(Executor)
    window = {"address": "0x1", "focusHistoryID": 0}
    dispatch = Mock(return_value=Result(True, "synthetic focus"))
    shell = Mock(return_value=Result(True, "synthetic panel result"))
    screen = Mock(return_value=Result(True, "synthetic screenshot text"))
    monkeypatch.setattr(executor, "_screen_unavailable", Mock(return_value=None))
    monkeypatch.setattr(executor, "_window_geometry", Mock(return_value=(window, None)))
    monkeypatch.setattr(executor, "_dispatch_lua", dispatch)
    monkeypatch.setattr(executor, "_shell", shell)
    monkeypatch.setattr(executor, "_query_json", Mock(return_value=[window]))
    monkeypatch.setattr(executor, "_tool_read_screen", screen)
    monkeypatch.setattr(tools, "time", SimpleNamespace(sleep=Mock()))

    assert executor._tool_reveal_window("address:0x1", "network") == Result(
        True,
        "Focus verified for address:0x1; hide requested for network. "
        "Assess visibility from this screen text; do not assume success:\nsynthetic screenshot text",
    )
    dispatch.assert_called_once_with('hl.dsp.focus({ window = "address:0x1" })')
    shell.assert_called_once_with(["omarchy", "shell", "shell", "hide", "omarchy.network"], timeout=3)
    screen.assert_called_once_with("address:0x1")

    shell.return_value = Result(False, "synthetic refusal")
    screen.reset_mock()
    assert executor._tool_reveal_window("address:0x1", "network") == Result(
        False, "window focused but panel dismissal failed: synthetic refusal",
    )
    screen.assert_not_called()
