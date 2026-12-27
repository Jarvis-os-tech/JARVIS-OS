import json

import pytest

from widgets import backend, store


@pytest.fixture(autouse=True)
def private_session(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def text_card(text, revision=0, **options):
    return backend.make_widget("text", "Project", {"text": text}, widget_id="project",
                               revision=revision, **options)


def test_versioned_snapshot_dismissal_and_explicit_restore():
    def event(action, payload=None):
        with store.locked_store() as manager:
            return backend.apply_event({"action": action, "id": "project", "payload": payload or {}}, manager)

    original = text_card("First", 2)
    assert backend.shell_call("present", original)["persisted"]
    for revision in (0, 1):
        result = event("update_widget", {"revision": revision, "data": {"text": "Older"}})
        assert result["status"] == "stale"
    with pytest.raises(ValueError, match="revision conflict"):
        event("update_widget", {"revision": 2, "data": {"text": "Conflict"}})
    assert json.loads(store.snapshot_path().read_text())["visible"][0]["data"]["text"] == "First"
    assert event("update_widget", {"revision": 3, "data": {"text": "Current"}})["title"] == "Project"
    stale = backend.shell_call("present", original)
    assert stale["status"] == "stale" and not stale["persisted"]
    assert event("dismiss_widget")["ok"]
    assert backend.shell_call("present", text_card("Current", 3, reopen=True))["status"] == "dismissed"
    assert backend.shell_call("present", text_card("New", 4))["status"] == "dismissed"
    restored = event("restore_widget", {"kind": "text", "revision": 4, "data": {"text": "Reopened"}})
    assert restored["status"] == "presented"
    assert backend.shell_call("status")["widgets"][0]["revision"] == 4


def test_selection_survives_reads_and_returns_choice_when_dismissed():
    card = backend.make_widget("choices", "Choose", {"items": [{"label": "A"}, {"label": "B"}]})
    backend.shell_call("present", card)
    selected = backend.shell_call("manage", {"action": "select", "index": 2, "dismiss": False})
    assert selected["state"]["selected_label"] == "B"
    for _ in range(2):
        assert backend.shell_call("manage", {"action": "state"})["state"] == selected["state"]
    dismissed = backend.shell_call("manage", {"id": card["id"], "action": "select", "index": 1, "dismiss": True})
    assert dismissed["state"]["selected_label"] == "A"
    assert backend.shell_call("status")["mounted"] == 0


def test_clear_keeps_pins_and_saved_is_distinct_from_visible():
    for i in range(store.VISIBLE_SLOTS):
        widget = backend.make_widget("text", str(i), {"text": "Pinned"})
        backend.shell_call("present", widget)
        backend.shell_call("manage", {"id": widget["id"], "action": "pin"})
    receipt = backend.shell_call("present", text_card("Waiting"))
    assert receipt["persisted"] and not receipt["visible"]
    assert backend.shell_call("clear")["retained"] == store.VISIBLE_SLOTS
    assert backend.shell_call("clearAll")["retained"] == 0
    assert backend.shell_call("status")["active_widget_id"] == ""


def test_corrupt_session_is_not_overwritten():
    path = store.state_path()
    path.write_text("invalid")
    with pytest.raises(RuntimeError, match="could not be restored"):
        backend.shell_call("present", text_card("New"))
    assert path.read_text() == "invalid"


@pytest.mark.parametrize("failed", ["state_path", "snapshot_path"])
def test_failed_storage_is_not_reported_as_delivery(monkeypatch, failed):
    path = getattr(store, failed)()
    write = store._atomic_write

    def fail(target, data):
        if target == path:
            raise OSError("read-only")
        write(target, data)

    monkeypatch.setattr(store, "_atomic_write", fail)
    with pytest.raises(RuntimeError, match="read-only"):
        backend.shell_call("present", text_card("New"))
    if failed == "state_path":
        assert not json.loads(store.snapshot_path().read_text())["visible"]
