"""Tier 3 E2E Cross-Feature Pairwise Integration Tests (>= 12 pairwise combinations)."""
from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests_e2e.validators import (
    run_build_jarvis_de_dry_run,
    validate_agents_claude_sync,
    validate_askpass_and_privileged,
    validate_issue_inventory,
    validate_issue_inventory_traceability,
    validate_kernel_abi,
    validate_no_broken_symlinks,
    validate_no_path_leaks,
    validate_no_stray_root_files,
    validate_packaging_vm_iso,
    validate_parsing_and_gate_config,
    validate_post_refactor_paths_and_qml,
    validate_roadmap_rubric,
    validate_shell_plugin_consistency,
    validate_systemd_units,
)

pytestmark = pytest.mark.tier3


def test_t3_f1_f4_policy_executor_and_behavior_gate_contracts(repo_root: Path) -> None:
    """F1 + F4: Executor/Policy integrates cleanly with behavior_gate contracts."""
    from control.config import Config
    from control.tools import Executor
    from scripts.behavior_gate import load_contract

    validate_parsing_and_gate_config(repo_root).assert_ok()
    cases = {c["id"]: c for c in load_contract()}
    assert "PERMISSION-1" in cases and "PARSING-1" in cases
    for cid in ("PERMISSION-1", "PARSING-1"):
        for node in cases[cid]["tests"]:
            rel_file, test_name = node.split("::", 1)
            target_file = repo_root / rel_file
            assert target_file.is_file(), f"Contract {cid} points to missing {rel_file}"
            src = target_file.read_text(encoding="utf-8")
            assert re.search(rf"^\s*(?:async\s+)?def\s+{re.escape(test_name)}\b", src, re.MULTILINE), (
                f"Contract {cid} points to missing def {test_name} in {rel_file}"
            )

    executor = Executor(Config())
    res = executor.call("omarchy_cli", {"command": "update"})
    assert not res.ok and executor.pending is not None
    assert executor.drop_pending() is not None and executor.pending is None


