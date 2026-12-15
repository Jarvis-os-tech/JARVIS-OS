"""Unit tests for FsWatcher filtering and watch lifecycle."""
import asyncio

import pytest

from control.bridge.constants import EVENT_FS_DOWNLOAD_COMPLETED
from control.bridge.fs_watcher import INCOMPLETE_EXTENSIONS, FsWatcher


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


@pytest.mark.parametrize('remove', ['delete', 'move'])
def test_removed_watch_is_unhealthy_until_heartbeat_rearms_it(tmp_path, monkeypatch, remove):
    from control.bridge.service import BridgeService
    from kernel.awareness import source_health

    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    bridge = BridgeService()
    bridge._running = True
    events = []
    bridge.fs_watcher.on_event = lambda name, payload: events.append((name, payload['filename']))

    async def stop_after_publish(seconds):
        bridge._running = False

    with asyncio.Runner() as runner:
        bridge.fs_watcher.start(runner.get_loop())
        try:
            bridge._publish_awareness()
            assert source_health()['filesystem']['available']
            if remove == 'move':
                displaced = downloads.rename(tmp_path / 'old')
                (displaced / 'stale.pdf').touch()
            else:
                downloads.rmdir()
            downloads.touch()  # A non-directory replacement must not restore health.
            bridge.fs_watcher._on_fs_event()
            bridge._publish_awareness()
            assert not source_health()['filesystem']['available']
            downloads.unlink()
            downloads.mkdir()
            monkeypatch.setattr(asyncio, 'sleep', stop_after_publish)
            runner.run(bridge._heartbeat())
            assert source_health()['filesystem']['available']
            (downloads / 'new.pdf').touch()
            bridge.fs_watcher._on_fs_event()
            assert events == [(EVENT_FS_DOWNLOAD_COMPLETED, 'new.pdf')]
        finally:
            bridge.fs_watcher.close()
        bridge._running = True
        bridge.fs_watcher.refresh_watches()
        bridge._publish_awareness()
        assert not source_health()['filesystem']['available']


def test_moved_watch_rebinds_immediately_to_existing_replacement(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    events = []
    watcher = FsWatcher(lambda name, payload: events.append(payload['filename']))
    with asyncio.Runner() as runner:
        watcher.start(runner.get_loop())
        try:
            displaced = downloads.rename(tmp_path / 'old')
            downloads.mkdir()
            watcher._on_fs_event()
            watcher._on_fs_event()  # Drain IGNORED from the retired watch.
            (displaced / 'stale.pdf').touch()
            assert not watcher._inotify.read(timeout=0)
            (downloads / 'new.pdf').touch()
            watcher._on_fs_event()
            assert events == ['new.pdf']
        finally:
            watcher.close()
