#!/usr/bin/env python3
"""Combined proactive tick runner for cron.

This script:
1. Generates fresh feed files for all internal sources
2. Runs the proactive tick to process feeds and update cards
3. Announces critical/important proactive items via voice
   (Widgets/cards are NOT presented by default - only on demand)
"""
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = PROJECT_ROOT / ".venv" / "bin" / "python"


def run_cmd(cmd: list[str], description: str) -> bool:
    """Run a command and return success status."""
    print(f"Running: {description}")
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
        if result.stdout:
            print(result.stdout.strip())
        return True
    except subprocess.CalledProcessError as e:
        print(f"FAILED: {description}", file=sys.stderr)
        print(f"Exit code: {e.returncode}", file=sys.stderr)
        if e.stdout:
            print(f"STDOUT: {e.stdout}", file=sys.stderr)
        if e.stderr:
            print(f"STDERR: {e.stderr}", file=sys.stderr)
        return False
    except subprocess.TimeoutExpired:
        print(f"TIMEOUT: {description}", file=sys.stderr)
        return False


def main() -> int:
    # Step 1: Generate feed files
    if not run_cmd(
        [str(VENV_PYTHON), str(PROJECT_ROOT / "scripts" / "generate_proactive_feeds.py")],
        "Generate proactive feed files",
    ):
        return 1

    # Step 2: Ingest all sources
    if not run_cmd(
        [str(VENV_PYTHON), "-m", "memory.proactive.cli", "source", "ingest-all"],
        "Ingest all proactive sources",
    ):
        return 1

    # Step 3: Run proactive tick
    if not run_cmd(
        [str(VENV_PYTHON), "-m", "memory.proactive.cli", "tick"],
        "Run proactive tick",
    ):
        return 1

    # Step 4: Announce critical/important proactive items via voice
    # (Widgets/cards are NOT auto-presented - use `present_proactive_widgets.py --reopen` manually when needed)
    if not run_cmd(
        [str(VENV_PYTHON), str(PROJECT_ROOT / "scripts" / "announce_proactive_voice.py"), "--cooldown", "1800"],
        "Announce proactive items via voice",
    ):
        return 1

    print("✓ Proactive tick completed successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())