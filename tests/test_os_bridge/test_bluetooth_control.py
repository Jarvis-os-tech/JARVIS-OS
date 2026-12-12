"""Unit tests for BluetoothController."""
from unittest.mock import patch

import pytest

from control.bridge.bluetooth_control import BluetoothController


@pytest.mark.asyncio
async def test_bluetooth_controller_init():
    ctrl = BluetoothController()
    assert ctrl is not None


@pytest.mark.asyncio
async def test_get_status_live():
    ctrl = BluetoothController()
    status = await ctrl.get_status()
    assert isinstance(status, dict)
    assert "ok" in status
    assert "powered" in status
    assert "devices" in status
    assert isinstance(status["devices"], list)


@pytest.mark.asyncio
async def test_unavailable_bluetooth_does_not_trigger_power_change():
    ctrl = BluetoothController()
    with patch.object(ctrl, "_ensure_bus", side_effect=OSError), \
            patch("control.bridge.bluetooth_control._run_cli", return_value=(1, "", "")), \
            patch.object(ctrl, "set_power") as power:
        status = await ctrl.get_status()
        assert not status["ok"] and status["powered"] is None and status["error"]
        assert status["devices"] == []
        with pytest.raises(RuntimeError, match="bluetoothctl unavailable"):
            await ctrl.scan_devices()
        power.assert_not_awaited()


def test_cli_reports_failed_scan_and_closes_adapter(monkeypatch, capsys):
    from control.bridge.__main__ import main

    monkeypatch.setattr("sys.argv", ["control.bridge", "bt-scan"])
    with patch.object(BluetoothController, "scan_devices", side_effect=RuntimeError("adapter unavailable")), \
            patch.object(BluetoothController, "close") as close:
        assert main() == 1
    close.assert_awaited_once()
    output = capsys.readouterr()
    assert "adapter unavailable" in output.err
    assert "Found" not in output.out
