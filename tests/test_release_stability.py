"""Stability, observability, quarantine, and safety tests for ReleaseManager and CI workflows."""
from __future__ import annotations

import json
import logging
import os
import socket
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from harness.release_manager import FAILED_MARKER_NAME, ReleaseManager

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_release_state(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("JARVIS_CONFIG", raising=False)
    monkeypatch.delenv("JARVIS_MEMORY_PATH", raising=False)


def _make_release(releases_dir: Path, name: str, commit: str, created_at: float) -> Path:
    path = releases_dir / name
    path.mkdir(parents=True, exist_ok=True)
    (path / "release.json").write_text(
        json.dumps({"commit": commit, "created_at": created_at}),
        encoding="utf-8",
    )
    return path


def _read_events(rm: ReleaseManager) -> list[dict]:
    log_path = rm.logs_dir / "release-events.jsonl"
    if not log_path.is_file():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_failed_prepared_release_is_quarantined_and_never_chosen_for_rollback(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    r1 = _make_release(rm.releases_dir, "rel_1", "sha1", 100)
    r2 = _make_release(rm.releases_dir, "rel_2", "sha2", 200)
    rm.current_link.symlink_to(r1)

    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "release.json").write_text(json.dumps({"commit": "sha3", "created_at": 300}), encoding="utf-8")

    # Install prepared release that fails health -> auto-rollback to r1 and quarantine rel_3
    with (
        patch.object(rm, "_restart_services"),
        patch.object(rm, "verify_health", side_effect=[False, True]),
        pytest.raises(RuntimeError, match="automatically rolled back"),
    ):
        rm.install_prepared_release(staged, "rel_3", expected_current=r1, timeout=1.0)

    r3 = rm.releases_dir / "rel_3"
    assert (r3 / FAILED_MARKER_NAME).is_file()
    assert rm.current_link.resolve() == r1.resolve()

    # Even when rel_3 is newest, rollback must skip it and select rel_2
    with patch.object(rm, "_restart_services"), patch.object(rm, "verify_health", return_value=True):
        meta = rm.rollback(timeout=1.0)
    assert meta["commit"] == "sha2"
    assert rm.current_link.resolve() == r2.resolve()


def test_rollback_skips_failed_previous_symlink_and_raises_when_only_failed_exists(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    r1 = _make_release(rm.releases_dir, "rel_1", "sha1", 100)
    r2 = _make_release(rm.releases_dir, "rel_2", "sha2", 200)
    rm._mark_release_failed(r1, "boom")
    rm.current_link.symlink_to(r2)
    rm.previous_link.symlink_to(r1)

    with pytest.raises(RuntimeError, match="No previous release found"):
        rm.rollback(timeout=1.0)

    # list_releases tags failed release clearly
    tagged = {item["name"]: item for item in rm.list_releases()}
    assert tagged["rel_1"]["failed"] is True
    assert tagged["rel_2"]["failed"] is False


def test_snapshot_retention_keeps_last_three_per_db_after_verified_switch(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    for db_name in ("sessions.db", "knowledge.db"):
        db = rm.data_dir / db_name
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE t (id INTEGER)")
            conn.execute("INSERT INTO t VALUES (1)")
        conn.close()
        for ts in (100, 200, 300, 400):
            (rm.data_dir / f"{db_name}.bak.{ts}").write_text(f"bak-{ts}", encoding="utf-8")

    r1 = _make_release(rm.releases_dir, "rel_1", "sha1", 100)
    r2 = _make_release(rm.releases_dir, "rel_2", "sha2", 200)
    rm.current_link.symlink_to(r1)

    # Failed switch must NOT prune snapshots
    with (
        patch.object(rm, "_restart_services"),
        patch.object(rm, "verify_health", side_effect=[False, True]),
        pytest.raises(RuntimeError, match="automatically rolled back"),
    ):
        rm.activate_release(r2)
    assert len(list(rm.data_dir.glob("sessions.db.bak.*"))) == 5

    # Verified switch retains only the newest 3 snapshots per database
    with patch.object(rm, "_restart_services"), patch.object(rm, "verify_health", return_value=True):
        rm.activate_release(r2)

    for db_name in ("sessions.db", "knowledge.db"):
        remaining = sorted(p.name for p in rm.data_dir.glob(f"{db_name}.bak.*"))
        assert len(remaining) == 3
        for stale in ("100", "200", "300"):
            assert f"{db_name}.bak.{stale}" not in remaining


def test_dangling_symlink_and_real_dir_pointer_handling(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    r1 = _make_release(rm.releases_dir, "rel_1", "sha1", 100)
    missing = rm.releases_dir / "deleted_rel"

    # Dangling current symlink is replaced cleanly and never becomes previous
    rm.current_link.symlink_to(missing)
    assert rm.current_link.is_symlink() and not rm.current_link.exists()
    with patch.object(rm, "_restart_services"), patch.object(rm, "verify_health", return_value=True):
        rm.activate_release(r1)
    assert rm.current_link.resolve() == r1.resolve()
    assert not rm.previous_link.exists() and not rm.previous_link.is_symlink()

    # Dangling previous symlink is skipped in rollback fallback
    rm.previous_link.symlink_to(missing)
    with pytest.raises(RuntimeError, match="No previous release found"):
        rm.rollback()

    # Real directory at current raises clearly without deleting contents
    rm.current_link.unlink()
    rm.current_link.mkdir()
    marker = rm.current_link / "keep.txt"
    marker.write_text("important", encoding="utf-8")
    with pytest.raises(RuntimeError, match="real directory, not a symlink"):
        rm.activate_release(r1)
    assert marker.read_text(encoding="utf-8") == "important"


def test_set_link_fsyncs_parent_directory(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    target = tmp_path / "rel_1"
    target.mkdir()
    link = tmp_path / "current"

    with patch.object(rm, "_fsync_dir") as fsync_dir:
        rm._set_link(link, target)
        assert link.resolve() == target.resolve()
        fsync_dir.assert_called_once_with(tmp_path)

        fsync_dir.reset_mock()
        rm._set_link(link, None)
        assert not link.exists() and not link.is_symlink()
        fsync_dir.assert_called_once_with(tmp_path)


def test_malformed_config_errors_name_config_path(tmp_path, monkeypatch):
    rm = ReleaseManager(root_dir=tmp_path)
    voice_cfg = tmp_path / "config" / "jarvis-voice" / "config.toml"
    voice_cfg.parent.mkdir(parents=True)
    voice_cfg.write_text("not = [valid toml", encoding="utf-8")

    with pytest.raises(RuntimeError, match=str(voice_cfg)):
        rm._state_databases()

    # Valid voice config, malformed kernel config
    voice_cfg.write_text("", encoding="utf-8")
    kernel_cfg = tmp_path / "broken_kernel.toml"
    kernel_cfg.write_text("[memory\nbroken", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(kernel_cfg))

    with pytest.raises(RuntimeError, match=str(kernel_cfg)):
        rm._state_databases()


def test_unwritable_dirs_fail_safely(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    r1 = _make_release(rm.releases_dir, "rel_1", "sha1", 100)
    r2 = _make_release(rm.releases_dir, "rel_2", "sha2", 200)
    rm.current_link.symlink_to(r1)

    # Event log write failure (e.g. logs_dir is a file / unwritable) must not block rollback
    bad_logs_rm = ReleaseManager(root_dir=tmp_path)
    bad_logs_rm.logs_dir = tmp_path / "not_a_dir"
    bad_logs_rm.logs_dir.write_text("blocker", encoding="utf-8")
    bad_logs_rm._record_event("test_event", token="secret-value-123")

    # Read-only release dir when writing quarantine marker must not crash auto-rollback
    original_write_text = Path.write_text

    def fail_marker_write(self, *args, **kwargs):
        if self.name.startswith(FAILED_MARKER_NAME):
            raise PermissionError("read-only filesystem")
        return original_write_text(self, *args, **kwargs)

    with (
        patch.object(Path, "write_text", fail_marker_write),
        patch.object(rm, "_restart_services"),
        patch.object(rm, "verify_health", side_effect=[False, True]),
        pytest.raises(RuntimeError, match="automatically rolled back"),
    ):
        rm.activate_release(r2)
    assert rm.current_link.resolve() == r1.resolve()


def test_url_credentials_and_secrets_redacted_everywhere(tmp_path):
    secret_url = "https://alice:super-secret-token@github.com/org/repo.git"
    rm = ReleaseManager(root_dir=tmp_path, repo_url=secret_url)

    assert rm._sanitize_url(secret_url) == "https://github.com/org/repo.git"
    assert rm._sanitize_url("git+tok123@github.com:org/repo.git") == "github.com:org/repo.git"

    err = subprocess.CalledProcessError(128, ["git", "ls-remote", secret_url], stderr=f"fatal: {secret_url}")
    with patch("harness.release_manager.subprocess.run", side_effect=err):
        with pytest.raises(RuntimeError) as exc_info:
            rm._query_remote_sha()
        assert "super-secret-token" not in str(exc_info.value)
        assert "https://github.com/org/repo.git" in str(exc_info.value)

        status = rm.check_remote_update()
        assert "super-secret-token" not in status["error"]
        assert "super-secret-token" not in status["message"]

        with pytest.raises(RuntimeError) as fetch_exc:
            rm.fetch_upstream()
        assert "super-secret-token" not in str(fetch_exc.value)

    rm._record_event("test_secret", api_key="raw-api-key", note="Bearer abcdef123456", url=secret_url)
    raw_log = (rm.logs_dir / "release-events.jsonl").read_text(encoding="utf-8")
    assert "super-secret-token" not in raw_log
    assert "raw-api-key" not in raw_log
    assert "abcdef123456" not in raw_log
    events = _read_events(rm)
    assert events[-1]["timestamp_utc"].endswith("Z")
    assert events[-1]["api_key"] == "[REDACTED]"

    # Repro 1: SCP userinfo in stderr must be redacted in both _query_remote_sha and fetch_upstream
    scp_url = "git+tok123@github.com:org/repo.git"
    scp_rm = ReleaseManager(root_dir=tmp_path / "scp", repo_url=scp_url)
    scp_err = subprocess.CalledProcessError(128, ["git", "fetch", scp_url], stderr=f"fatal: {scp_url} not found")
    with patch("harness.release_manager.subprocess.run", side_effect=scp_err):
        with pytest.raises(RuntimeError) as q_exc:
            scp_rm._query_remote_sha()
        assert "tok123" not in str(q_exc.value)
        assert "github.com:org/repo.git" in str(q_exc.value)

        with pytest.raises(RuntimeError) as f_exc:
            scp_rm.fetch_upstream()
        assert "tok123" not in str(f_exc.value)
        assert "github.com:org/repo.git" in str(f_exc.value)

    # Repro 2: query-string token in repo_url must be redacted in _sanitize_url and event log
    q_url = "https://user:pw@example.com/r.git?token=abc&ref=main"
    q_rm = ReleaseManager(root_dir=tmp_path / "query", repo_url=q_url)
    assert q_rm._sanitize_url(q_url) == "https://example.com/r.git?token=[REDACTED]&ref=main"
    q_rm._record_event("test_query_url")
    q_log = (q_rm.logs_dir / "release-events.jsonl").read_text(encoding="utf-8")
    assert "user:pw" not in q_log
    assert "token=abc" not in q_log
    assert "token=[REDACTED]" in q_log
    assert "ref=main" in q_log


def test_structured_health_signals_and_offline_voice_degraded(tmp_path, monkeypatch, caplog):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.current_link.symlink_to(Path.cwd())
    address = f"\0jarvis-stability-{os.getpid()}"
    monkeypatch.setattr("voice.config.SOCKET_PATH", address)

    def serve_once(payload: bytes):
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(address)
            server.listen()
            server.settimeout(1.0)
            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(lambda: _reply_once(server, payload))
                probe = rm._voice_probe(1.0, os.getpid())
                fut.result()
                return probe

    def _reply_once(server: socket.socket, payload: bytes):
        with server.accept()[0] as conn:
            conn.settimeout(1.0)
            if conn.recv(1024):
                conn.sendall(payload)

    online = serve_once(b'{"connected":true}\n')
    assert online["state"] == "healthy"
    assert online["duration_ms"] >= 0

    offline = serve_once(b'{"state":"offline","connected":false}\n')
    assert offline["state"] == "degraded"
    assert "offline" in offline["reason"]
    assert offline["duration_ms"] >= 0

    # probe_health surfaces degraded state instead of silently healthy
    with patch.object(rm, "_release_pids", return_value=(os.getpid(),)), \
         patch.object(rm, "_voice_probe", return_value=offline):
        report = rm.probe_health(timeout=1.0)
    assert report["state"] == "degraded"
    assert report["services"]["jarvis-voice.service"]["state"] == "degraded"
    assert report["duration_ms"] >= 0

    # Exceptions are logged (redacted) instead of swallowed silently
    caplog.set_level(logging.WARNING, logger="jarvis.release_manager")
    with patch.object(rm, "_release_pids", side_effect=RuntimeError("ignored")), \
         patch("harness.release_manager.socket.socket.connect", side_effect=OSError("fail Bearer secret999")):
        caplog.clear()
        failed_probe = rm._voice_probe(0.5, os.getpid())
    assert failed_probe["state"] == "unavailable"
    assert "secret999" not in failed_probe["reason"]
    assert any("Voice health probe failed" in rec.message for rec in caplog.records)
    assert all("secret999" not in rec.message for rec in caplog.records)


def test_build_release_archive_timeout_cleans_staging(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    rm.sync_git_dir.mkdir()

    class _FakeProc:
        def __init__(self):
            self.stdout = None
            self.pid = 99999
            self.killed = False
            self.returncode = None

        def wait(self, timeout=None):
            if not self.killed:
                raise subprocess.TimeoutExpired(["git", "archive"], timeout or 0)
            self.returncode = -9
            return -9

        def poll(self):
            return self.returncode

        def kill(self):
            self.killed = True

    archive_proc = _FakeProc()
    tar_proc = _FakeProc()

    with (
        patch("harness.release_manager.subprocess.Popen", side_effect=[archive_proc, tar_proc]),
        pytest.raises(RuntimeError, match="Timed out"),
    ):
        rm.build_release("abcdef1234567", archive_timeout=0.05)

    assert archive_proc.killed and tar_proc.killed
    assert not list(tmp_path.glob("staging-*"))
    assert _read_events(rm)[-1]["event"] == "build_failed"


def test_build_release_rejects_bool_timeout_and_combines_stderr(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    rm.sync_git_dir.mkdir()

    for bad in (True, False, 0, -1, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="archive_timeout"):
            rm.build_release("abcdef1234567", archive_timeout=bad)  # type: ignore[arg-type]

    class _StderrProc:
        def __init__(self, rc: int, msg: bytes):
            self.stdout = None
            self.pid = 88888
            self._rc = rc
            self._msg = msg

        def wait(self, timeout=None):
            return self._rc

        def poll(self):
            return self._rc

    def fake_popen(cmd, **kwargs):
        stderr = kwargs["stderr"]
        if cmd[0] == "git":
            stderr.write(b"git warning: minor notice\n")
            return _StderrProc(0, b"")
        stderr.write(b"tar: disk full\n")
        return _StderrProc(2, b"")

    with (
        patch("harness.release_manager.subprocess.Popen", side_effect=fake_popen),
        pytest.raises(RuntimeError) as exc_info,
    ):
        rm.build_release("abcdef1234567", archive_timeout=5.0)
    assert "git warning: minor notice" in str(exc_info.value)
    assert "tar: disk full" in str(exc_info.value)


def test_ci_and_self_heal_workflows_are_hardened():
    ci = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    ci_runs = "\n".join(step.get("run", "") for job in ci["jobs"].values() for step in job.get("steps", []))
    for required in (
        "tests/test_system_integration_contracts.py",
        "tests/test_release_manager.py",
        "tests/test_release_stability.py",
        "tests/test_concurrent_background_voice.py",
        "tests/test_proactive/",
    ):
        assert required in ci_runs

    raw_heal = (REPO_ROOT / ".github/workflows/self-heal.yml").read_text(encoding="utf-8")
    heal = yaml.safe_load(raw_heal)
    assert ".venv/bin/python" not in raw_heal
    assert "bubblewrap" in raw_heal
    assert "\n            sqlite3 bwrap" not in raw_heal

    for step in heal["jobs"]["validate"]["steps"]:
        run_block = step.get("run", "")
        assert "eval " not in run_block
        assert "${{" not in run_block
