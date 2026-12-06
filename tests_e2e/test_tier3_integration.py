"""Tier 3 E2E Cross-Feature Pairwise Integration Tests (>= 12 pairwise combinations)."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tests_e2e.validators import (
    KERNEL_UAPI_HEADER,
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
            rel_file = node.split("::")[0]
            assert (repo_root / rel_file).is_file(), f"Contract {cid} points to missing {rel_file}"

    executor = Executor(Config())
    res = executor.call("omarchy_cli", {"command": "update"})
    assert not res.ok and executor.pending is not None
    executor.drop_pending()


def test_t3_f2_f1_init_jarvis_policy_aligns_with_uapi_and_security(repo_root: Path, kernel_uapi_header: Path) -> None:
    """F2 + F1: Kernel UAPI bounds match init_jarvis_policy rules and security tiers."""
    validate_kernel_abi(repo_root, kernel_uapi_header).assert_ok()
    from scripts.init_jarvis_policy import ADMIN_POLICIES

    assert 1 <= len(ADMIN_POLICIES) <= 128
    for pattern, tier, rate, path_prefix in ADMIN_POLICIES:
        assert ":" in pattern
        assert len(pattern.encode("utf-8")) < 128
        assert len(path_prefix.encode("utf-8")) < 256
        assert tier in (0, 1, 2, 3)
        assert rate >= 0


def test_t3_f3_f6_desktop_skills_proactive_autonomy_lifecycle(isolated_env: dict[str, str], tmp_path: Path) -> None:
    """F3 + F6: DesktopSkills integrates with ProactiveRuntime and AutonomyControl."""
    from kernel.config import Config
    from skills import DesktopSkills

    cfg = Config()
    cfg.memory.path = str(tmp_path / "memory")
    old = os.environ.get("XDG_STATE_HOME")
    os.environ["XDG_STATE_HOME"] = isolated_env["XDG_STATE_HOME"]
    try:
        skills = DesktopSkills(config=cfg)
        async def _exercise() -> None:
            paused = await skills.execute("pause_jarvis", {})
            assert paused["status"] == "paused"
            assert skills.proactive.control.get_state().can_run is False
            await skills._adapter_proactive_resume()
            assert skills.proactive.control.get_state().can_run is True
            stopped = await skills._adapter_proactive_stop()
            assert stopped["status"] == "stopped"
            assert skills.proactive.control.get_state().can_run is False
        asyncio.run(_exercise())
    finally:
        if old is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = old


def test_t3_f5_f1_privileged_package_removal_and_askpass_resolution(repo_root: Path) -> None:
    """F5 + F1: Privileged package management enforces security.py protection and portable askpass."""
    validate_askpass_and_privileged(repo_root).assert_ok()
    from control.privileged import execute_manage_packages

    res = execute_manage_packages("remove", ["systemd"])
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
    """F7 + F9: shell.json plugin consistency + install_widget_plugin + inspector viewer.html."""
    validate_shell_plugin_consistency(repo_root).assert_ok()
    from scripts.install_widget_plugin import install

    cfg_home = tmp_path / "xdg_cfg"
    (cfg_home / "omarchy").mkdir(parents=True)
    (cfg_home / "omarchy/shell.json").write_text((repo_root / "config/omarchy/shell.json").read_text(encoding="utf-8"), encoding="utf-8")
    result = install(config_home=cfg_home)
    plugin_dir = Path(result["plugin"])
    assert (plugin_dir / "manifest.json").is_file()
    assert (plugin_dir / "inspector/viewer.html").is_file()
    updated_cfg = json.loads((cfg_home / "omarchy/shell.json").read_text(encoding="utf-8"))
    assert any(p.get("id") == "jarvis.widgets" for p in updated_cfg.get("plugins", []) if isinstance(p, dict))


def test_t3_f7_f6_contracts_task_event_js_and_hud_preview_qml(repo_root: Path) -> None:
    """F7 + F6: contracts/task-event-v1.json, TaskEventContract.js, HudPreview.qml, and widgets/backend.py align."""
    validate_post_refactor_paths_and_qml(repo_root).assert_ok()
    from scripts.generate_task_event_contract import generated

    contract_js = (repo_root / "widgets/TaskEventContract.js").read_text(encoding="utf-8")
    assert contract_js == generated()
    assert "../widgets/backend.py" in (repo_root / "shell/HudPreview.qml").read_text(encoding="utf-8")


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
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    current = tmp_home / ".local/share/jarvis-runtime/current"
    assert current.is_dir()
    interp = current / ".venv/bin/python"
    check_imports = subprocess.run(
        [
            str(interp),
            "-c",
            f"import sys; sys.path.insert(0, {str(current)!r}); "
            "import voice, control, memory, kernel, harness, skills, learning",
        ],
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert check_imports.returncode == 0, check_imports.stderr
    svc = (tmp_home / ".config/systemd/user/jarvis-voice.service").read_text(encoding="utf-8")
    assert "jarvis-runtime/current/bin/jarvis-voice" in svc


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
    """F10 + F7 + F8: build-jarvis-de bundles bin/, systemd/, config/omarchy/, shell/, widgets/ cleanly."""
    run_build_jarvis_de_dry_run(repo_root, tmp_path).assert_ok()
    session = tmp_path / "extracted/session"
    for rel in ("bin/jarvis-de", "systemd/jarvis-shell.service", "shell/Theme.qml", "widgets/Widgets.qml", "ATTRIBUTION.md"):
        assert (session / rel).exists(), f"Missing {rel} in staged tarball"


def test_t3_f10_f6_iso_voice_setup_and_test_setup(repo_root: Path) -> None:
    """F10 + F6: ISO voice scripts pass static checks and packaging/iso/voice/test_setup.py passes."""
    validate_packaging_vm_iso(repo_root).assert_ok()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "packaging/iso/voice/test_setup.py"],
        cwd=repo_root,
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
    validate_roadmap_rubric(repo_root, check_live_host=True).assert_ok()


def test_t3_f12_f2_f8_roadmap_host_omarchy_and_kernel_paths_verified(
    repo_root: Path, kernel_uapi_header: Path
) -> None:
    """F12 + F2 + F8: Roadmap host Omarchy/kernel citations align with verified host UAPI and Omarchy files."""
    assert kernel_uapi_header.is_file()
    assert Path("/usr/share/omarchy/default/hypr/bootstrap.lua").is_file()
    res = validate_roadmap_rubric(repo_root, check_live_host=True)
    res.assert_ok()
