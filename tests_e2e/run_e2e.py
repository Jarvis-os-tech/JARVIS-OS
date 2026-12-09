#!/usr/bin/env python3
"""Deterministic CLI runner for the JARVIS-OS 4-tier E2E acceptance & self-validation suite."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_E2E_DIR = Path(__file__).resolve().parent


def _resolve_python() -> str:
    venv_py = REPO_ROOT / ".venv/bin/python"
    if venv_py.is_file() and os.access(venv_py, os.X_OK):
        return str(venv_py)
    return sys.executable


def _build_pytest_args(args: argparse.Namespace) -> tuple[list[str], str]:
    py = _resolve_python()
    base = [
        py,
        "-m",
        "pytest",
        "-c",
        str(REPO_ROOT / "pytest.ini"),
        "-o",
        "testpaths=tests_e2e",
    ]
    if args.quiet:
        base.append("-q")
    else:
        base.extend(["-v", "--tb=short"])

    if args.self_test:
        mode = "self_test"
        base.extend(["-m", "self_test", str(TESTS_E2E_DIR / "test_self_validation.py")])
    else:
        tier = args.tier
        mode = f"tier_{tier}"
        if tier == "all":
            base.extend(["-m", "tier1 or tier2 or tier3 or tier4", str(TESTS_E2E_DIR)])
        else:
            tier_files = {
                "1": TESTS_E2E_DIR / "test_tier1_features.py",
                "2": TESTS_E2E_DIR / "test_tier2_boundaries.py",
                "3": TESTS_E2E_DIR / "test_tier3_integration.py",
                "4": TESTS_E2E_DIR / "test_tier4_acceptance.py",
            }
            base.extend(["-m", f"tier{tier}", str(tier_files[tier])])
    return base, mode


def _parse_pytest_counts(output: str) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "xfailed": 0}
    summary_line = ""
    for line in reversed(output.splitlines()):
        if re.search(r"(?:\b\d+\s+(?:passed|failed|errors?|skipped|xfailed)\b|\bno tests ran\b)", line):
            summary_line = line
            break
    for key, pat in (
        ("passed", r"(\d+)\s+passed"),
        ("failed", r"(\d+)\s+failed"),
        ("errors", r"(\d+)\s+error"),
        ("skipped", r"(\d+)\s+skipped"),
        ("xfailed", r"(\d+)\s+xfailed"),
    ):
        m = re.search(pat, summary_line)
        if m:
            counts[key] = int(m.group(1))
    counts["total"] = counts["passed"] + counts["failed"] + counts["errors"] + counts["skipped"] + counts["xfailed"]
    return counts


def _collect_per_tier_counts() -> dict[str, int]:
    py = _resolve_python()
    per_tier: dict[str, int] = {}
    for label, marker in (
        ("tier1", "tier1"),
        ("tier2", "tier2"),
        ("tier3", "tier3"),
        ("tier4", "tier4"),
        ("self_test", "self_test"),
    ):
        proc = subprocess.run(
            [
                py,
                "-m",
                "pytest",
                "-c",
                str(REPO_ROOT / "pytest.ini"),
                "-o",
                "testpaths=tests_e2e",
                "--collect-only",
                "-q",
                "-m",
                marker,
                str(TESTS_E2E_DIR),
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
        items = [
            ln for ln in proc.stdout.splitlines()
            if ln.strip() and "::" in ln and not ln.startswith("=")
        ]
        per_tier[label] = len(items)
    return per_tier


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run JARVIS-OS 4-tier E2E acceptance suite.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--tier", choices=("1", "2", "3", "4", "all"), default="all", help="Select E2E tier to run")
    group.add_argument("--self-test", action="store_true", help="Run synthetic positive/negative self-validation suite")
    parser.add_argument("--json-report", type=Path, help="Optional path to write structured JSON summary")
    parser.add_argument("--timeout", type=int, default=600, help="Subprocess timeout in seconds (default: 600)")
    parser.add_argument("--quiet", action="store_true", help="Pass -q to pytest")
    args = parser.parse_args(argv)

    cmd, mode = _build_pytest_args(args)
    started = time.monotonic()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    proc_stdout = ""
    proc_stderr = ""
    try:
        proc = subprocess.run(
            cmd,
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            check=False,
            text=True,
            timeout=args.timeout,
        )
        exit_code = proc.returncode
        proc_stdout = proc.stdout or ""
        proc_stderr = proc.stderr or ""
        combined_out = proc_stdout + ("\n" + proc_stderr if proc_stderr else "")
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        exit_code = 124
        proc_stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        proc_stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
        combined_out = proc_stdout + "\nTIMEOUT"
        timed_out = True
    duration = round(time.monotonic() - started, 3)

    if not args.quiet:
        sys.stdout.write(combined_out)
        if not combined_out.endswith("\n"):
            sys.stdout.write("\n")

    counts = _parse_pytest_counts(proc_stdout)
    if counts["total"] == 0 and proc_stderr:
        counts = _parse_pytest_counts(proc_stderr)
    if counts["total"] == 0:
        counts = _parse_pytest_counts(combined_out)
    per_tier_collected = _collect_per_tier_counts()

    report = {
        "mode": mode,
        "exit_code": exit_code,
        "passed": counts["passed"],
        "failed": counts["failed"],
        "errors": counts["errors"],
        "skipped": counts["skipped"],
        "xfailed": counts["xfailed"],
        "total": counts["total"],
        "per_tier_collected": per_tier_collected,
        "duration_seconds": duration,
        "timed_out": timed_out,
        "command": cmd,
    }

    if args.json_report:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
