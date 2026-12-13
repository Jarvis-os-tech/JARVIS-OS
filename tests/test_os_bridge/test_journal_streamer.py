"""Unit tests for JournalStreamer pattern matching and deduplication."""
from control.bridge.constants import EVENT_JOURNAL_OOM_KILL
from control.bridge.journal_streamer import (
    PATTERN_COREDUMP,
    PATTERN_DISK_ERROR,
    PATTERN_OOM,
    PATTERN_SEGFAULT,
    JournalStreamer,
)


def test_journal_streamer_patterns():
    # Check OOM pattern
    oom_msg = "Out of memory: Kill process 1234 (firefox)"
    assert PATTERN_OOM.search(oom_msg) is not None

    # Check segfault pattern
    seg_msg = "myapp[5678]: segfault at 00000000 ip 00007fa0 sp 00007ffd error 4 in mylib.so"
    assert PATTERN_SEGFAULT.search(seg_msg) is not None

    # Check coredump pattern
    core_msg = "Process 1234 (crashapp) of user 1000 dumped core"
    assert PATTERN_COREDUMP.search(core_msg) is not None

    # Check disk error pattern
    disk_msg = "BTRFS: error (device nvme0n1p2) in btrfs_commit_transaction:2280"
    assert PATTERN_DISK_ERROR.search(disk_msg) is not None


def test_journal_streamer_dedup():
    emitted = []
    streamer = JournalStreamer(on_event=lambda name, payload: emitted.append((name, payload)))

    assert streamer._should_dedup("test_key", window_seconds=60.0) is False
    # Immediate second check should be deduplicated
    assert streamer._should_dedup("test_key", window_seconds=60.0) is True

    # Test analyze_entry emits OOM
    entry = {
        "MESSAGE": "Out of memory: Kill process 9999 (rogue_proc)",
        "_COMM": "rogue_proc",
        "_PID": "9999",
    }
    streamer._analyze_entry(entry)
    assert len(emitted) == 1
    assert emitted[0][0] == EVENT_JOURNAL_OOM_KILL
    assert emitted[0][1]["process"] == "rogue_proc"


def test_journal_streamer_early_uptime_does_not_suppress_first_alert(monkeypatch):
    """Unseen keys must emit even when system uptime (time.monotonic) < window_seconds."""
    now = 5.0
    monkeypatch.setattr("control.bridge.journal_streamer.time.monotonic", lambda: now)

    emitted = []
    streamer = JournalStreamer(on_event=lambda name, payload: emitted.append((name, payload)))

    # At t=5.0 (< 60s/120s/180s windows), first-seen key must NOT be suppressed.
    assert streamer._should_dedup("boot_key", window_seconds=120.0) is False
    assert streamer._should_dedup("boot_key", window_seconds=120.0) is True

    oom_entry = {
        "MESSAGE": "Out of memory: Kill process 4242 (early_proc)",
        "_COMM": "early_proc",
        "_PID": "4242",
    }
    streamer._analyze_entry(oom_entry)
    assert len(emitted) == 1
    assert emitted[0][0] == EVENT_JOURNAL_OOM_KILL
    assert emitted[0][1]["process"] == "early_proc"

    # Still < 120s uptime (t=90.0): duplicate OOM for same victim within 120s is deduped,
    # while a distinct unseen key emits cleanly.
    now = 90.0
    streamer._analyze_entry(oom_entry)
    assert len(emitted) == 1
    assert streamer._should_dedup("other_boot_key", window_seconds=120.0) is False

    # Past the 120s window (t=126.0): same alert emits again.
    now = 126.0
    streamer._analyze_entry(oom_entry)
    assert len(emitted) == 2


def test_journal_exit_marks_unavailable_and_backs_off(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock, Mock

    streamer = JournalStreamer()
    streamer._running = True
    exited = Mock(returncode=1)
    exited.stdout.readline = AsyncMock(return_value=b'')
    delays = []
    async def backoff(delay):
        assert streamer._proc is None
        delays.append(delay)
        if len(delays) == 2:
            streamer._running = False
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', AsyncMock(side_effect=[exited, exited]))
    monkeypatch.setattr(asyncio, 'sleep', backoff)
    asyncio.run(streamer._stream_loop())
    assert delays[0] > 0 and delays[1] > delays[0]
