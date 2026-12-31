"""Checks for the linux-jarvisos kernel driver interface (kernel/jarvis_dev.py)."""
import ctypes
import os
import pytest
from unittest.mock import patch

from kernel import jarvis_dev


def test_uapi_struct_sizes_and_ioctls():
    assert ctypes.sizeof(jarvis_dev.JarvisStatus) == 144
    assert ctypes.sizeof(jarvis_dev.JarvisSysmon) == 120
    assert ctypes.sizeof(jarvis_dev.JarvisPolicyEntry) == 392
    assert ctypes.sizeof(jarvis_dev.JarvisPolicyCheck) == 520

    assert jarvis_dev.JarvisPolicyEntry.pattern.offset == 0
    assert jarvis_dev.JarvisPolicyEntry.tier.offset == 128
    assert jarvis_dev.JarvisPolicyEntry.ratelimit_per_min.offset == 132
    assert jarvis_dev.JarvisPolicyEntry.path_prefix.offset == 136

    assert jarvis_dev.IOC_STATUS == 0x80904A01
    assert jarvis_dev.IOC_SET_STATE == 0x40044A02
    assert jarvis_dev.IOC_SET_MODEL == 0x40404A03
    assert jarvis_dev.IOC_SET_PROVIDER == 0x40044A08
    assert jarvis_dev.IOC_SYSMON == 0x80784A0A
    assert jarvis_dev.IOC_POLICY_ADD == 0x41884A14
    assert jarvis_dev.IOC_POLICY_DEL == 0x40804A15
    assert jarvis_dev.IOC_POLICY_CHECK == 0xC2084A16
    assert jarvis_dev.IOC_POLICY_RESET == 0x00004A17


def test_fill_bytes_rejects_truncation_and_preserves_utf8_boundaries():
    buf = (ctypes.c_ubyte * 8)(*([ord("Z")] * 8))
    jarvis_dev._fill_bytes(buf, "ab")
    assert bytes(buf) == b"ab\x00\x00\x00\x00\x00\x00"

    with pytest.raises(ValueError):
        jarvis_dev._fill_bytes(buf, "01234567")

    empty = (ctypes.c_ubyte * 0)()
    with pytest.raises(ValueError):
        jarvis_dev._fill_bytes(empty, "")

    utf8_buf = (ctypes.c_ubyte * 8)()
    jarvis_dev._fill_bytes(utf8_buf, "€€")
    assert bytes(utf8_buf) == b"\xe2\x82\xac\xe2\x82\xac\x00\x00"
    assert jarvis_dev._cstr(utf8_buf) == "€€"

    one_byte_buf = (ctypes.c_ubyte * 1)()
    with pytest.raises(ValueError):
        jarvis_dev._fill_bytes(one_byte_buf, "€")


def test_sysfs_snapshot_rejects_malformed_and_overflowing_integers(tmp_path):
    (tmp_path / "pending").write_text("4294967296")
    sysmon = tmp_path / "sysmon"
    sysmon.mkdir()
    (sysmon / "thermal").write_text("42 --1 -5 " + "9" * 5000)
    (sysmon / "cpu_count").write_text("--1")

    snapshot = jarvis_dev.sysfs_snapshot(tmp_path)
    assert snapshot["thermal_celsius"] == [42, -5]
    assert snapshot["cpu_count"] is None
    assert snapshot["pending"] is None


def test_read_only_ioctls_open_read_only_and_device_open_rejects_symlinks(tmp_path):
    target = tmp_path / "device"
    target.touch()
    symlink = tmp_path / "jarvis"
    symlink.symlink_to(target)

    assert jarvis_dev._open_ro(symlink) is None
    assert jarvis_dev._open_rw(symlink) is None
    access = jarvis_dev.device_access_status(symlink, tmp_path / "sysfs")
    assert access["accessible"] is False

    with patch("os.open", return_value=42) as mock_open, \
         patch("os.close"), \
         patch("fcntl.ioctl", return_value=0):
        assert jarvis_dev.ioctl_status(target) is not None
        assert jarvis_dev.ioctl_sysmon(target) is not None
    assert all(args[0][1] & os.O_ACCMODE == os.O_RDONLY for args in mock_open.call_args_list)
    assert all(args[0][1] & os.O_NOFOLLOW for args in mock_open.call_args_list)


