import json

from control import cap_admin


def test_package_state_uses_exact_target(monkeypatch):
    calls = []
    monkeypatch.setattr(cap_admin.cap_native, "run", lambda argv, **kw: calls.append(argv) or "Name : example\nVersion : 1")
    result = cap_admin.execute(None, "package.state", "example", {})
    assert result.ok
    assert calls == [["pacman", "-Qi", "example"]]
    assert json.loads(result.output)["details"].startswith("Name : example")


def test_package_state_rejects_option_injection(monkeypatch):
    monkeypatch.setattr(cap_admin.cap_native, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("must not run")))
    result = cap_admin.execute(None, "package.state", "--help", {})
    assert not result.ok


def test_package_security_uses_arch_audit(monkeypatch):
    calls = []
    monkeypatch.setattr(cap_admin.cap_native, "run", lambda argv, **kw: calls.append(argv) or "no advisories")
    result = cap_admin.execute(None, "package.security", "local", {})
    assert result.ok and calls == [["arch-audit"]]


def test_user_enable_and_service_creation_are_denied(monkeypatch):
    monkeypatch.setattr(cap_admin.cap_native, "run", lambda *a, **kw: "")
    assert not cap_admin.execute(None, "service.enable", "example.service", {}).ok
    assert not cap_admin.execute(None, "service.create", "example.service", {"executable": "/usr/bin/example"}).ok
