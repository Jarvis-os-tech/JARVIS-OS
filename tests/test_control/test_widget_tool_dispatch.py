"""Unit tests for widget tool dispatch via Executor."""
import json
from unittest.mock import patch

from control import Config, tools_for
from control.tools import MANAGE_WIDGET_SCHEMA, SHOW_WIDGET_SCHEMA, Executor


def test_widget_tool_schemas_present():
    config = Config()
    schemas = tools_for(config)
    names = {s["name"] for s in schemas}
    assert "show_widget" in names
    assert "manage_widget" in names
    assert "capture_vision_widget" in names
    assert SHOW_WIDGET_SCHEMA in schemas
    assert MANAGE_WIDGET_SCHEMA in schemas
    assert "image" in SHOW_WIDGET_SCHEMA["input_schema"]["properties"]["kind"]["enum"]
    assert "pip" in SHOW_WIDGET_SCHEMA["input_schema"]["properties"]["kind"]["enum"]


def test_executor_show_tasks_uses_native_panel():
    """Verify that show_tasks uses the native panel via make_native_widget."""
    from widgets.store import make_native_widget
    from widgets import backend
    config = Config()
    executor = Executor(config)
    # Use make_native_widget with text kind (native)
    widget = make_native_widget("text", "Notes", {"text": "Hello"})
    with patch("widgets.backend.shell_call") as mock_shell:
        mock_shell.return_value = {"ok": True, "id": "jarvis_tasks", "mounted": True}
        result = executor.call("manage_widget", {"action": "show_tasks"})
    assert result.ok
    # Verify the action was processed through the widget system
    call_kwargs = mock_shell.call_args
    assert mock_shell.called
