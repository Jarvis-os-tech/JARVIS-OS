"""Minimal stdlib interface to the linux-jarvisos kernel driver (/dev/jarvis + sysfs)."""
from __future__ import annotations

import ctypes
import fcntl
import os
import struct
from pathlib import Path
from typing import Any

DEV_PATH = Path("/dev/jarvis")
SYSFS_PATH = Path("/sys/class/misc/jarvis")

JARVIS_STATE_OFFLINE = 0
JARVIS_STATE_IDLE = 1
JARVIS_STATE_PROCESSING = 2
JARVIS_STATE_ERROR = 3

JARVIS_PROVIDER_NONE = 0
JARVIS_PROVIDER_OLLAMA = 1
JARVIS_PROVIDER_CLAUDE = 2
JARVIS_PROVIDER_OPENAI = 3
JARVIS_PROVIDER_OPENAI_COMPAT = 4

# Linux x86_64 _IOC(dir, type, nr, size) encoding matching include/uapi/linux/jarvis.h
_IOC_NONE, _IOC_WRITE, _IOC_READ = 0, 1, 2


def _ioc(direction: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord("J") << 8) | nr


class JarvisStatus(ctypes.Structure):
    _fields_ = [
        ("state", ctypes.c_uint32),
        ("provider", ctypes.c_uint32),
        ("pending_queries", ctypes.c_uint32),
        ("model_loaded", ctypes.c_uint32),
        ("model_name", ctypes.c_ubyte * 64),
        ("provider_name", ctypes.c_ubyte * 64),
    ]


class JarvisSysmon(ctypes.Structure):
    _fields_ = [
        ("cpu_load_1min", ctypes.c_uint32),
        ("cpu_count", ctypes.c_uint32),
        ("mem_total_mb", ctypes.c_uint64),
        ("mem_free_mb", ctypes.c_uint64),
        ("mem_avail_mb", ctypes.c_uint64),
        ("thermal_count", ctypes.c_uint32),
        ("thermal_celsius", ctypes.c_int32 * 16),
        ("thermal_crit_c", ctypes.c_int32),
        ("swap_total_mb", ctypes.c_uint64),
        ("swap_free_mb", ctypes.c_uint64),
    ]


JARVIS_POLICY_PATTERN_LEN = 128
JARVIS_PATH_LEN = 256

JARVIS_POLICY_SAFE = 0
JARVIS_POLICY_ELEVATED = 1
JARVIS_POLICY_DANGEROUS = 2
JARVIS_POLICY_FORBIDDEN = 3

_TIER_NAME_TO_INT = {
    "safe": JARVIS_POLICY_SAFE,
    "elevated": JARVIS_POLICY_ELEVATED,
    "dangerous": JARVIS_POLICY_DANGEROUS,
    "forbidden": JARVIS_POLICY_FORBIDDEN,
}
_INT_TO_TIER_NAME = {v: k for k, v in _TIER_NAME_TO_INT.items()}


class JarvisPolicyEntry(ctypes.Structure):
    _fields_ = [
        ("pattern", ctypes.c_ubyte * JARVIS_POLICY_PATTERN_LEN),
        ("tier", ctypes.c_uint32),
        ("ratelimit_per_min", ctypes.c_uint32),
        ("path_prefix", ctypes.c_ubyte * JARVIS_PATH_LEN),
    ]


class JarvisPolicyCheck(ctypes.Structure):
    _fields_ = [
        ("server", ctypes.c_ubyte * JARVIS_POLICY_PATTERN_LEN),
        ("tool", ctypes.c_ubyte * JARVIS_POLICY_PATTERN_LEN),
        ("path", ctypes.c_ubyte * JARVIS_PATH_LEN),
        ("tier", ctypes.c_uint32),
        ("allowed", ctypes.c_uint32),
    ]


IOC_STATUS = _ioc(_IOC_READ, 1, ctypes.sizeof(JarvisStatus))
IOC_SET_STATE = _ioc(_IOC_WRITE, 2, 4)
IOC_SET_MODEL = _ioc(_IOC_WRITE, 3, 64)
IOC_SET_PROVIDER = _ioc(_IOC_WRITE, 8, 4)
IOC_SYSMON = _ioc(_IOC_READ, 10, ctypes.sizeof(JarvisSysmon))
IOC_POLICY_ADD = _ioc(_IOC_WRITE, 20, ctypes.sizeof(JarvisPolicyEntry))
IOC_POLICY_DEL = _ioc(_IOC_WRITE, 21, JARVIS_POLICY_PATTERN_LEN)
IOC_POLICY_CHECK = _ioc(_IOC_READ | _IOC_WRITE, 22, ctypes.sizeof(JarvisPolicyCheck))
IOC_POLICY_RESET = _ioc(_IOC_NONE, 23, 0)


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _cstr(buf: ctypes.Array[ctypes.c_ubyte]) -> str:
    return bytes(buf).split(b"\x00", 1)[0].decode("utf-8", errors="replace")


