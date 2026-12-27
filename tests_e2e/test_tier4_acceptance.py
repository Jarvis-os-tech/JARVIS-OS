"""Tier 4 E2E Real-World Acceptance Scenarios (>= 7 scenarios covering R1 and R2)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests_e2e.validators import (
    run_build_jarvis_de_dry_run,
    validate_agents_claude_sync,
    validate_askpass_and_privileged,
    validate_autonomy_control,
    validate_bash_syntax,
    validate_configs_and_toml,
    validate_issue_inventory,
    validate_issue_inventory_traceability,
    validate_kernel_abi,
    validate_no_broken_symlinks,
    validate_no_path_leaks,
    validate_no_stray_root_files,
    validate_packaging_vm_iso,
    validate_parsing_and_gate_config,
    validate_policy_and_security,
    validate_post_refactor_paths_and_qml,
    validate_python_ast,
    validate_readme_docs,
    validate_roadmap_rubric,
    validate_runtime_modules,
    validate_shell_plugin_consistency,
    validate_systemd_units,
)

pytestmark = pytest.mark.tier4


def test_t4_s1_full_repo_unit_test_suite(repo_root: Path, isolated_env: dict[str, str]) -> None:
    """Scenario 1: Full existing pytest suite under tests/ passes in isolated HOME/XDG environment."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "--tb=short"],
        check=False,
        cwd=repo_root,
        env=isolated_env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, f"Full unit suite failed:\n{proc.stdout}\n{proc.stderr}"


def test_t4_s2_department_agents_and_iso_voice_test_suites(
    repo_root: Path, isolated_env: dict[str, str]
) -> None:
    """Scenario 2: Department agent test suites and packaging/historical/iso/voice/test_setup.py pass."""
    env = dict(isolated_env)
    env["PYTHONPATH"] = str(repo_root)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-q",
            "--tb=short",
            "department_agents/api_agent/tests/test_integration.py",
            "department_agents/linkedin/tests/test_department.py",
            "department_agents/memory/tests/test_memory_department.py",
            "packaging/historical/iso/voice/test_setup.py",
        ],
        check=False,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, f"Department/ISO suites failed:\n{proc.stdout}\n{proc.stderr}"


