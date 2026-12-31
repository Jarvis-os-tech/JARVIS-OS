import json
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from kernel.proactive.control import AutonomyControl
from kernel.proactive.followup_cli import _default_root
from kernel.proactive.followups import Followups, QuietHours

DUE = datetime(2026, 12, 4, 12, 30, tzinfo=UTC)


class FollowupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Followups(self.root)

    def test_restart_uses_latest_checkpoint_only_once(self):
        item = self.store.add("Study terminal commands", DUE, checkpoint="pwd")
        self.store.update(item.id, checkpoint="practice chmod")
        restarted = Followups(self.root)
        self.assertEqual(restarted.tick(DUE - timedelta(seconds=1)), [])
        self.assertEqual([item.id], restarted.tick(DUE))
        self.assertEqual(Followups(self.root).tick(DUE), [])
        notice, = self.store.inbox()
        self.assertIn("practice chmod", notice.message)
        self.assertNotIn("pwd", notice.message)
        self.store.ack(item.id)
        self.assertEqual(self.store.inbox(), [])
        self.assertEqual(self.store.get(item.id).status, "read")

    def test_missing_checkpoint_snooze_complete_and_cancel(self):
        item = self.store.add("Study terminal commands", DUE)
        later = DUE + timedelta(minutes=20)
        self.store.update(item.id, due=later)
        self.assertEqual(self.store.tick(DUE), [])
        done = self.store.add("Homework", later)
        self.store.close(done.id, "completed")
        cancelled = self.store.add("Old plan", later)
        self.store.close(cancelled.id, "cancelled")
        self.assertEqual(self.store.tick(later), [item.id])
        notice, = self.store.inbox()
        self.assertIn("where", notice.message)
        self.store.close(item.id, "cancelled")
        self.assertEqual(self.store.inbox(), [])

    def test_quiet_pause_and_stale(self):
        control = AutonomyControl(self.root / "control.db")
        item = self.store.add("Call prep", DUE, grace_minutes=20)
        control.pause()
        self.assertEqual(self.store.tick(DUE), [])
        control.resume()
        quiet = QuietHours.parse("18:00-18:10", "Asia/Kolkata")
        self.assertEqual(self.store.tick(DUE, quiet=quiet), [])
        self.assertEqual(self.store.tick(DUE + timedelta(minutes=10), quiet=quiet), [item.id])
        old = self.store.add("Expired", DUE, grace_minutes=1)
        self.assertEqual(self.store.tick(DUE + timedelta(minutes=1)), [])
        self.assertEqual(self.store.get(old.id).status, "expired")

    def test_history_and_inbox_include_more_than_one_hundred_items(self):
        ids = {self.store.add("Study", DUE).id for _ in range(101)}
        for _ in range(4):
            self.store.tick(DUE)
        self.assertEqual({item.id for item in self.store.history()}, ids)
        self.assertEqual({item.id for item in self.store.inbox()}, ids)

    def test_two_workers_publish_one_inbox_item(self):
        item = self.store.add("Study", DUE)
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(Followups(self.root).tick, DUE) for _ in range(2)]
        self.assertEqual([value for job in jobs for value in job.result()], [item.id])
        self.assertEqual(len(self.store.inbox()), 1)

    def test_independent_worker_restarts_without_duplicate(self):
        cli = [sys.executable, "-m", "kernel.proactive.followup_cli", "--root", str(self.root)]
        def invoke(*args):
            result = subprocess.run(cli + list(args), check=True, capture_output=True, text=True,
                                    env={**os.environ, "JARVIS_FOLLOWUP_QUIET_HOURS": ""}, timeout=5)
            return json.loads(result.stdout)

        item = invoke("add", "Study terminal", "--due",
                      datetime.now(UTC).isoformat(), "--checkpoint", "pipes")
        self.assertEqual(invoke("inbox"), [])
        env = {**os.environ, "JARVIS_FOLLOWUP_QUIET_HOURS": ""}
        with subprocess.Popen(cli + ["serve", "--interval", "1"], env=env) as worker:
            try:
                deadline = time.monotonic() + 5
                while not invoke("inbox") and time.monotonic() < deadline:
                    time.sleep(0.05)
            finally:
                worker.terminate()
                worker.wait(timeout=5)
        self.assertEqual(invoke("tick"), [])
        notice, = invoke("inbox")
        self.assertEqual(notice["id"], item["id"])
        self.assertIn("resume from pipes", notice["message"])


    def test_rejects_naive_times_and_invalid_quiet_hours(self):
        with self.assertRaises(ValueError):
            self.store.add("Test", DUE.replace(tzinfo=None))
        with self.assertRaises(ValueError):
            QuietHours.parse("25:00-06:00", "UTC")
        with self.assertRaises(ValueError):
            self.store.add("Test", DUE, grace_minutes=0)

def test_default_root_honors_configured_paths(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_PROACTIVE_ROOT", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("JARVIS_MEMORY_PATH", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    assert _default_root() == tmp_path / "state/jarvis/memory/proactive"

    override = tmp_path / "custom/proactive"
    monkeypatch.setenv("JARVIS_PROACTIVE_ROOT", str(override))
    assert _default_root() == override


if __name__ == "__main__":
    unittest.main()