def _fill_bytes(buf: ctypes.Array[ctypes.c_ubyte], text: str) -> None:
    """Zero-clear and fill a ctypes ubyte array with NUL-terminated UTF-8 text."""
    size = ctypes.sizeof(buf)
    encoded = text.encode("utf-8")
    if len(encoded) >= size:
        raise ValueError(f"UTF-8 value exceeds {size - 1} bytes")
    ctypes.memset(buf, 0, size)
    for i, b in enumerate(encoded):
        buf[i] = b


def _parse_signed_int(value: str) -> int | None:
    digits = value[1:] if value.startswith("-") else value
    if not digits.isdigit():
        return None
    try:
        return int(value)
    except ValueError:
        return None


def sysfs_snapshot(sysfs_root: Path = SYSFS_PATH) -> dict[str, Any] | None:
    """Read live kernel state and sysmon telemetry from /sys/class/misc/jarvis."""
    if not sysfs_root.exists():
        return None
    sysmon = sysfs_root / "sysmon"
    thermals_raw = _read_text(sysmon / "thermal") or ""
    thermals = [value for x in thermals_raw.split() if (value := _parse_signed_int(x)) is not None]

    def _int(name: str) -> int | None:
        val = _read_text(sysmon / name)
        return _parse_signed_int(val) if val is not None else None

    pending = _read_text(sysfs_root / "pending")
    pending_value = _parse_signed_int(pending) if pending is not None else None
    snapshot = {
        "state": _read_text(sysfs_root / "state"),
        "model": _read_text(sysfs_root / "model"),
        "pending": pending_value if pending_value is not None and 0 <= pending_value <= 0xFFFFFFFF else None,
        "cpu_count": _int("cpu_count"),
        "cpu_load_1min": _int("cpu_load"),
        "mem_avail_mb": _int("mem_avail"),
        "mem_total_mb": _int("mem_total"),
        "thermal_celsius": thermals,
        "thermal_crit_c": _int("thermal_crit"),
    }
    return snapshot if any(value is not None and value != [] for value in snapshot.values()) else None


