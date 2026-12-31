from voice import haptic


def test_haptics_are_disabled_without_opening_input_devices(monkeypatch):
    def fail_if_opened(self):
        raise AssertionError('default haptics must not inspect input devices')

    monkeypatch.setattr(haptic.Haptic, '_open_device', fail_if_opened)
    device = haptic.Haptic()
    assert not device.enabled
    assert device._device is None


def test_disabled_haptics_ignore_start_and_stop():
    device = haptic.Haptic(enabled=False)
    device.start()
    device.stop()
    device.close()
    assert not device._playing
