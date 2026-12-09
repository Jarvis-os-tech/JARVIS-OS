"""Exercise service and alert fallback boundaries without external I/O."""

import asyncio
import json
import logging
from unittest.mock import Mock

import pytest

from connectors import api_service
from kernel.self_healer import AutoHealer
from kernel.system_monitor import AlertAction, AlertStateManager


@pytest.mark.asyncio
async def test_api_unexpected_dispatch_failure_returns_unknown(monkeypatch, caplog):
    async def fail_dispatch(_operation, _arguments):
        raise RuntimeError("synthetic private request detail")

    class ResponseWriter:
        response = b""
        closed = False

        def write(self, data):
            self.response += data

        async def drain(self):
            return None

        def close(self):
            self.closed = True

    monkeypatch.setattr(api_service, "dispatch_local", fail_dispatch)
    reader = asyncio.StreamReader()
    reader.feed_data(b'{"operation":"health","arguments":{}}\n')
    reader.feed_eof()
    writer = ResponseWriter()
    service = api_service.ApiService()

    with caplog.at_level(logging.ERROR, logger="connectors.api_service"):
        await service.handle(reader, writer)

    assert json.loads(writer.response) == {
        "ok": False,
        "status": "unknown",
        "completed": False,
        "error": "API execution failed; inspect service status",
    }
    assert writer.closed and service.active == 0
    assert any(record.name == "connectors.api_service" for record in caplog.records)
    assert "synthetic private request detail" not in caplog.text


def test_monitor_healer_failure_still_notifies(monkeypatch, caplog):
    def fail_heal(*_args):
        raise RuntimeError("synthetic private healer detail")

    monkeypatch.setattr(AutoHealer, "auto_heal_action", staticmethod(fail_heal))
    notifier = Mock()
    alert = AlertAction(
        action_type="ALERT",
        alert_type="service_failure",
        category="system",
        name="Example service",
        message="Example service is unavailable",
        urgency="critical",
    )

    with caplog.at_level(logging.DEBUG, logger="kernel.system_monitor"):
        AlertStateManager().dispatch_actions(
            [alert], notifier=notifier, voice_alert=False, auto_heal=True
        )

    notifier.notify.assert_called_once_with(
        "[ALERT] Example service",
        "Example service is unavailable",
        urgency="critical",
        suppress_sound=True,
    )
    assert any(record.name == "kernel.system_monitor" for record in caplog.records)
    assert "synthetic private healer detail" not in caplog.text