def device_access_status(dev_path: Path = DEV_PATH, sysfs_root: Path = SYSFS_PATH) -> dict[str, Any]:
    """Report kernel driver presence and whether the current user can open /dev/jarvis."""
    loaded = sysfs_root.exists() or dev_path.exists()
    if not dev_path.exists():
        return {"loaded": loaded, "device_exists": False, "accessible": False, "error": "missing"}
    try:
        fd = os.open(str(dev_path), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        os.close(fd)
        return {"loaded": True, "device_exists": True, "accessible": True, "error": None}
    except PermissionError:
        return {"loaded": True, "device_exists": True, "accessible": False, "error": "permission_denied"}
    except OSError as exc:
        return {"loaded": loaded, "device_exists": True, "accessible": False, "error": exc.strerror or str(exc)}


def _open_rw(dev_path: Path) -> int | None:
    try:
        return os.open(str(dev_path), os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None


def _open_ro(dev_path: Path) -> int | None:
    try:
        return os.open(str(dev_path), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None


def ioctl_status(dev_path: Path = DEV_PATH) -> dict[str, Any] | None:
    fd = _open_ro(dev_path)
    if fd is None:
        return None
    try:
        st = JarvisStatus()
        fcntl.ioctl(fd, IOC_STATUS, st, True)
        return {
            "state": st.state,
            "provider": st.provider,
            "pending_queries": st.pending_queries,
            "model_loaded": bool(st.model_loaded),
            "model_name": _cstr(st.model_name),
            "provider_name": _cstr(st.provider_name),
        }
    except OSError:
        return None
    finally:
        os.close(fd)


def ioctl_sysmon(dev_path: Path = DEV_PATH) -> dict[str, Any] | None:
    fd = _open_ro(dev_path)
    if fd is None:
        return None
    try:
        sm = JarvisSysmon()
        fcntl.ioctl(fd, IOC_SYSMON, sm, True)
        return {
            "cpu_load_1min": sm.cpu_load_1min,
            "cpu_count": sm.cpu_count,
            "mem_total_mb": sm.mem_total_mb,
            "mem_free_mb": sm.mem_free_mb,
            "mem_avail_mb": sm.mem_avail_mb,
            "thermal_celsius": [
                sm.thermal_celsius[i]
                for i in range(min(max(int(sm.thermal_count), 0), 16))
            ],
            "thermal_crit_c": sm.thermal_crit_c,
            "swap_total_mb": sm.swap_total_mb,
            "swap_free_mb": sm.swap_free_mb,
        }
    except OSError:
        return None
    finally:
        os.close(fd)


def set_daemon_state(
    state: int,
    *,
    provider: int | None = None,
    model: str | None = None,
    dev_path: Path = DEV_PATH,
) -> bool:
    """Publish daemon state/provider/model to /dev/jarvis when accessible."""
    model_buf = None
    if model is not None:
        model_buf = (ctypes.c_ubyte * 64)()
        _fill_bytes(model_buf, model)
    fd = _open_rw(dev_path)
    if fd is None:
        return False
    try:
        fcntl.ioctl(fd, IOC_SET_STATE, struct.pack("I", state))
        if provider is not None:
            fcntl.ioctl(fd, IOC_SET_PROVIDER, struct.pack("I", provider))
        if model_buf is not None:
            fcntl.ioctl(fd, IOC_SET_MODEL, model_buf)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def policy_check(server: str, tool: str, path: str = "", dev_path: Path = DEV_PATH) -> tuple[int, bool] | None:
    """Query the kernel jarvis_policy engine; returns (tier, allowed) or None."""
    fd = _open_rw(dev_path)
    if fd is None:
        return None
    try:
        req = JarvisPolicyCheck()
        _fill_bytes(req.server, server)
        _fill_bytes(req.tool, tool)
        if path:
            _fill_bytes(req.path, path)
        fcntl.ioctl(fd, IOC_POLICY_CHECK, req, True)
        return req.tier, bool(req.allowed)
    except OSError:
        return None
    finally:
        os.close(fd)


def policy_add(
    pattern: str,
    tier: int,
    ratelimit_per_min: int = 0,
    path_prefix: str = "",
    dev_path: Path = DEV_PATH,
) -> bool:
    """Add a policy rule to the kernel jarvis_policy engine via JARVIS_IOC_POLICY_ADD."""
    if type(tier) is not int or not JARVIS_POLICY_SAFE <= tier <= JARVIS_POLICY_FORBIDDEN:
        raise ValueError("tier must be a valid JARVIS policy tier")
    if type(ratelimit_per_min) is not int or not 0 <= ratelimit_per_min <= 0xFFFFFFFF:
        raise ValueError("rate limit must fit an unsigned 32-bit integer")
    entry = JarvisPolicyEntry()
    _fill_bytes(entry.pattern, pattern)
    entry.tier = tier
    entry.ratelimit_per_min = ratelimit_per_min
    if path_prefix:
        _fill_bytes(entry.path_prefix, path_prefix)
    fd = _open_rw(dev_path)
    if fd is None:
        return False
    try:
        fcntl.ioctl(fd, IOC_POLICY_ADD, entry, True)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def policy_del(pattern: str, dev_path: Path = DEV_PATH) -> bool:
    """Delete a policy rule matching pattern via JARVIS_IOC_POLICY_DEL."""
    fd = _open_rw(dev_path)
    if fd is None:
        return False
    try:
        buf = (ctypes.c_ubyte * JARVIS_POLICY_PATTERN_LEN)()
        _fill_bytes(buf, pattern)
        fcntl.ioctl(fd, IOC_POLICY_DEL, buf, True)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def policy_reset(dev_path: Path = DEV_PATH) -> bool:
    """Reset the kernel policy table to built-in defaults via JARVIS_IOC_POLICY_RESET."""
    fd = _open_rw(dev_path)
    if fd is None:
        return False
    try:
        fcntl.ioctl(fd, IOC_POLICY_RESET)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def policy_list(sysfs_root: Path = SYSFS_PATH) -> list[dict[str, Any]] | None:
    """Read the current kernel policy table from sysfs policy/policy_table."""
    raw = _read_text(sysfs_root / "policy" / "policy_table")
    if raw is None:
        return None
    rules: list[dict[str, Any]] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) < 4:
            continue
        pattern, tier_name, path_str, rate_str = parts[0], parts[1].lower(), parts[2], parts[3]
        tier = _TIER_NAME_TO_INT.get(tier_name)
        if tier is None:
            continue
        rate_digits = rate_str.removesuffix("/min")
        ratelimit = int(rate_digits) if rate_digits.isdigit() else 0
        rules.append(
            {
                "pattern": pattern,
                "tier": tier,
                "tier_name": _INT_TO_TIER_NAME[tier],
                "path_prefix": "" if path_str == "*" else path_str,
                "ratelimit_per_min": ratelimit,
            }
        )
    return rules




if __name__ == "__main__":
    assert ctypes.sizeof(JarvisStatus) == 144
    assert ctypes.sizeof(JarvisSysmon) == 120
    assert ctypes.sizeof(JarvisPolicyEntry) == 392
    assert ctypes.sizeof(JarvisPolicyCheck) == 520
    assert IOC_STATUS == 0x80904A01
    assert IOC_SET_STATE == 0x40044A02
    assert IOC_SET_MODEL == 0x40404A03
    assert IOC_SET_PROVIDER == 0x40044A08
    assert IOC_SYSMON == 0x80784A0A
    assert IOC_POLICY_ADD == 0x41884A14
    assert IOC_POLICY_DEL == 0x40804A15
    assert IOC_POLICY_CHECK == 0xC2084A16
    assert IOC_POLICY_RESET == 0x00004A17
    print("sysfs:", sysfs_snapshot())
    print("access:", device_access_status())
