import json

from control import cap_network


def test_network_dns_returns_link_specific_servers(monkeypatch):
    monkeypatch.setattr(cap_network, "run", lambda argv, **kw: 'GENERAL.DEVICE:wlan0\nIP4.DNS[1]:192.0.2.53')
    result = cap_network.execute(None, "network.dns", "local", {})
    assert result.ok
    assert json.loads(result.output) == {"servers": [{"interface": "wlan0", "server": "192.0.2.53"}]}


def test_set_dns_validates_ipv4_and_uses_literal_profile(monkeypatch):
    calls = []
    uuid = 'abcd1234-1234-4321-abcd-123456789012'
    replies = iter([uuid + ':Home WiFi', '', '192.0.2.8'])
    monkeypatch.setattr(cap_network, "run", lambda argv, **kw: calls.append(argv) or next(replies))
    assert cap_network.execute(None, "network.set_dns", "Home WiFi", {"address": "192.0.2.8"}).ok
    assert calls[1] == ["nmcli", "connection", "modify", "uuid", uuid, "ipv4.dns", "192.0.2.8"]
    result = cap_network.execute(None, "network.set_dns", "Home WiFi", {"address": "999.1.1.1"})
    assert not result.ok


def test_wifi_toggle_reads_radio_and_switches_only_wifi(monkeypatch):
    calls = []
    def run(argv, **kw):
        calls.append(argv)
        return "enabled" if len(calls) == 1 else "disabled"
    monkeypatch.setattr(cap_network, "run", run)
    assert cap_network.execute(None, "network.wifi", "local", {"state": "toggle"}).ok
    assert calls[1] == ["nmcli", "radio", "wifi", "off"]
    assert calls[0] == calls[2]


def test_firewall_does_not_attempt_unauthorized_elevation(monkeypatch):
    monkeypatch.setattr(cap_network, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not dispatch")))
    result = cap_network.execute(None, "network.firewall_state", "on", {})
    assert not result.ok and "authorized privileged" in result.output


def test_bluetooth_and_camera_reject_invalid_targets(monkeypatch):
    monkeypatch.setattr(cap_network, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not dispatch")))
    for cap in ("bluetooth.inspect", "bluetooth.connect", "bluetooth.disconnect", "bluetooth.pair"):
        assert not cap_network.execute(None, cap, "--help", {}).ok
        assert not cap_network.execute(None, cap, "AA:BB:CC:DD:EE:ZZ", {}).ok
    for cap, params in (("camera.inspect", {}), ("camera.set", {"control": "brightness", "value": 1})):
        assert not cap_network.execute(None, cap, "../sda", params).ok
        assert not cap_network.execute(None, cap, "video0/../../etc", params).ok
