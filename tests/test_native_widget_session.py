import json
from time import time_ns

import pytest

from widgets import store


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return store.WidgetStore()


def workspace(session, revision, *, title="Project", reopen=False):
    return session.show("workspace", title, {
        "brief": f"Summary {revision}", "tasks": [{"id": "review", "label": "Review"}],
    }, widget_id="project", revision=revision, reopen=reopen, expires_seconds=0)


def test_workspace_dismissal_keeps_sibling_live_until_clear(session):
    workspace(session, 1, reopen=True)
    session.manage("project__tasks", "state", values={"review": True})
    session.manage("project__brief", "dismiss")
    session.load()
    assert workspace(session, 1, reopen=True)["mounted"] == 1
    assert workspace(session, 2)["mounted"] == 1
    tasks, = session.status()["widgets"]
    assert tasks["id"] == "project__tasks" and tasks["revision"] == 2
    assert tasks["state"] == {"review": True}

    session.clear()
    session.load()
    assert workspace(session, 2, reopen=True)["status"] == "dismissed"
    assert workspace(session, 3)["status"] == "dismissed"
    assert workspace(session, 4, reopen=True)["mounted"] == 2
    assert session.manage("project__tasks", "state")["state"] == {"review": False}


def test_stale_conflicting_and_invalid_workspaces_leave_current_panels_intact(session):
    workspace(session, 2)
    before = session.visible_widgets()
    assert workspace(session, 1)["status"] == "stale"
    with pytest.raises(ValueError, match="revision conflict"):
        workspace(session, 2, title="Changed")
    invalid = store.make_native_widget("workspace", "Project", {"brief": "New", "tasks": ["Review"]},
                                       widget_id="project", revision=3)
    invalid["data"]["panels"][1]["view"]["layout"] = {"type": "toggle", "bind": "missing", "label": "Bad"}
    with pytest.raises(ValueError, match="bind"):
        session.present(invalid)
    session.load()
    assert session.visible_widgets() == before


def test_full_store_does_not_consume_failed_workspace_revision(session, monkeypatch):
    monkeypatch.setattr(store, "MAX_WIDGETS", 2)
    session.show("text", "Note", {"text": "Keep"}, widget_id="note")
    with pytest.raises(ValueError, match="Close a workspace"):
        workspace(session, 3)
    session.manage("note", "dismiss")
    session.load()
    assert workspace(session, 2)["mounted"] == 2


@pytest.mark.parametrize("kind, identifier", [
    ("text", "project"), ("text", "project__brief"), ("workspace", "project__brief"),
])
@pytest.mark.parametrize("group_first", [True, False])
def test_panel_and_group_ids_cannot_be_reused(session, kind, identifier, group_first):
    data = {"brief": "Nested"} if kind == "workspace" else {"text": "Note"}
    group = store.make_native_widget("workspace", "Project", {"brief": "Summary"}, widget_id="project")
    other = store.make_native_widget(kind, "Other", data, widget_id=identifier)
    session.present(group if group_first else other)
    session.load()
    with pytest.raises(ValueError, match="belongs to"):
        session.present(other if group_first else group)


def test_refresh_keeps_only_compatible_edits_and_pins(session):
    def show(limit, rate):
        session.show("view", "Estimate", {
            "state": {"hours": 2, "rate": rate, "topic": ""},
            "layout": {"type": "slider", "label": "Hours", "bind": "hours", "max": limit},
        }, widget_id="estimate")

    show(12, 25)
    session.manage("estimate", "pin")
    session.manage("estimate", "state", values={"hours": 8, "topic": "Research"})
    session.load()
    show(5, 40)
    session.load()
    card, = session.status()["widgets"]
    assert card["pinned"] and card["id"] == "estimate"
    assert card["state"] == {"hours": 2, "rate": 40, "topic": "Research"}


def test_expiration_respects_pins_and_interaction_across_reload(session):
    now = time_ns() // 1_000_000
    for name in ("pinned", "editing", "ordinary"):
        session.show("text", name, {"text": name}, widget_id=name, now_ms=now, expires_seconds=60)
    session.manage("pinned", "pin")
    session.interact("editing")
    session.load()
    session.prune(now + 60_000)
    assert {card["id"] for card in session.visible_widgets()} == {"pinned", "editing"}
    session.interact("editing", False)
    session.prune(now + 60_001)
    assert [card["id"] for card in session.visible_widgets()] == ["pinned"]


def test_zero_expiry_card_stays_until_explicit_dismissal(session):
    now = time_ns() // 1_000_000
    session.show("text", "Result", {"text": "Done"}, widget_id="voice_result",
                 now_ms=now, expires_seconds=0)
    session.prune(now + 3_600_000)
    assert [item["id"] for item in session.visible_widgets()] == ["voice_result"]

    session.manage("voice_result", "dismiss")
    assert session.visible_widgets() == []


@pytest.mark.parametrize("kind, data", [
    ("qml", {"code": "exit"}),
    ("image", {"source": "https://example.org/image.png"}),
    ("view", {"layout": {"type": "text", "text": "Notes", "onClicked": "exec()"}}),
])
def test_unsafe_saved_content_never_reaches_shell(session, kind, data):
    session.show("text", "Card", {"text": "Notes"})
    saved = json.loads(session.path.read_text())
    saved["widgets"][0].update(kind=kind, data=data)
    session.path.write_text(json.dumps(saved))
    session.load()
    snapshot = json.loads(session.snapshot.read_text())
    assert snapshot["sessionError"] and snapshot["visible"] == []


def test_native_session_leaves_legacy_task_cache_untouched(session):
    original = session.path
    legacy = {"version": 1, "widgets": [], "tasks": {"cursor": 12}, "workspaces": {}, "drafts": {}}
    original.write_text(json.dumps(legacy))
    session.load()
    session.show("text", "Note", {"text": "Keep"}, widget_id="note")
    assert json.loads(original.read_text()) == legacy
    assert store.WidgetStore().latest_id() == "note"
