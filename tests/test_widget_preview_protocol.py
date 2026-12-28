"""Bounded NDJSON framing for native widget events."""
import os
from pathlib import Path

import pytest

from widgets import protocol


@pytest.mark.parametrize("event", [
    {"action": "spawn_widget", "id": "task-1", "payload": {"kind": "text", "data": {"text": "Ω\nReady"}}},
    {"action": "update_widget", "id": "task-1", "payload": {"data": {"value": 0.5}}},
    {"action": "pin_widget", "id": "task-1"},
    {"action": "pin_widget", "id": "task-1", "payload": {"pinned": False}},
    {"action": "dismiss_widget", "id": "task-1"},
    {"action": "restore_widget", "id": "task-1", "payload": {"kind": "text", "data": {}}},
])
def test_event_round_trip(event):
    frame = protocol.encode_event(event)
    assert frame.count(b"\n") == 1
    assert protocol.decode_event(frame) == event


@pytest.mark.parametrize("frame", [
    b'{"action":"launch","id":"a"}\n',
    b'{"action":"spawn_widget","id":"a/b","payload":{"kind":"text","data":{}}}\n',
    b'{"action":"restore_widget","id":"a","payload":{"kind":"text","data":{}}}',
    b'{"action":"restore_widget","id":"a","payload":{"kind":"text","data":{}}}\n{}\n',
    b'{"action":"dismiss_widget","id":"a","id":"b"}\n',
    b'{"action":"dismiss_widget","id":"a","payload":{"extra":true}}\n',
    b'{"action":"pin_widget","id":"a","payload":{"pinned":1}}\n',
    b'{"action":"spawn_widget","id":"a","payload":{"kind":"text","data":{"constructor":{}}}}\n',
    b'{"action":"spawn_widget","id":"a","payload":{"kind":"text","data":{"v":1e900}}}\n',
    b'{"action":"spawn_widget","id":"a","payload":{"kind":"text","data":"\\ud800"}}\n',
    b'{"action":"spawn_widget","id":"a","payload":{"kind":"text","data":"\xff"}}\n',
    b'{"action":"spawn_widget","id":"a","payload":{"data":{}}}\n',
])
def test_malformed_events_are_rejected(frame):
    with pytest.raises(protocol.ProtocolError):
        protocol.decode_event(frame)


def test_frame_and_payload_bounds():
    event = {"action": "spawn_widget", "id": "a", "payload": {"kind": "text", "data": {"text": ""}}}
    size = protocol.MAX_EVENT_BYTES - len(protocol.encode_event(event))
    event["payload"]["data"]["text"] = "x" * size
    frame = protocol.encode_event(event)
    assert len(frame) == protocol.MAX_EVENT_BYTES
    assert protocol.decode_event(frame) == event
    event["payload"]["data"]["text"] += "x"
    with pytest.raises(protocol.ProtocolError, match="exceeds"):
        protocol.encode_event(event)
    with pytest.raises(protocol.ProtocolError, match="exceeds"):
        protocol.decode_event(b" " + frame)

    value = None
    for _ in range(protocol.MAX_PAYLOAD_DEPTH + 1):
        value = [value]
    event["payload"]["data"]["nested"] = value
    with pytest.raises(protocol.ProtocolError, match="nested"):
        protocol.encode_event(event)


def test_socket_path(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert protocol.socket_path() == Path(f"/run/user/{os.getuid()}/jarvis/widget-events.sock")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert protocol.socket_path() == tmp_path / "jarvis/widget-events.sock"
