"""Focused stability tests for Pillar 5 process supervision fixes."""
from __future__ import annotations

import configparser
import fcntl
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from kernel import workspace_observer
from memory.proactive import cli as proactive_cli
from memory.proactive.runtime import ProactiveRuntime
from scripts import installation
from voice import daemon as voice_daemon
from voice.config import Config

REPO_ROOT = Path(__file__).resolve().parents[1]


def _parse_unit(name: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # preserve systemd key casing
    parser.read(REPO_ROOT / "systemd" / name, encoding="utf-8")
    return parser


def _hold_lock(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def test_systemd_units_restart_limits_and_stop_policies():
    voice = _parse_unit("voice.service")
    assert voice["Unit"]["StartLimitIntervalSec"] == "300"
    assert voice["Unit"]["StartLimitBurst"] == "5"
    assert voice["Service"]["KillMode"] == "control-group"
    assert 10 < int(voice["Service"]["TimeoutStopSec"]) <= 30
    assert voice["Service"]["SendSIGKILL"] == "yes"
    prevent = set(voice["Service"]["RestartPreventExitStatus"].split())
    assert str(os.EX_CONFIG) in prevent
    assert str(os.EX_TEMPFAIL) in prevent

    for name in ("jarvis-followups.service", "jarvis-awareness.service"):
        unit = _parse_unit(name)
        assert unit["Unit"]["StartLimitIntervalSec"] == "300", name
        assert unit["Unit"]["StartLimitBurst"] == "5", name
        assert unit["Unit"]["PartOf"] == "graphical-session.target", name
        assert unit["Service"]["KillMode"] == "mixed", name
        assert unit["Service"]["TimeoutStopSec"] == "10", name
        assert unit["Service"]["SendSIGKILL"] == "yes", name
        assert unit["Install"]["WantedBy"] == "graphical-session.target", name

    awareness_mode = stat.S_IMODE((REPO_ROOT / "systemd" / "jarvis-awareness.service").stat().st_mode)
    assert awareness_mode == 0o644


def test_installation_drops_self_referencing_alias_and_normalizes_mode(tmp_path):
    runtime = tmp_path / "runtime"
    release = runtime / "releases" / "r1"
    systemd_dir = release / "systemd"
    systemd_dir.mkdir(parents=True)
    (runtime / "current").symlink_to(release)

    source_voice = systemd_dir / "voice.service"
    source_voice.write_text(
        "[Unit]\nDescription=Voice\n[Service]\nExecStart=/bin/true\n"
        "[Install]\nAlias=jarvis-voice.service other-alias.service\n",
        encoding="utf-8",
    )
    (systemd_dir / "jarvis-voice.service").symlink_to("voice.service")

    source_awareness = systemd_dir / "jarvis-awareness.service"
    source_awareness.write_text(
        "[Unit]\nDescription=Awareness\n[Service]\nExecStart=/bin/true\n"
        "[Install]\nAlias=jarvis-awareness.service\n",
        encoding="utf-8",
    )
    source_awareness.chmod(0o600)

    units = tmp_path / "units"
    binaries = tmp_path / "bin"
    units.mkdir()
    binaries.mkdir()

    installation.install(runtime, binaries, units, release, fresh=False, new_venv=False)

    installed_voice = units / "jarvis-voice.service"
    assert installed_voice.is_file()
    voice_text = installed_voice.read_text(encoding="utf-8")
    assert "jarvis-voice.service" not in voice_text
    assert "Alias=other-alias.service" in voice_text
    assert stat.S_IMODE(installed_voice.stat().st_mode) == 0o644

    installed_awareness = units / "jarvis-awareness.service"
    awareness_text = installed_awareness.read_text(encoding="utf-8")
    assert "Alias=" not in awareness_text
    assert stat.S_IMODE(installed_awareness.stat().st_mode) == 0o644


def test_install_script_guards_systemd_analyze_verify():
    script = (REPO_ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
    assert "systemd-analyze --user verify" in script
    assert 'if [[ -z "${JARVIS_INSTALL_HOME:-}" ]]' in script
    guard_idx = script.index('if [[ -z "${JARVIS_INSTALL_HOME:-}" ]]')
    verify_idx = script.index("systemd-analyze --user verify")
    assert guard_idx < verify_idx


def test_voice_daemon_malformed_config_returns_ex_config(tmp_path, monkeypatch, capsys):
    cfg_dir = tmp_path / "config" / "jarvis-voice"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "config.toml").write_text("not = [valid toml", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))

    rc = voice_daemon.main()
    assert rc == os.EX_CONFIG
    assert rc == 78
    assert "Voice config error:" in capsys.readouterr().err


def test_voice_daemon_invalid_control_config_returns_ex_config(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    bad_cfg = Config(control={"unsupported_key": True})
    monkeypatch.setattr(voice_daemon, "load_config", lambda: bad_cfg)

    rc = voice_daemon.main()
    assert rc == os.EX_CONFIG
    assert rc == 78
    assert "Voice config error:" in capsys.readouterr().err


def test_voice_daemon_duplicate_instance_lock_rejected(tmp_path, monkeypatch, capsys):
    run_dir = tmp_path / "run"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    monkeypatch.setattr(voice_daemon, "load_config", lambda: Config())

    fd = _hold_lock(run_dir / "jarvis" / "voice.lock")
    try:
        rc = voice_daemon.main()
        assert rc == os.EX_TEMPFAIL
        assert "already running" in capsys.readouterr().err
    finally:
        os.close(fd)


def test_proactive_serve_duplicate_lock_exits_cleanly(tmp_path, capsys):
    run_dir = tmp_path / "run"
    runtime = ProactiveRuntime(tmp_path / "state", runtime_dir=run_dir)
    args = SimpleNamespace(quiet_hours="", timezone="UTC", desktop_notify=False, interval=5)

    fd = _hold_lock(run_dir / "proactive-followups.lock")
    try:
        rc = proactive_cli._serve(runtime, args)
        assert rc == 0
        assert "already running" in capsys.readouterr().err
    finally:
        os.close(fd)


def test_proactive_serve_sigterm_stops_promptly_and_releases_lock(tmp_path):
    run_dir = tmp_path / "run"
    state_dir = tmp_path / "state"
    env = dict(os.environ, XDG_RUNTIME_DIR=str(run_dir), JARVIS_PROACTIVE_QUIET_HOURS="")
    cmd = [
        sys.executable,
        "-m",
        "memory.proactive.cli",
        "--root",
        str(state_dir),
        "--runtime-dir",
        str(run_dir),
        "serve",
        "--interval",
        "60",
    ]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    lock_path = run_dir / "proactive-followups.lock"
    try:
        deadline = time.monotonic() + 5.0
        while not lock_path.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert lock_path.exists(), "proactive serve did not acquire lock"
        time.sleep(0.2)
        started = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        stdout, stderr = proc.communicate(timeout=5.0)
        elapsed = time.monotonic() - started
        assert proc.returncode == 0, f"stderr={stderr!r} stdout={stdout!r}"
        assert elapsed < 3.0, f"SIGTERM shutdown took too long: {elapsed:.2f}s"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)

    # Lock must be released cleanly so a new instance can acquire it immediately.
    fd = os.open(lock_path, os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)


def test_workspace_observer_flock_rejects_duplicate_without_unlinking_socket(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_observer, "awareness_root", lambda: tmp_path)
    sock_path = tmp_path / "workspace.sock"
    sock_path.write_text("sentinel", encoding="utf-8")

    fd = _hold_lock(tmp_path / "workspace.lock")
    try:
        with pytest.raises(RuntimeError, match="observer already running"):
            workspace_observer.serve()
        # Lock rejection must happen before probing/unlinking workspace.sock.
        assert sock_path.read_text(encoding="utf-8") == "sentinel"
        # main(['run']) exits cleanly so Restart=on-failure does not loop.
        with patch.object(sys, "argv", ["workspace_observer", "run"]):
            workspace_observer.main()
    finally:
        os.close(fd)


def test_proactive_serve_syncs_legacy_followups_each_iteration(tmp_path):
    run_dir = tmp_path / "run"
    calls = []

    class FakeRuntime:
        runtime_dir = run_dir

        def sync_legacy_followups(self):
            calls.append("sync")
            return 0

        def source_list(self):
            calls.append("sources")
            return []

        def tick(self, quiet=None, desktop_notify=False):
            calls.append("tick")
            os.kill(os.getpid(), signal.SIGTERM)
            return []

    args = SimpleNamespace(quiet_hours="", timezone="UTC", desktop_notify=False, interval=5)
    assert proactive_cli._serve(FakeRuntime(), args) == 0
    assert calls == ["sync", "sources", "tick"]


def test_proactive_serve_releases_lock_on_startup_errors(tmp_path, monkeypatch):
    run_dir = tmp_path / "run"
    runtime = ProactiveRuntime(tmp_path / "state", runtime_dir=run_dir)
    lock_path = run_dir / "proactive-followups.lock"

    # Invalid quiet-hours must fail before acquiring the lock.
    bad_args = SimpleNamespace(quiet_hours="25:00-06:00", timezone="UTC", desktop_notify=False, interval=5)
    with pytest.raises(ValueError):
        proactive_cli._serve(runtime, bad_args)
    assert not lock_path.exists()

    # Pipe failure after acquiring the lock must unlock and close lock_fd.
    good_args = SimpleNamespace(quiet_hours="", timezone="UTC", desktop_notify=False, interval=5)
    monkeypatch.setattr(proactive_cli.os, "pipe", lambda: (_ for _ in ()).throw(OSError("pipe failed")))
    with pytest.raises(OSError, match="pipe failed"):
        proactive_cli._serve(runtime, good_args)

    fd = os.open(lock_path, os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)
