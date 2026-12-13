"""Unit tests for FsWatcher filtering."""
from control.bridge.fs_watcher import INCOMPLETE_EXTENSIONS


def test_fs_watcher_extensions():
    # Incomplete download extensions should be recognized
    assert ".part" in INCOMPLETE_EXTENSIONS
    assert ".crdownload" in INCOMPLETE_EXTENSIONS
    assert ".tmp" in INCOMPLETE_EXTENSIONS
    assert ".download" in INCOMPLETE_EXTENSIONS
    assert ".aria2" in INCOMPLETE_EXTENSIONS

    # Normal extensions should not be in incomplete set
    assert ".pdf" not in INCOMPLETE_EXTENSIONS
    assert ".png" not in INCOMPLETE_EXTENSIONS
    assert ".zip" not in INCOMPLETE_EXTENSIONS


def test_removed_watch_is_not_reported_healthy(tmp_path, monkeypatch):
    import asyncio

    from control.bridge.service import BridgeService
    from kernel.awareness import source_health

    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    bridge = BridgeService()
    bridge._running = True
    with asyncio.Runner() as runner:
        bridge.fs_watcher.start(runner.get_loop())
        try:
            bridge._publish_awareness()
            assert source_health()['filesystem']['available']
            downloads.rmdir()
            bridge.fs_watcher._on_fs_event()
            bridge._publish_awareness()
            assert not source_health()['filesystem']['available']
        finally:
            bridge.fs_watcher.close()
