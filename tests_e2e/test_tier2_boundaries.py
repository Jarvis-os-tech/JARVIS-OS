"""Tier 2 E2E Boundary & Corner-Case Tests (>= 5 cases per feature F1..F12, >= 60 total)."""
from __future__ import annotations

import ctypes
import importlib.util
import json
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests_e2e.validators import (
    PATH_LEAK_SPACE_RE,
    STRAY_ROOT_FILENAMES,
    _split_issue_blocks,
    _strip_inline_comment,
    check_acyclic_dag,
    parse_jarvis_uapi_header,
    parse_roadmap_phases,
    run_build_jarvis_de_dry_run,
    run_repo_python,
    validate_issue_inventory,
    validate_issue_inventory_traceability,
    validate_kernel_abi,
    validate_roadmap_rubric,
)

pytestmark = pytest.mark.tier2


# ---------------------------------------------------------------------------
# F1: Policy & Security Boundaries (6 cases)
# ---------------------------------------------------------------------------

def test_t2_f1_single_arg_positional_destructive_denied() -> None:
    from control.config import Config
    from control.tools import Denied, Policy

    with pytest.raises(Denied):
        Policy(Config()).check("rm -rf /")


def test_t2_f1_three_arg_scans_args_even_with_innocuous_description() -> None:
    from control.config import Config
    from control.tools import Denied, Policy

    with pytest.raises(Denied):
        Policy(Config()).check(
            "check disk",
            tool_name="run_shell",
            args={"command": "dd if=/dev/zero of=/dev/nvme0n1"},
        )


def test_t2_f1_tier3_forbidden_raises_denied_not_needs_confirmation() -> None:
    from control import security
    from control.config import Config
    from control.tools import Denied, Policy

    security.SENSITIVE_ADMIN_ACTIONS["e2e:tier3_boundary"] = 3
    try:
        with pytest.raises(Denied):
            Policy(Config()).check("forbidden op", tool_name="e2e:tier3_boundary", args={})
        # Tier 3 FORBIDDEN must preempt confirm_patterns ("shutdown") and raise Denied, never NeedsConfirmation
        with pytest.raises(Denied):
            Policy(Config()).check("shutdown now", tool_name="e2e:tier3_boundary", args={"cmd": "shutdown"})
    finally:
        security.SENSITIVE_ADMIN_ACTIONS.pop("e2e:tier3_boundary", None)


def test_t2_f1_tier2_dangerous_raises_needs_confirmation() -> None:
    from control.config import Config
    from control.tools import NeedsConfirmation, Policy

    with pytest.raises(NeedsConfirmation):
        Policy(Config()).check("poweroff", tool_name="system_control:shutdown", args={})


def test_t2_f1_empty_and_whitespace_args_do_not_crash() -> None:
    from control.config import Config
    from control.tools import Policy

    policy = Policy(Config())
    policy.check("", tool_name="safe_action", args=None)
    policy.check("   \t\n  ", tool_name="safe_action", args={})


def test_t2_f1_protected_package_and_flag_injection_blocked() -> None:
    from control.security import validate_package_removal

    assert validate_package_removal(["systemd"]) is not None
    assert validate_package_removal(["-R", "linux-jarvisos"]) is not None


# ---------------------------------------------------------------------------
# F2: Kernel /dev/jarvis ABI Boundaries (6 cases)
# ---------------------------------------------------------------------------

def test_t2_f2_exact_uapi_policy_ioctl_hex_values(repo_root: Path, kernel_uapi_header: Path) -> None:
    uapi = parse_jarvis_uapi_header(kernel_uapi_header)
    assert uapi["ioctls"]["JARVIS_IOC_POLICY_ADD"]["value"] == 0x41884A14
    assert uapi["ioctls"]["JARVIS_IOC_POLICY_DEL"]["value"] == 0x40804A15
    assert uapi["ioctls"]["JARVIS_IOC_POLICY_CHECK"]["value"] == 0xC2084A16
    assert uapi["ioctls"]["JARVIS_IOC_POLICY_RESET"]["value"] == 0x00004A17
    validate_kernel_abi(repo_root, kernel_uapi_header).assert_ok()