def test_t3_f2_f1_init_jarvis_policy_aligns_with_uapi_and_security(
    repo_root: Path, kernel_uapi_header: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F2 + F1: Kernel UAPI bounds match init_jarvis_policy rules and security tiers."""
    validate_kernel_abi(repo_root, kernel_uapi_header).assert_ok()
    from control.security import (
        TIER_DANGEROUS,
        TIER_ELEVATED,
        TIER_FORBIDDEN,
        TIER_SAFE,
    )
    from kernel import jarvis_dev
    from scripts.init_jarvis_policy import ADMIN_POLICIES

    assert (TIER_SAFE, TIER_ELEVATED, TIER_DANGEROUS, TIER_FORBIDDEN) == (0, 1, 2, 3)
    assert (
        jarvis_dev.JARVIS_POLICY_SAFE,
        jarvis_dev.JARVIS_POLICY_ELEVATED,
        jarvis_dev.JARVIS_POLICY_DANGEROUS,
        jarvis_dev.JARVIS_POLICY_FORBIDDEN,
    ) == (TIER_SAFE, TIER_ELEVATED, TIER_DANGEROUS, TIER_FORBIDDEN)

    assert 1 <= len(ADMIN_POLICIES) <= 128
    assert ADMIN_POLICIES[-1][0] == "*:*"
    prefix_tiers = {
        path_prefix: tier
        for pattern, tier, _rate, path_prefix in ADMIN_POLICIES
        if pattern == "*:*" and path_prefix
    }
    for critical_prefix in ("/etc", "/usr", "/boot"):
        assert prefix_tiers.get(critical_prefix) == TIER_FORBIDDEN

    for pattern, tier, rate, path_prefix in ADMIN_POLICIES:
        assert ":" in pattern
        assert len(pattern.encode("utf-8")) < 128
        assert len(path_prefix.encode("utf-8")) < 256
        assert tier in (TIER_SAFE, TIER_ELEVATED, TIER_DANGEROUS, TIER_FORBIDDEN)
        assert rate >= 0

    real_open = os.open
    real_close = os.close
    packed: list[tuple[str, int, int, str]] = []
    monkeypatch.setattr(
        os,
        "open",
        lambda path, flags, *a, **kw: (
            9999 if str(path) == str(jarvis_dev.DEV_PATH) else real_open(path, flags, *a, **kw)
        ),
    )
    monkeypatch.setattr(
        os,
        "close",
        lambda fd: None if fd == 9999 else real_close(fd),
    )

    def _fake_ioctl(fd: int, req: int, arg: object, mutate: bool = False) -> int:
        assert fd == 9999
        assert req == jarvis_dev.IOC_POLICY_ADD
        assert mutate is True
        assert isinstance(arg, jarvis_dev.JarvisPolicyEntry)
        packed.append(
            (
                jarvis_dev._cstr(arg.pattern),
                int(arg.tier),
                int(arg.ratelimit_per_min),
                jarvis_dev._cstr(arg.path_prefix),
            )
        )
        return 0

    monkeypatch.setattr(fcntl, "ioctl", _fake_ioctl)
    for pattern, tier, rate, path_prefix in ADMIN_POLICIES:
        assert jarvis_dev.policy_add(pattern, tier, rate, path_prefix=path_prefix) is True
    assert packed == list(ADMIN_POLICIES)


def test_t3_f3_f6_desktop_skills_proactive_autonomy_lifecycle(
    isolated_env: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F3 + F6: DesktopSkills integrates with ProactiveRuntime and AutonomyControl."""
    for var in ("HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(var, isolated_env[var])
    monkeypatch.setenv("PIPEWIRE_REMOTE", "/nonexistent")
    monkeypatch.setenv("PULSE_SERVER", "/nonexistent")
    monkeypatch.setenv("JACK_NO_START_SERVER", "1")

    from kernel.config import Config
    from skills import DesktopSkills

    cfg = Config()
    cfg.memory.path = str(tmp_path / "memory")
    skills = DesktopSkills(config=cfg)

    async def _exercise() -> None:
        try:
            paused = await skills.execute("pause_jarvis", {})
            assert paused["status"] == "paused"
            assert skills.proactive.control.get_state().can_run is False
            resumed = await skills.execute("resume_jarvis", {})
            assert resumed["status"] == "active"
            assert skills.proactive.control.get_state().can_run is True
            stopped = await skills.execute("stop_all_jarvis_work", {})
            assert stopped["status"] == "stopped"
            assert skills.proactive.control.get_state().can_run is False
        finally:
            if skills._proactive is not None:
                await skills._proactive.close()
            await skills.close_agent_jobs()

    asyncio.run(_exercise())


def test_t3_f5_f1_privileged_package_removal_and_askpass_resolution(repo_root: Path) -> None:
    """F5 + F1: Privileged package management enforces security.py protection and portable askpass."""
    validate_askpass_and_privileged(repo_root).assert_ok()
    from control import privileged
    from control.config import Config
    from control.tools import Denied, Policy

    assert privileged.ASKPASS_BIN.name == "jarvis-askpass"
    assert privileged.ASKPASS_BIN.is_file()
    with pytest.raises(Denied):
        Policy(Config()).check(
            "",
            tool_name="manage_packages",
            args={"action": "remove", "packages": ["systemd"]},
        )

    res = privileged.execute_manage_packages("remove", ["systemd"])
    assert res["ok"] is False
    low_out = res["output"].lower()
    assert any(
        kw in low_out
        for kw in ("blocked", "critical os package", "protected", "refused", "forbidden")
    ), f"Unexpected refusal message: {res['output']!r}"


def test_t3_f4_f6_behavior_gate_source_digest_and_parsing_config(repo_root: Path) -> None:
    """F4 + F6: behavior_gate.source_digest covers config/parsing-requirements.txt."""
    from scripts.behavior_gate import source_digest

    validate_parsing_and_gate_config(repo_root).assert_ok()
    d1 = source_digest()
    d2 = source_digest()
    assert d1 == d2 and len(d1) == 64


def test_t3_f7_f9_shell_json_manifests_widget_install_and_inspector(repo_root: Path, tmp_path: Path) -> None:
    """F7 + F9: explicit widget installation preserves an existing host's shell settings."""
    validate_shell_plugin_consistency(repo_root).assert_ok()
    from scripts.install_widget_plugin import install

    cfg_home = tmp_path / "xdg_cfg"
    shell_config = cfg_home / "omarchy/shell.json"
    shell_config.parent.mkdir(parents=True)
    host = {"version": 1, "plugins": [{"id": "host.clock"}], "idle": {"lock": 600}}
    shell_config.write_text(json.dumps(host), encoding="utf-8")
    expected = {**host, "plugins": [*host["plugins"], {"id": "omarchy-dynamic-island"}, {"id": "jarvis.widgets"}]}
    for original in (host, expected):
        result = install(config_home=cfg_home)
        plugin_dir = Path(result["plugin"])
        assert plugin_dir == cfg_home / "omarchy/plugins/jarvis.widgets"
        installed_manifest = json.loads((plugin_dir / "manifest.json").read_text(encoding="utf-8"))
        source_manifest = json.loads((repo_root / "widgets/manifest.json").read_text(encoding="utf-8"))
        source_manifest["entryPoints"] = {key: f"widgets/{path}" for key, path in source_manifest["entryPoints"].items()}
        for path in installed_manifest["entryPoints"].values():
            assert (plugin_dir / path).is_file()
        island = plugin_dir.parent / "omarchy-dynamic-island"
        assert (island / "Island.qml").read_bytes() == (repo_root / "shell/island/Island.qml").read_bytes()
        assert (island / "LICENSE").is_file()
        assert installed_manifest == source_manifest
        assert (plugin_dir / "widgets/Widgets.qml").read_bytes() == (repo_root / "widgets/Widgets.qml").read_bytes()
        assert (plugin_dir / "inspector/viewer.html").read_bytes() == (repo_root / "widgets/inspector/viewer.html").read_bytes()
        backup = Path(result["backup"]) / "shell.json"
        assert json.loads(backup.read_text(encoding="utf-8")) == original
        assert json.loads(shell_config.read_text(encoding="utf-8")) == expected


def test_t3_f7_f6_contracts_task_event_js_and_hud_preview_qml(repo_root: Path) -> None:
    """F7 + F6: contracts/task-event-v1.json, TaskEventContract.js, HudPreview.qml, and widgets/backend.py align."""
    validate_post_refactor_paths_and_qml(repo_root).assert_ok()
    from scripts.generate_task_event_contract import generated

    contract_js = (repo_root / "widgets/TaskEventContract.js").read_text(encoding="utf-8")
    assert contract_js == generated()
    assert "/.local/bin/jarvis-widgets" in (repo_root / "shell/Widgets.qml").read_text(encoding="utf-8")


def test_t3_f8_f6_install_sh_populates_systemd_and_importable_runtime(
    repo_root: Path, isolated_env: dict[str, str], tmp_home: Path
) -> None:
    """F8 + F6: scripts/install.sh installs runtime, systemd user units, and importable core modules."""
    fake_bin = tmp_home / "fake-bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    systemctl = fake_bin / "systemctl"
    systemctl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    systemctl.chmod(0o755)

    env = dict(isolated_env)
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    proc = subprocess.run(
        ["bash", str(repo_root / "scripts/install.sh")],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    current = tmp_home / ".local/share/jarvis-runtime/current"
    assert current.is_dir()
    venv_python = tmp_home / ".local/share/jarvis-runtime/venv/bin/python"
    assert venv_python.is_file() and os.access(venv_python, os.X_OK)

    installed_svcs = sorted((tmp_home / ".config/systemd/user").glob("jarvis-*.service"))
    expected_svcs = sorted((repo_root / "systemd").glob("jarvis-*.service"))
    assert len(installed_svcs) == len(expected_svcs) and len(installed_svcs) >= 11

    module_targets: list[str] = []
    for svc_file in installed_svcs:
        svc_txt = svc_file.read_text(encoding="utf-8")
        exec_matches = re.findall(r"^\s*ExecStart\s*=\s*(.+)$", svc_txt, re.MULTILINE)
        assert exec_matches, f"{svc_file.name}: missing ExecStart"
        for raw_cmd in exec_matches:
            expanded_cmd = raw_cmd.strip().replace("%h", str(tmp_home))
            argv = shlex.split(expanded_cmd)
            assert argv, f"{svc_file.name}: empty ExecStart"
            exe_token = argv[0].lstrip("@-+!:")
            exe_path = Path(exe_token)
            assert exe_path.is_file() and os.access(exe_path, os.X_OK), (
                f"{svc_file.name}: ExecStart binary missing or not executable: {exe_path}"
            )
            if "-m" in argv:
                m_idx = argv.index("-m")
                assert m_idx + 1 < len(argv), f"{svc_file.name}: missing module after -m"
                module_targets.append(argv[m_idx + 1])

    interp = current / ".venv/bin/python"
    check_imports = subprocess.run(
        [
            str(interp),
            "-c",
            ("import importlib.util, pathlib, sys; "
            f"cur = pathlib.Path({str(current)!r}).resolve(); "
            "sys.path.insert(0, str(cur)); "
            "import sitecustomize; "
            "import voice, control, memory, kernel, harness, skills, learning, "
            "widgets, connectors, department_agents, filesystem, youtube_brain; "
            "import core, voice_layer, jarvis_control, jarvis_memory, orchestration, departments, widget_engine; "
            "assert core is kernel and voice_layer is voice and jarvis_control is control; "
            "assert jarvis_memory is memory and orchestration is harness and departments is department_agents and widget_engine is widgets; "
            f"mods = {module_targets!r}; "
            "specs = [(m, importlib.util.find_spec(m)) for m in mods]; "
            "assert all(s is not None and s.origin and pathlib.Path(s.origin).resolve().is_relative_to(cur) for _, s in specs), specs"),
        ],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert check_imports.returncode == 0, check_imports.stderr
    svc = (tmp_home / ".config/systemd/user/jarvis-voice.service").read_text(encoding="utf-8")
    assert "jarvis-runtime/current/bin/jarvis-voice" in svc

    # Verify update re-run repairs a broken venv symlink and preserves a valid custom venv pointer
    venv_link = tmp_home / ".local/share/jarvis-runtime/venv"
    venv_link.unlink()
    venv_link.symlink_to(tmp_home / "missing-venv-target")
    repair_proc = subprocess.run(
        ["bash", str(repo_root / "scripts/install.sh")],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert repair_proc.returncode == 0, repair_proc.stdout + "\n" + repair_proc.stderr
    assert venv_python.is_file() and os.access(venv_python, os.X_OK)

    custom_venv = tmp_home / "custom-venv"
    (custom_venv / "bin").mkdir(parents=True)
    (custom_venv / "bin/python").symlink_to(interp.resolve())
    venv_link.unlink()
    venv_link.symlink_to(custom_venv)
    keep_proc = subprocess.run(
        ["bash", str(repo_root / "scripts/install.sh")],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert keep_proc.returncode == 0, keep_proc.stdout + "\n" + keep_proc.stderr
    assert venv_link.resolve() == custom_venv.resolve()


def test_t3_f8_f9_repo_hygiene_and_path_leaks_combined(repo_root: Path) -> None:
    """F8 + F9: Path leak checks, systemd portability, symlinks, AGENTS/CLAUDE sync, and root hygiene pass together."""
    validate_no_path_leaks(repo_root, include_readmes=True).assert_ok()
    validate_systemd_units(repo_root).assert_ok()
    validate_no_broken_symlinks(repo_root).assert_ok()
    validate_agents_claude_sync(repo_root).assert_ok()
    validate_no_stray_root_files(repo_root).assert_ok()


def test_t3_f10_f7_f8_build_jarvis_de_bundles_canonical_shell_widgets_systemd_bin(
    repo_root: Path, tmp_path: Path
) -> None:
    """F10 + F7 + F8: stage the live shell, widgets, lock, user unit and licensing."""
    run_build_jarvis_de_dry_run(repo_root, tmp_path).assert_ok()
    package = tmp_path / "pkg_out"
    checksums = (package / "PKGBUILD").read_text().split("sha256sums=", 1)[1].splitlines()[0]
    for asset in (package / "jarvis-de-session.tar.gz", repo_root / "packaging/jarvis-de"):
        with asset.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() in checksums
    session = tmp_path / "extracted/session"
    for rel in ("bin/jarvis-de", "scripts/install_widget_plugin.py", "bin/jarvis-lock", "display_server/hypr/lock.conf",
                "systemd/jarvis-shell.service", "shell.qml", "widgets/manifest.json",
                "shell/VoiceOrb.qml", "widgets/Widgets.qml", "widgets/BarWidget.qml",
                "shell/style/ThemeFile.qml", "shell/island/Island.qml", "shell/island/LICENSE",
                "shell/island/views/QuickControlsView.qml", "shell/island/views/VoiceWaveform.qml",
                "LICENSE", "ATTRIBUTION.md"):
        assert (session / rel).is_file(), f"Missing {rel} in staged tarball"
    validate_shell_plugin_consistency(session).assert_ok()


def test_t3_f10_f6_iso_voice_setup_and_test_setup(repo_root: Path, isolated_env: dict[str, str]) -> None:
    """F10 + F6: ISO voice scripts pass static checks and packaging/historical/iso/voice/test_setup.py passes."""
    validate_packaging_vm_iso(repo_root).assert_ok()
    env = dict(isolated_env)
    env.update(
        {
            "PIPEWIRE_REMOTE": "/nonexistent",
            "PULSE_SERVER": "/nonexistent",
            "JACK_NO_START_SERVER": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "packaging/historical/iso/voice/test_setup.py"],
        check=False,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr


def test_t3_f11_f1_to_f10_issue_inventory_path_and_evidence_traceability(repo_root: Path) -> None:
    """F11 + F1..F10: docs/ISSUE_INVENTORY.md schema and repo path traceability match live repo."""
    validate_issue_inventory(repo_root).assert_ok()
    validate_issue_inventory_traceability(repo_root).assert_ok()


def test_t3_f12_f11_roadmap_cross_references_inventory_and_subsystems(repo_root: Path) -> None:
    """F12 + F11: Roadmap cross-references verified ISSUE_INVENTORY.md and covers all 21 subsystems."""
    validate_issue_inventory(repo_root).assert_ok()
    res = validate_roadmap_rubric(repo_root, check_live_host=True)
    res.assert_ok()
    assert res.details["phase_count"] >= 5
    assert len(res.details["topological_order"]) == res.details["phase_count"]


def test_t3_f12_f2_f8_roadmap_host_omarchy_and_kernel_paths_verified(
    repo_root: Path, kernel_uapi_header: Path
) -> None:
    """F12 + F2 + F8: Roadmap host Omarchy/kernel citations align with verified host UAPI and Omarchy files."""
    assert kernel_uapi_header.is_file()
    assert Path("/usr/share/omarchy/default/hypr/bootstrap.lua").is_file()
    res = validate_roadmap_rubric(repo_root, check_live_host=True)
    res.assert_ok()
