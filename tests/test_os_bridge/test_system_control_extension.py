"""Unit tests for system_control_extension validation and execution dispatch."""
from control.system_control_extension import EXTENSION_ACTIONS, validate


def test_validate_actions():
    assert validate("invalid_action") is not None
    assert validate("network_status") is None
    assert validate("bt_status") is None
    assert validate("wifi_scan") is None


def test_validate_required_targets():
    assert validate("wifi_connect") == "target is required for wifi_connect"
    assert validate("wifi_connect", target="MySSID") is None
    assert validate("wifi_connect", target="  ") == "target is required for wifi_connect"
    assert validate("bt_connect") == "target is required for bt_connect"
    assert validate("process_kill") == "target is required for process_kill"


def test_validate_category_route_and_rejects_mismatched_actions():
    assert validate("set_default", target="sink", category="audio_output") is None
    assert validate("stop", target="demo.service", category="user_service") is None
    assert validate("stop", category="media") is None
    assert validate("wifi_scan", category="media") == "Unknown media action: wifi_scan"
    assert validate("list", category=[]) == "category must be audio_output, audio_input, user_service, or media"
    assert validate("set_default", target=[], category="audio_output") == "target must be text"


def test_extension_actions_list():
    assert "network_status" in EXTENSION_ACTIONS
    assert "wifi_scan" in EXTENSION_ACTIONS
    assert "bt_status" in EXTENSION_ACTIONS
    assert "screenshot_full" in EXTENSION_ACTIONS
    assert "process_list" in EXTENSION_ACTIONS
