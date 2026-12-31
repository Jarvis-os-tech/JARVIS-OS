"""Protect frozen voice assets while allowing explicitly retired unused cues."""

import hashlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_voice_subsystem_lock_preservation():
    """Check the frozen inventory even in an extracted release without Git."""
    digest = hashlib.sha256()
    for path in sorted((REPO_ROOT / 'voice/assets').rglob('*')):
        assert not path.is_symlink(), path
        if path.is_file():
            digest.update(path.relative_to(REPO_ROOT).as_posix().encode() + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    # Frozen voice/assets tree at 41d7038 (paths and content).
    assert digest.hexdigest() == 'e9845659ddcb16cffa2ebf6cf1b35cc714522ead80ea0f8157b498fc1b306323'
