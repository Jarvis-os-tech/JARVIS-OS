"""Protect the frozen audio assets independently of the retired Ada frontend."""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_voice_subsystem_lock_preservation():
    """Verify that no locked files in voice_layer or audio were modified."""
    # Check git status for voice_layer changes
    result = subprocess.run(
        ["git", "diff", "--name-only", "voice/assets/"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True
    )
    assert result.stdout.strip() == "", f"Protected audio files were modified: {result.stdout}"
