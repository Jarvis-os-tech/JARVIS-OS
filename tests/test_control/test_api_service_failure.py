import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from connectors import api_service


@pytest.mark.asyncio
async def test_unexpected_service_failure_returns_unknown_without_logging_payload(monkeypatch, caplog):
    service = api_service.ApiService()
    reader = MagicMock()
    reader.readline = AsyncMock(return_value=b'{"operation":"health","arguments":{}}\n')
    writer = MagicMock()
    writer.drain = AsyncMock()
    monkeypatch.setattr(
        api_service,
        "dispatch_local",
        AsyncMock(side_effect=RuntimeError("synthetic-private-detail")),
    )

    await service.handle(reader, writer)

    result = json.loads(writer.write.call_args.args[0])
    assert result == {
        "ok": False,
        "status": "unknown",
        "completed": False,
        "error": "API execution failed; inspect service status",
    }
    assert service.active == 0
    writer.close.assert_called_once_with()
    assert "RuntimeError" in caplog.text
    assert "synthetic-private-detail" not in caplog.text
