"""Haptic / vibration feedback for the voice layer.

Discovers an existing Linux force-feedback input device supporting
``FF_RUMBLE`` and sends rumble events while JARVIS is listening.
Degrades gracefully when no vibration hardware or access is available.
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager

try:  # evdev is optional; haptics degrade to a no-op without it.
    from evdev import InputDevice, ecodes, ff
    _HAVE_EVDEV = True
except ImportError:  # pragma: no cover - evdev not installed
    _HAVE_EVDEV = False

log = logging.getLogger(__name__)

EV_FF = ecodes.EV_FF if _HAVE_EVDEV else 4
FF_RUMBLE = ecodes.FF_RUMBLE if _HAVE_EVDEV else 0x50


class Haptic:
    """Opt-in rumble feedback on an existing force-feedback device."""

    def __init__(self, enabled: bool = False) -> None:
        self.enabled = bool(enabled and _HAVE_EVDEV)
        self._device: InputDevice | None = None
        self._effect_id: int | None = None
        self._playing = False
        self._lock = threading.Lock()
        if self.enabled:
            self._open_device()

    def _open_device(self) -> None:
        try:
            from evdev import list_devices
            for path in list_devices():
                device = InputDevice(path)
                if FF_RUMBLE in device.capabilities().get(EV_FF, ()):
                    effect = ff.Effect(
                        ecodes.FF_RUMBLE, -1, 0, ff.Trigger(0, 0),
                        ff.Replay(30000, 0),
                        ff.EffectType(ff_rumble=ff.Rumble(0x6000, 0)),
                    )
                    try:
                        self._effect_id = device.upload_effect(effect)
                    except (OSError, PermissionError, ValueError, TypeError, AttributeError):
                        device.close()
                        raise
                    self._device = device
                    return
                device.close()
        except (OSError, PermissionError, ValueError, TypeError, AttributeError) as error:
            log.warning('Haptic device unavailable: %s', error)
        self.enabled = False

    def start(self) -> None:
        """Begin vibrating. Idempotent."""
        with self._lock:
            if self.enabled and not self._playing and self._device is not None:
                try:
                    self._device.write(EV_FF, self._effect_id, 1)
                    self._playing = True
                except OSError as error:
                    log.warning('Failed to start haptic event: %s', error)
                    self.enabled = False

    def stop(self) -> None:
        """Stop vibrating. Idempotent."""
        with self._lock:
            if self._playing and self._device is not None:
                try:
                    self._device.write(EV_FF, self._effect_id, 0)
                except OSError as error:
                    log.warning('Failed to stop haptic event: %s', error)
                    self.enabled = False
                self._playing = False

    def close(self) -> None:
        """Release the uploaded effect and input device."""
        self.stop()
        with self._lock:
            if self._device is not None:
                if self._effect_id is not None:
                    try:
                        self._device.erase_effect(self._effect_id)
                    except OSError:
                        pass
                try:
                    self._device.close()
                except OSError:
                    pass
                self._device = None
            self._effect_id = None

    @contextmanager
    def while_listening(self):
        self.start()
        try:
            yield
        finally:
            self.stop()

    def __del__(self) -> None:  # pragma: no cover - best-effort cleanup
        try:
            self.close()
        except (OSError, RuntimeError, AttributeError):
            return



# Module-level singleton so the daemon and skills share one device.
_haptic: Haptic | None = None


def get_haptic() -> Haptic:
    global _haptic
    if _haptic is None:
        _haptic = Haptic()
    return _haptic


def shutdown_haptic() -> None:
    global _haptic
    if _haptic is not None:
        _haptic.close()
        _haptic = None


def vibrate(seconds: float = 0.3) -> None:
    """Vibrate briefly for ``seconds`` then stop."""
    h = get_haptic()
    if not h.enabled:
        return
    h.start()
    time.sleep(seconds)
    h.stop()


__all__ = ['Haptic', 'get_haptic', 'shutdown_haptic', 'vibrate']