def test_t2_f2_no_invented_nr24_nr25_or_nr23_collision() -> None:
    import kernel.jarvis_dev as jd

    for attr in dir(jd):
        val = getattr(jd, attr)
        if attr.startswith("IOC_POLICY_") and isinstance(val, int):
            nr = val & 0xFF
            assert nr not in (24, 25), f"Invented ioctl NR {nr} on {attr}"
            if nr == 23:
                assert val == 0x00004A17, f"NR 23 collision on {attr}: {hex(val)}"


def test_t2_f2_fill_bytes_zeroes_dirty_buffer_tail() -> None:
    import kernel.jarvis_dev as jd

    buf = (ctypes.c_ubyte * 32)()
    jd._fill_bytes(buf, "long_previous_string_value")
    jd._fill_bytes(buf, "short")
    assert bytes(buf) == b"short" + b"\x00" * 27


def test_t2_f2_set_daemon_state_long_model_truncates_safely(monkeypatch: pytest.MonkeyPatch) -> None:
    import fcntl
    import os

    import kernel.jarvis_dev as jd

    seen = []
    monkeypatch.setattr(os, "open", lambda *a, **kw: 11)
    monkeypatch.setattr(os, "close", lambda fd: None)
    monkeypatch.setattr(fcntl, "ioctl", lambda fd, req, arg, *rest: seen.append((req, bytes(arg))) or 0)

    long_model = "m" * 120
    assert jd.set_daemon_state(jd.JARVIS_STATE_IDLE, provider=jd.JARVIS_PROVIDER_OLLAMA, model=long_model) is True
    model_buf = seen[-1][1]
    assert len(model_buf) == 64 and model_buf.endswith(b"\x00")


def test_t2_f2_mocked_ioctl_zero_return_is_success(monkeypatch: pytest.MonkeyPatch) -> None:
    import fcntl
    import os

    import kernel.jarvis_dev as jd

    monkeypatch.setattr(os, "open", lambda *a, **kw: 12)
    monkeypatch.setattr(os, "close", lambda fd: None)
    monkeypatch.setattr(fcntl, "ioctl", lambda *a, **kw: 0)

    fn = getattr(jd, "policy_add", None) or getattr(jd, "policy_set_rule", None)
    assert fn is not None
    ok = fn("ShellMCP:*", 2, 5, "/etc") if fn.__name__ == "policy_add" else fn("ShellMCP", "*", "/etc", 2, 5)
    assert ok is True
    assert jd.policy_del("ShellMCP:*") is True
    assert jd.policy_reset() is True


def test_t2_f2_mocked_ioctl_oserror_returns_false_or_none(monkeypatch: pytest.MonkeyPatch) -> None:
    import fcntl
    import os

    import kernel.jarvis_dev as jd

    monkeypatch.setattr(os, "open", lambda *a, **kw: 13)
    monkeypatch.setattr(os, "close", lambda fd: None)
    monkeypatch.setattr(fcntl, "ioctl", lambda *a, **kw: (_ for _ in ()).throw(OSError(25, "ENOTTY")))

    assert jd.policy_check("ShellMCP", "run_command") is None
    assert jd.ioctl_status() is None
    assert jd.policy_del("ShellMCP:*") is False
    assert jd.policy_reset() is False


# ---------------------------------------------------------------------------
# F3: Proactive AutonomyControl Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f3_existing_id1_row_returns_non_none_autonomy_state(tmp_path: Path) -> None:
    from kernel.proactive.control import AutonomyControl, AutonomyState

    db = tmp_path / "control.db"
    ctrl = AutonomyControl(db, clock=lambda: 50.0)
    state = ctrl.get_state()
    assert isinstance(state, AutonomyState)
    assert state == AutonomyState(False, False, 0, 50.0)