def test_sysfs_snapshot_parses_sysfs_tree(tmp_path):
    sysmon = tmp_path / "sysmon"
    sysmon.mkdir()
    (tmp_path / "state").write_text("idle\n")
    (tmp_path / "model").write_text("gemini-live\n")
    (tmp_path / "pending").write_text("2\n")
    (sysmon / "cpu_count").write_text("12\n")
    (sysmon / "cpu_load").write_text("325\n")
    (sysmon / "mem_avail").write_text("4096\n")
    (sysmon / "mem_total").write_text("7611\n")
    (sysmon / "thermal").write_text("55 61\n")
    (sysmon / "thermal_crit").write_text("100\n")

    snap = jarvis_dev.sysfs_snapshot(tmp_path)
    assert snap == {
        "state": "idle",
        "model": "gemini-live",
        "pending": 2,
        "cpu_count": 12,
        "cpu_load_1min": 325,
        "mem_avail_mb": 4096,
        "mem_total_mb": 7611,
        "thermal_celsius": [55, 61],
        "thermal_crit_c": 100,
    }


def test_policy_list_parses_sysfs_policy_table(tmp_path):
    assert jarvis_dev.policy_list(tmp_path) is None

    policy_dir = tmp_path / "policy"
    policy_dir.mkdir()
    (policy_dir / "policy_table").write_text(
        "*:*                                       forbidden     /etc          0/min\n"
        "FileSystemMCP:read_file                   safe          *             0/min\n"
        "ShellMCP:run_command                      dangerous     *             20/min\n"
        "*:*                                       elevated      *             60/min\n",
        encoding="utf-8",
    )

    rules = jarvis_dev.policy_list(tmp_path)
    assert rules == [
        {
            "pattern": "*:*",
            "tier": jarvis_dev.JARVIS_POLICY_FORBIDDEN,
            "tier_name": "forbidden",
            "path_prefix": "/etc",
            "ratelimit_per_min": 0,
        },
        {
            "pattern": "FileSystemMCP:read_file",
            "tier": jarvis_dev.JARVIS_POLICY_SAFE,
            "tier_name": "safe",
            "path_prefix": "",
            "ratelimit_per_min": 0,
        },
        {
            "pattern": "ShellMCP:run_command",
            "tier": jarvis_dev.JARVIS_POLICY_DANGEROUS,
            "tier_name": "dangerous",
            "path_prefix": "",
            "ratelimit_per_min": 20,
        },
        {
            "pattern": "*:*",
            "tier": jarvis_dev.JARVIS_POLICY_ELEVATED,
            "tier_name": "elevated",
            "path_prefix": "",
            "ratelimit_per_min": 60,
        },
    ]


def test_policy_ioctls_handle_zero_return_and_oserror(tmp_path):
    fake_dev = tmp_path / "jarvis"

    calls = []

    def fake_ioctl(fd, req, arg=None, mutate=False):
        calls.append((fd, req, arg))
        if req == jarvis_dev.IOC_POLICY_CHECK and arg is not None:
            arg.tier = jarvis_dev.JARVIS_POLICY_DANGEROUS
            arg.allowed = 1
        return 0

    with patch("os.open", return_value=42) as mock_open, \
         patch("os.close") as mock_close, \
         patch("fcntl.ioctl", side_effect=fake_ioctl):
        assert jarvis_dev.policy_add("ShellMCP:*", jarvis_dev.JARVIS_POLICY_DANGEROUS, 10, "/etc", dev_path=fake_dev) is True
        assert jarvis_dev.policy_del("ShellMCP:*", dev_path=fake_dev) is True
        assert jarvis_dev.policy_reset(dev_path=fake_dev) is True
        assert jarvis_dev.policy_check("ShellMCP", "run_command", "/tmp/a", dev_path=fake_dev) == (
            jarvis_dev.JARVIS_POLICY_DANGEROUS,
            True,
        )
        assert mock_open.call_count == 4
        assert mock_close.call_count == 4

    assert calls[0][1] == jarvis_dev.IOC_POLICY_ADD
    assert jarvis_dev._cstr(calls[0][2].pattern) == "ShellMCP:*"
    assert jarvis_dev._cstr(calls[0][2].path_prefix) == "/etc"
    assert calls[0][2].tier == jarvis_dev.JARVIS_POLICY_DANGEROUS
    assert calls[0][2].ratelimit_per_min == 10
    assert calls[1][1] == jarvis_dev.IOC_POLICY_DEL
    assert calls[2][1] == jarvis_dev.IOC_POLICY_RESET
    assert calls[3][1] == jarvis_dev.IOC_POLICY_CHECK

    with patch("os.open", return_value=99), \
         patch("os.close") as mock_close, \
         patch("fcntl.ioctl", side_effect=OSError("bad ioctl")):
        assert jarvis_dev.policy_add("ShellMCP:*", 2, 10, dev_path=fake_dev) is False
        assert jarvis_dev.policy_del("ShellMCP:*", dev_path=fake_dev) is False
        assert jarvis_dev.policy_reset(dev_path=fake_dev) is False
        assert jarvis_dev.policy_check("ShellMCP", "run_command", dev_path=fake_dev) is None
        assert mock_close.call_count == 4


