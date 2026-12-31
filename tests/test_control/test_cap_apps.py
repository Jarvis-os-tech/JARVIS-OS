import json

from control import cap_apps


def test_application_launch_only_accepts_system_entries(monkeypatch):
    monkeypatch.setattr(cap_apps, "_desktop", lambda app_id: None)
    monkeypatch.setattr(cap_apps.cap_native, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("must not run")))
    result = cap_apps.execute(None, "app.launch", "untrusted.desktop", {})
    assert not result.ok


def test_autostart_requires_trusted_desktop_entry():
    result = cap_apps.execute(None, "app.autostart_add", "safe.desktop", {})
    assert not result.ok


def test_default_app_readback_is_verified(monkeypatch):
    calls = []
    monkeypatch.setattr(cap_apps, "_desktop", lambda app_id: (object(), object()) if app_id == "editor.desktop" else None)
    def run(argv, **kwargs):
        calls.append(argv)
        return "editor.desktop"
    monkeypatch.setattr(cap_apps.cap_native, "run", run)
    result = cap_apps.execute(None, "app.default", "text/plain", {"application": "editor.desktop"})
    assert result.ok and json.loads(result.output)["verified"]
    assert calls == [["xdg-mime", "default", "editor.desktop", "text/plain"], ["xdg-mime", "query", "default", "text/plain"]]
