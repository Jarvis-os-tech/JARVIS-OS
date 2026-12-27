import json
import os
import socket
import struct
from unittest.mock import AsyncMock, MagicMock

import pytest

from connectors import api_service


@pytest.mark.asyncio
@pytest.mark.parametrize("credentials", [None, OSError(), b"", struct.pack("iII", 1, os.getuid() ^ 1, 0)])
async def test_unverified_peer_is_closed_before_reading(credentials):
    reader = MagicMock()
    writer = MagicMock()
    if credentials is None:
        writer.get_extra_info.return_value = None
    elif isinstance(credentials, OSError):
        writer.get_extra_info.return_value.getsockopt.side_effect = credentials
    else:
        writer.get_extra_info.return_value.getsockopt.return_value = credentials

    await api_service.ApiService().handle(reader, writer)

    reader.readline.assert_not_called()
    writer.close.assert_called_once_with()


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

    peer, client = socket.socketpair()
    with peer, client:
        writer.get_extra_info.return_value = peer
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