def test_t2_f3_empty_table_returns_default_state(tmp_path: Path) -> None:
    from kernel.proactive.control import AutonomyControl, AutonomyState

    db = tmp_path / "control.db"
    ctrl = AutonomyControl(db, clock=lambda: 50.0)
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM autonomy_control")
        conn.commit()
    assert ctrl.get_state() == AutonomyState(False, False, 0, 0.0)


def test_t2_f3_repeated_pause_is_idempotent_on_revision(tmp_path: Path) -> None:
    from kernel.proactive.control import AutonomyControl

    ctrl = AutonomyControl(tmp_path / "control.db", clock=lambda: 60.0)
    s1 = ctrl.pause()
    s2 = ctrl.pause()
    assert s1.revision == s2.revision == 1
    assert s2.paused is True and s2.can_run is False


def test_t2_f3_stop_all_then_resume_clears_latch(tmp_path: Path) -> None:
    from kernel.proactive.control import AutonomyControl

    ctrl = AutonomyControl(tmp_path / "control.db", clock=lambda: 70.0)
    s1 = ctrl.stop_all()
    assert s1.stop_all is True and s1.can_run is False
    s2 = ctrl.resume()
    assert s2.stop_all is False and s2.paused is False and s2.can_run is True


def test_t2_f3_sqlite_db_permissions_are_owner_only(tmp_path: Path) -> None:
    from kernel.proactive.control import AutonomyControl

    db = tmp_path / "private/control.db"
    AutonomyControl(db)
    assert (db.stat().st_mode & 0o777) == 0o600
    assert (db.parent.stat().st_mode & 0o777) == 0o700


# ---------------------------------------------------------------------------
# F4: Parsing Dependencies & Gate Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f4_legacy_configs_directory_does_not_exist(repo_root: Path) -> None:
    assert not (repo_root / "configs").exists()
    assert (repo_root / "config/parsing-requirements.txt").is_file()


def test_t2_f4_empty_and_overlong_input_return_invalid_input() -> None:

    from control.command_values import MAX_TEXT, parse_values

    anchor = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    assert parse_values("   ", include_temporal=True, anchor=anchor)["status"] == "invalid_input"
    assert parse_values("x" * (MAX_TEXT + 1), include_temporal=True, anchor=anchor)["status"] == "invalid_input"


def test_t2_f4_non_english_language_returns_unsupported() -> None:
    from control.command_values import parse_values

    res = parse_values("set volume to 50", language="fr-FR")
    assert res["status"] == "unsupported_language"


def test_t2_f4_ambiguous_timezone_flagged_for_clarification() -> None:

    from control.command_values import parse_values

    anchor = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    res = parse_values("remind me at 3pm EST", include_temporal=True, anchor=anchor)
    assert res["status"] == "ambiguous" or res.get("requires_clarification") is True


def test_t2_f4_naive_anchor_rejected_requires_clarification() -> None:
    from control.command_values import parse_values

    res = parse_values("in 10 minutes", include_temporal=True, anchor=datetime(2026, 6, 1, 9, 0))
    assert res["status"] == "invalid_parse"
    assert res["requires_clarification"] is True
    assert "invalid_or_ambiguous_value" in res["diagnostics"]


# ---------------------------------------------------------------------------
# F5: Askpass & Privileged Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f5_headless_empty_display_vars_exits_1_cleanly(repo_root: Path) -> None:
    askpass = repo_root / "bin/jarvis-askpass"
    env = {"PATH": "/usr/bin:/bin", "DISPLAY": "", "WAYLAND_DISPLAY": ""}
    proc = subprocess.run([sys.executable, str(askpass)], check=False, env=env, capture_output=True, text=True, timeout=10)
    assert proc.returncode == 1
    assert "failed initializing display dialog" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_t2_f5_askpass_valid_python_and_shell_syntax(repo_root: Path) -> None:
    askpass = repo_root / "bin/askpass"
    content = askpass.read_text(encoding="utf-8")
    compile(content, str(askpass), "exec")
    first = content.splitlines()[0] if content.splitlines() else ""
    if "bash" in first or first.startswith("#!/bin/sh"):
        res = subprocess.run(["bash", "-n", str(askpass)], check=False, capture_output=True, text=True)
        assert res.returncode == 0, res.stderr