def test_t4_s3_behavior_gate_and_memory_quality_evaluation(
    repo_root: Path, tmp_path: Path
) -> None:
    """Scenario 3: All behavior contracts and the strict memory baseline pass with zero regressions."""
    from scripts.behavior_gate import load_contract

    expected_contracts = load_contract(repo_root / "tests/behavior/contracts.json")
    gate_report = tmp_path / "behavior-gate.json"
    gate = subprocess.run(
        [sys.executable, "scripts/behavior_gate.py", "--report", str(gate_report), "--timeout", "180"],
        check=False,
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=210,
    )
    assert gate.returncode == 0, f"behavior_gate failed:\n{gate.stdout}\n{gate.stderr}"
    gate_data = json.loads(gate_report.read_text(encoding="utf-8"))
    assert gate_data["passed"] is True
    assert gate_data["source_unchanged"] is True
    assert len(gate_data["cases"]) == len(expected_contracts) >= 17
    assert {c["id"] for c in gate_data["cases"]} == {c["id"] for c in expected_contracts}
    assert gate_data["collected_tests"] >= sum(len(c["tests"]) for c in expected_contracts)
    assert all(c["passed"] for c in gate_data["cases"])

    mem_report = tmp_path / "memory-eval.json"
    mem = subprocess.run(
        [
            sys.executable,
            "scripts/evaluate_memory.py",
            "--strict",
            "--baseline",
            "tests/fixtures/memory_quality/baseline.json",
            "--report",
            str(mem_report),
        ],
        check=False,
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert mem.returncode == 0, f"evaluate_memory failed:\n{mem.stdout}\n{mem.stderr}"
    mem_data = json.loads(mem_report.read_text(encoding="utf-8"))
    assert mem_data["evaluation_completed"] is True
    assert mem_data.get("source_unchanged") is True
    assert mem_data.get("quality_passed") is True
    assert mem_data.get("regressions") == []


def test_t4_s4_isolated_install_cli_smoke_and_uninstall_lifecycle(
    repo_root: Path, isolated_env: dict[str, str], tmp_home: Path
) -> None:
    """Scenario 4: Clean-room install.sh -> CLI smoke -> uninstall.sh lifecycle in temp HOME."""
    fake_bin = tmp_home / "fake-bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    systemctl = fake_bin / "systemctl"
    systemctl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    systemctl.chmod(0o755)
    for tool in ("pw-record", "pw-play", "pw-cli", "pactl"):
        stub = fake_bin / tool
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(0o755)

    env = dict(isolated_env)
    env["PATH"] = f"{fake_bin}:{env['PATH']}"

    inst = subprocess.run(
        ["bash", str(repo_root / "scripts/install.sh")],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert inst.returncode == 0, inst.stdout + "\n" + inst.stderr

    bin_dir = tmp_home / ".local/bin"
    for cmd in (
        [str(bin_dir / "jarvis-voice"), "--help"],
        [str(bin_dir / "jarvis-voice"), "--check"],
        [str(bin_dir / "jarvis"), "--help"],
        [str(bin_dir / "jarvis-control"), "--help"],
    ):
        res = subprocess.run(cmd, check=False, cwd=tmp_home, env=env, capture_output=True, text=True, timeout=30)
        assert res.returncode == 0, f"{cmd} failed: {res.stdout}\n{res.stderr}"

    mem_store = subprocess.run(
        [str(bin_dir / "jarvis-memory"), "--json", "store", "E2E Tier4 acceptance prefers cobalt terminals"],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert mem_store.returncode == 0, mem_store.stderr
    mem_search = subprocess.run(
        [str(bin_dir / "jarvis-memory"), "--json", "search", "cobalt"],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert mem_search.returncode == 0, mem_search.stderr
    recalled = json.loads(mem_search.stdout)
    assert any("cobalt" in f["text"] for f in recalled["facts"])

    uninst = subprocess.run(
        ["bash", str(repo_root / "scripts/uninstall.sh")],
        check=False,
        cwd=tmp_home,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert uninst.returncode == 0, uninst.stdout + "\n" + uninst.stderr
    assert not (tmp_home / ".config/systemd/user/jarvis-voice.service").exists()
    assert not (tmp_home / ".local/share/jarvis-runtime").exists()
    assert not (tmp_home / ".local/share/jarvis-voice").exists()
    for name in ("jarvis-voice", "jarvis", "jarvis-memory", "jarvis-control"):
        assert not (bin_dir / name).exists(), f"{name} remained after uninstall.sh"


def test_t4_s5_isolated_build_jarvis_de_packaging_staging_dry_run(
    repo_root: Path, tmp_path: Path
) -> None:
    """Scenario 5: Isolated packaging/build-jarvis-de staging dry-run with shim makepkg."""
    run_build_jarvis_de_dry_run(repo_root, tmp_path).assert_ok()


def test_t4_s6_clean_room_static_syntax_and_hygiene_audit(repo_root: Path) -> None:
    """Scenario 6: Full-repo static, syntax, symlink, path-leak, systemd, and hygiene audit."""
    for validator in (
        validate_bash_syntax,
        validate_python_ast,
        validate_configs_and_toml,
        validate_no_broken_symlinks,
        validate_no_path_leaks,
        validate_systemd_units,
        validate_agents_claude_sync,
        validate_no_stray_root_files,
        validate_readme_docs,
        validate_shell_plugin_consistency,
        validate_post_refactor_paths_and_qml,
        validate_runtime_modules,
        validate_askpass_and_privileged,
        validate_parsing_and_gate_config,
        validate_packaging_vm_iso,
    ):
        validator(repo_root).assert_ok()


def test_t4_s7_r1_issue_inventory_and_core_regressions_audit(
    repo_root: Path, kernel_uapi_header: Path
) -> None:
    """Scenario 7: Complete R1 audit verifying core F1-F3 fixes and docs/ISSUE_INVENTORY.md traceability."""
    validate_policy_and_security(repo_root).assert_ok()
    validate_kernel_abi(repo_root, kernel_uapi_header).assert_ok()
    validate_autonomy_control(repo_root).assert_ok()
    validate_issue_inventory(repo_root).assert_ok()
    validate_issue_inventory_traceability(repo_root).assert_ok()


def test_t4_s8_r2_roadmap_independent_rubric_audit(repo_root: Path) -> None:
    """Scenario 8: Complete R2 rubric audit of docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md."""
    res = validate_roadmap_rubric(repo_root, check_live_host=True)
    res.assert_ok()
    assert res.details["phase_count"] >= 5
    assert len(res.details["topological_order"]) == res.details["phase_count"]