def test_sysmon_bounds_and_policy_add_rejects_invalid_numeric_inputs(tmp_path):
    fake_dev = tmp_path / "jarvis"
    captured = []

    def fake_ioctl(fd, req, arg=None, mutate=False):
        if req == jarvis_dev.IOC_SYSMON:
            arg.thermal_count = 99
            for i in range(16):
                arg.thermal_celsius[i] = 40 + i
        elif req == jarvis_dev.IOC_POLICY_ADD:
            captured.append((arg.tier, arg.ratelimit_per_min))
        return 0

    with patch("os.open", return_value=7), \
         patch("os.close"), \
         patch("fcntl.ioctl", side_effect=fake_ioctl):
        snap = jarvis_dev.ioctl_sysmon(dev_path=fake_dev)
        assert snap is not None
        assert len(snap["thermal_celsius"]) == 16
        assert jarvis_dev.policy_add("A:b", jarvis_dev.JARVIS_POLICY_SAFE, 0, dev_path=fake_dev)
        assert jarvis_dev.policy_add("A:b", jarvis_dev.JARVIS_POLICY_FORBIDDEN, 0xFFFFFFFF, dev_path=fake_dev)

    assert captured == [
        (jarvis_dev.JARVIS_POLICY_SAFE, 0),
        (jarvis_dev.JARVIS_POLICY_FORBIDDEN, 0xFFFFFFFF),
    ]

    with patch("os.open") as mock_open, patch("fcntl.ioctl") as mock_ioctl:
        for tier, rate in ((-1, 0), (4, 0), (True, 0), (0, -1), (0, 0x1_0000_0000), (0, 1.5)):
            with pytest.raises(ValueError):
                jarvis_dev.policy_add("A:b", tier, rate, dev_path=fake_dev)
        mock_open.assert_not_called()
        with pytest.raises(ValueError):
            jarvis_dev.policy_add("x" * jarvis_dev.JARVIS_POLICY_PATTERN_LEN, 1, dev_path=fake_dev)
        with pytest.raises(ValueError):
            jarvis_dev.policy_add("A:b", 1, path_prefix="x" * jarvis_dev.JARVIS_PATH_LEN, dev_path=fake_dev)
        mock_ioctl.assert_not_called()


def test_missing_or_unprivileged_device_fails_gracefully(tmp_path):
    missing = tmp_path / "no_jarvis"
    assert jarvis_dev.sysfs_snapshot(missing) is None
    assert jarvis_dev.policy_list(missing) is None
    assert jarvis_dev.ioctl_status(missing) is None
    assert jarvis_dev.ioctl_sysmon(missing) is None
    assert jarvis_dev.set_daemon_state(jarvis_dev.JARVIS_STATE_IDLE, dev_path=missing) is False
    assert jarvis_dev.policy_check("FileSystemMCP", "read_file", dev_path=missing) is None
    assert jarvis_dev.policy_add("ShellMCP:*", 2, dev_path=missing) is False
    assert jarvis_dev.policy_del("ShellMCP:*", dev_path=missing) is False
    assert jarvis_dev.policy_reset(dev_path=missing) is False

    fake_dev = tmp_path / "jarvis"
    fake_dev.touch()
    with patch("os.open", side_effect=PermissionError("denied")):
        access = jarvis_dev.device_access_status(fake_dev, tmp_path)
        assert access["device_exists"] is True
        assert access["accessible"] is False
        assert access["error"] == "permission_denied"


def test_set_daemon_state_rejects_model_overflow_before_any_ioctl(tmp_path):
    fake_dev = tmp_path / "jarvis"
    with patch("os.open") as mock_open, patch("fcntl.ioctl") as mock_ioctl:
        with pytest.raises(ValueError):
            jarvis_dev.set_daemon_state(1, model="a" * 62 + "€", dev_path=fake_dev)
    mock_open.assert_not_called()
    mock_ioctl.assert_not_called()