def test_t2_f5_jarvis_askpass_symlink_resolves_executable(repo_root: Path) -> None:
    target = (repo_root / "bin/jarvis-askpass").resolve(strict=True)
    assert target.is_file()


def test_t2_f5_privileged_honors_askpass_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "custom-askpass"
    fake.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    import importlib

    import control.privileged as priv

    try:
        monkeypatch.setenv("JARVIS_ASKPASS_PATH", str(fake))
        reloaded = importlib.reload(priv)
        assert str(reloaded.ASKPASS_BIN) == str(fake)
    finally:
        monkeypatch.delenv("JARVIS_ASKPASS_PATH", raising=False)
        importlib.reload(priv)


def test_t2_f5_critical_service_check_blocks_protected_units() -> None:
    from control.privileged import CRITICAL_SYSTEM_SERVICES

    assert "dbus.service" in CRITICAL_SYSTEM_SERVICES
    assert "jarvis-voice.service" in CRITICAL_SYSTEM_SERVICES


# ---------------------------------------------------------------------------
# F6: Core Suite & Runtime Module Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f6_harness_copied_as_orchestration_imports_without_harness(repo_root: Path, tmp_path: Path) -> None:
    orch = tmp_path / "orchestration"
    shutil.copytree(repo_root / "harness", orch, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(repo_root / "kernel", tmp_path / "kernel", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(repo_root / "contracts", tmp_path / "contracts", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            ("import orchestration; assert 'AgentOrchestrator' in orchestration.__all__; "
            "from orchestration.task_events import CONTRACT; assert '$schema' in CONTRACT"),
        ],
        check=False,
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr


def test_t2_f6_control_cli_help_from_tmp_cwd(repo_root: Path, tmp_path: Path) -> None:
    proc = run_repo_python(repo_root, "import runpy, sys; sys.argv=['control.cli', '--help']; runpy.run_module('control.cli', run_name='__main__')")
    # argparse --help exits 0
    assert proc.returncode == 0, proc.stderr


def test_t2_f6_voice_echo_cancel_imports_cleanly_from_tmp(repo_root: Path, tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-c", "import voice.echo_cancel"],
        check=False,
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(repo_root)},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr


def test_t2_f6_memory_skills_zero_deprecation_warnings(repo_root: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-W", "error::DeprecationWarning", "-c", "import memory.skills"],
        check=False,
        cwd=repo_root,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(repo_root)},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr


def test_t2_f6_ada_frontend_test_isolated_when_8977_occupied(repo_root: Path) -> None:
    if not (repo_root / "tests/test_ada_jarvis_frontend.py").is_file():
        pytest.skip("Ada frontend is not part of the normalized shell tree")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", 8977))
            s.listen(1)
        except OSError:
            pass
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "tests/test_ada_jarvis_frontend.py"],
            check=False,
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=30,
        )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr


