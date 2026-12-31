"""Protect frozen voice assets while allowing explicitly retired unused cues."""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_voice_subsystem_lock_preservation():
    """Only the explicitly retired, unreferenced WAV cues may be removed."""
    result = subprocess.run(
        ["git", "diff", "--name-status", "--", "voice/assets/"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True
    )
    changes = [line.split("\t", 1) for line in result.stdout.splitlines()]
    allowed_removals = {
        ("D", "voice/assets/sounds/complete.wav"),
        ("D", "voice/assets/sounds/notice.wav"),
    }
    assert set(map(tuple, changes)) <= allowed_removals, (
        f"Unexpected protected voice asset changes: {result.stdout}"
    )