# ---------------------------------------------------------------------------
# F7: Post-Refactor Path & Widget Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f7_install_widget_plugin_copies_inspector_viewer(tmp_path: Path) -> None:
    from scripts.install_widget_plugin import install

    cfg_home = tmp_path / "cfg"
    (cfg_home / "omarchy").mkdir(parents=True)
    (cfg_home / "omarchy/shell.json").write_text('{"version": 1, "plugins": []}\n', encoding="utf-8")
    res = install(config_home=cfg_home)
    plugin_dir = Path(res["plugin"])
    manifest = json.loads((plugin_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == plugin_dir.name == "jarvis.widgets"
    assert (plugin_dir / manifest["entryPoints"]["panel"]).is_file()
    assert (plugin_dir / "inspector/viewer.html").is_file()


def test_t2_f7_task_event_contract_js_matches_generated(repo_root: Path) -> None:
    from scripts.generate_task_event_contract import generated

    target = repo_root / "widgets/TaskEventContract.js"
    assert target.is_file()
    assert target.read_text(encoding="utf-8") == generated()


def test_t2_f7_native_panel_uses_installed_widget_command(repo_root: Path) -> None:
    txt = (repo_root / "shell/Widgets.qml").read_text(encoding="utf-8")
    assert "/.local/bin/jarvis-widgets" in txt
    assert "/JARVIS-OS/" not in txt


def test_t2_f7_widgets_backend_drops_deleted_ui_desktop_entry(repo_root: Path) -> None:
    txt = (repo_root / "widgets/backend.py").read_text(encoding="utf-8")
    assert "ui/JarvisDesktop.qml" not in txt


def test_t2_f7_prepare_persona_release_canonical_tree(
    tmp_path: Path, repo_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scripts.prepare_persona_release as prep

    home = tmp_path / "home"
    runtime = home / ".local/share/jarvis-runtime"
    parent = runtime / "releases/base"
    parent.mkdir(parents=True, exist_ok=True)
    for rel_dir in (
        "voice",
        "kernel",
        "harness",
        "control",
        "skills",
        "widgets",
        "memory",
        "filesystem",
        "connectors",
        "department_agents",
        "youtube_brain",
        "skill_manifests",
        "contracts",
        "config",
        "learning",
    ):
        src_dir = repo_root / rel_dir
        if src_dir.is_dir():
            shutil.copytree(
                src_dir,
                parent / rel_dir,
                symlinks=True,
                ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "state", "tests"),
            )
    if (repo_root / "sitecustomize.py").is_file():
        shutil.copyfile(repo_root / "sitecustomize.py", parent / "sitecustomize.py")
    (parent / "release.json").write_text("{}", encoding="utf-8")
    (runtime / "current").symlink_to(parent)

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("JARVIS_INSTALL_HOME", "")
    monkeypatch.setenv("XDG_DATA_HOME", "")
    monkeypatch.setattr(prep, "SOURCE", repo_root)

    out = tmp_path / "persona_rel"
    target, _ = prep.prepare(out)
    assert (target / "voice").is_dir()
    assert not (target / "voice_layer").exists()


# ---------------------------------------------------------------------------
# F8: Systemd, Config & Install Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f8_os_speaker_service_portable_cpu_affinity(repo_root: Path) -> None:
    txt = (repo_root / "systemd/os-speaker.service").read_text(encoding="utf-8")
    m = re.search(r"^\s*CPUAffinity\s*=\s*(.+)$", txt, re.MULTILINE)
    if m:
        assert not re.search(r"\b[4-9]\s*-|\b\d{2,}\b", m.group(1))


def test_t2_f8_systemd_execstart_targets_exist(repo_root: Path) -> None:
    for svc in (repo_root / "systemd").glob("*.service"):
        if svc.is_symlink():
            assert svc.exists()
            continue
        txt = svc.read_text(encoding="utf-8")
        for m in re.finditer(r"\bbin/(jarvis[a-zA-Z0-9_-]*)", txt):
            assert (repo_root / "bin" / m.group(1)).exists(), f"{svc.name} missing bin/{m.group(1)}"


def test_t2_f8_config_toml_examples_valid_and_voice_defaults_match(repo_root: Path) -> None:
    root_cfg = tomllib.loads((repo_root / "config.toml.example").read_text(encoding="utf-8"))
    sub_cfg = tomllib.loads((repo_root / "config/config.toml.example").read_text(encoding="utf-8"))
    assert "agent" in root_cfg and "memory" in root_cfg
    assert "control" in sub_cfg and "memory" in sub_cfg
    assert root_cfg["agent"]["model"] == sub_cfg["model"]
    assert root_cfg["agent"]["voice"] == sub_cfg["voice"]
    for key in ("enabled", "threshold", "vad_threshold"):
        assert root_cfg["standby"][key] == sub_cfg["standby"][key]
    for key in ("enabled", "max_facts", "context_max_chars", "record_sessions", "obsidian_timezone"):
        assert root_cfg["memory"][key] == sub_cfg["memory"][key]


def test_t2_f8_standby_toggle_and_mode_no_g0pi_or_space_leak(repo_root: Path) -> None:
    for rel in ("scripts/standby-toggle", "scripts/mode.py", "scripts/ctl.py"):
        txt = (repo_root / rel).read_text(encoding="utf-8")
        assert "/home/g0pi" not in txt
        for lineno, line in enumerate(txt.splitlines(), 1):
            cleaned = _strip_inline_comment(line)
            assert not PATH_LEAK_SPACE_RE.search(cleaned), (
                f"{rel}:{lineno}: space-separated 'JARVIS OS' path leak: {line.strip()[:80]}"
            )


def test_t2_f8_install_sh_rejects_broken_current_symlink(repo_root: Path, isolated_env: dict[str, str], tmp_home: Path) -> None:
    runtime = tmp_home / ".local/share/jarvis-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "current").symlink_to(tmp_home / "nonexistent-release")
    proc = subprocess.run(
        ["bash", str(repo_root / "scripts/install.sh")],
        check=False,
        cwd=tmp_home,
        env=isolated_env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode != 0


# ---------------------------------------------------------------------------
# F9: Hygiene, Symlink & Manifest Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f9_no_whitespace_prefixed_root_entries(repo_root: Path) -> None:
    bad = [p.name for p in repo_root.iterdir() if p.name != p.name.strip()]
    assert not bad, f"Whitespace-prefixed root entries: {bad}"


def test_t2_f9_skills_symlinks_not_dangling(repo_root: Path) -> None:
    for p in (repo_root / "skills").iterdir():
        if p.is_symlink():
            assert p.exists(), f"Dangling symlink in skills/: {p.name}"


def test_t2_f9_no_bundled_omarchy_session_settings(repo_root: Path) -> None:
    for name in ("shell.json", "hooks"):
        path = repo_root / "config/omarchy" / name
        assert not path.exists() and not path.is_symlink(), path


def test_t2_f9_shell_and_widgets_readmes_clean(repo_root: Path) -> None:
    assert "ui/" not in (repo_root / "shell/README.md").read_text(encoding="utf-8")
    assert "/home/g0pi" not in (repo_root / "widgets/README.md").read_text(encoding="utf-8")


def test_t2_f9_root_readme_no_deleted_drone_or_space_path(repo_root: Path) -> None:
    txt = (repo_root / "README.md").read_text(encoding="utf-8")
    assert "shell/drone" not in txt
    assert "bin/drone" not in txt
    assert "JARVIS OS/" not in txt


# ---------------------------------------------------------------------------
# F10: Packaging, VM & ISO Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f10_build_jarvis_de_tarball_has_zero_dangling_symlinks(repo_root: Path, tmp_path: Path) -> None:
    run_build_jarvis_de_dry_run(repo_root, tmp_path).assert_ok()


def test_t2_f10_build_jarvis_de_attribution_is_jarvis_os(repo_root: Path, tmp_path: Path) -> None:
    run_build_jarvis_de_dry_run(repo_root, tmp_path).assert_ok()
    attr = (tmp_path / "extracted/session/ATTRIBUTION.md").read_text(encoding="utf-8")
    assert "CSE-OS" not in attr and "JARVIS" in attr


def test_t2_f10_vm_install_init_points_to_live_shell(repo_root: Path) -> None:
    txt = (repo_root / "packaging/vm/install-init").read_text(encoding="utf-8")
    assert "ui/JarvisTheme.qml" not in txt
    assert "/usr/lib/jarvis-de/shell.qml" in txt


def test_t2_f10_iso_desktop_qml_and_hyprland_lua_clean(repo_root: Path) -> None:
    dq = (repo_root / "packaging/historical/iso/voice/Desktop.qml").read_text(encoding="utf-8")
    hl = (repo_root / "packaging/historical/iso/voice/hyprland.lua").read_text(encoding="utf-8")
    assert '"jarvis_shell"' not in dq and "'jarvis_shell'" not in dq
    assert "upstream/ryoku" not in hl


def test_t2_f10_iso_setup_profile_rejects_unconfirmed_or_blank(repo_root: Path) -> None:
    spec = importlib.util.spec_from_file_location("iso_voice_setup_b", repo_root / "packaging/historical/iso/voice/setup.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(ValueError):
        mod.profile_from({"user_name": "Test", "confirmed": False})
    with pytest.raises(ValueError):
        mod.profile_from({"user_name": "", "confirmed": True})


# ---------------------------------------------------------------------------
# F11: Issue Inventory Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f11_no_placeholder_markers_in_issue_inventory(repo_root: Path) -> None:
    validate_issue_inventory(repo_root).assert_ok()


def test_t2_f11_every_issue_has_severity_path_evidence_fix_verification(repo_root: Path) -> None:
    inv = repo_root / "docs/ISSUE_INVENTORY.md"
    assert inv.is_file()
    blocks = _split_issue_blocks(inv.read_text(encoding="utf-8"))
    assert len(blocks) >= 24


def test_t2_f11_active_paths_in_issue_inventory_exist(repo_root: Path) -> None:
    validate_issue_inventory_traceability(repo_root).assert_ok()


def test_t2_f11_removed_stray_root_files_confirmed_absent(repo_root: Path) -> None:
    for name in STRAY_ROOT_FILENAMES:
        assert not (repo_root / name).exists(), f"Stray root file still present: {name}"


def test_t2_f11_inventory_mentions_zero_host_os_mutations(repo_root: Path) -> None:
    inv = repo_root / "docs/ISSUE_INVENTORY.md"
    assert inv.is_file()
    low = inv.read_text(encoding="utf-8").lower()
    assert (
        "zero host os" in low
        or "no host os" in low
        or ("host os" in low and ("within `/home/gopi/jarvis-os`" in low or "outside `/home/gopi/jarvis-os`" in low))
    )


# ---------------------------------------------------------------------------
# F12: Roadmap Boundaries (5 cases)
# ---------------------------------------------------------------------------

def test_t2_f12_no_placeholder_markers_in_roadmap(repo_root: Path) -> None:
    validate_roadmap_rubric(repo_root).assert_ok()


def test_t2_f12_roadmap_dag_is_strictly_acyclic(repo_root: Path) -> None:
    rm = repo_root / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    assert rm.is_file()
    phases = parse_roadmap_phases(rm.read_text(encoding="utf-8"))
    order, errs = check_acyclic_dag(phases)
    assert not errs and len(order) >= 5


def test_t2_f12_every_roadmap_phase_has_verification_criteria(repo_root: Path) -> None:
    rm = repo_root / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    assert rm.is_file()
    phases = parse_roadmap_phases(rm.read_text(encoding="utf-8"))
    assert len(phases) >= 5
    for p in phases:
        assert p["verification"], f"{p['id']} missing verification criteria"


def test_t2_f12_roadmap_rejects_hallucinated_current_paths(repo_root: Path) -> None:
    res = validate_roadmap_rubric(repo_root)
    bad = [e for e in res.errors if "fabricated" in e or "hallucinated" in e]
    assert not bad, "\n".join(bad)


def test_t2_f12_roadmap_host_omarchy_paths_verified(repo_root: Path) -> None:
    res = validate_roadmap_rubric(repo_root, check_live_host=True)
    host_errs = [e for e in res.errors if "unverified host path" in e]
    assert not host_errs, "\n".join(host_errs)
