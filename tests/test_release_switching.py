import json
import os
import socket
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from harness.release_manager import ReleaseManager


@pytest.fixture(autouse=True)
def isolated_release_state(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'config'))
    monkeypatch.delenv('JARVIS_CONFIG', raising=False)
    monkeypatch.delenv('JARVIS_MEMORY_PATH', raising=False)


def test_atomic_activation_and_previous_link(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    releases = tmp_path / "releases"
    releases.mkdir(parents=True)
    r1 = releases / "rel_1"
    r1.mkdir()
    (r1 / "release.json").write_text(json.dumps({"commit": "sha1"}))
    r2 = releases / "rel_2"
    r2.mkdir()
    (r2 / "release.json").write_text(json.dumps({"commit": "sha2"}))

    # Activate r1
    with patch.object(rm, "verify_health", return_value=True), patch.object(rm, "_restart_services"):
        meta = rm.activate_release(r1)
        assert meta["commit"] == "sha1"
        assert (tmp_path / "current").resolve() == r1.resolve()
        assert not (tmp_path / "previous").exists()

    # Activate r2
    with patch.object(rm, "verify_health", return_value=True), patch.object(rm, "_restart_services"):
        meta = rm.activate_release(r2)
        assert meta["commit"] == "sha2"
        assert (tmp_path / "current").resolve() == r2.resolve()
        assert (tmp_path / "previous").resolve() == r1.resolve()

def test_auto_rollback_on_health_failure(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    releases = tmp_path / "releases"
    releases.mkdir(parents=True)
    r1 = releases / "rel_1"
    r1.mkdir()
    (r1 / "release.json").write_text(json.dumps({"commit": "sha1"}))
    r2 = releases / "rel_2"
    r2.mkdir()
    (r2 / "release.json").write_text(json.dumps({"commit": "sha2"}))

    # Activate initial release r1
    with patch.object(rm, "verify_health", return_value=True), patch.object(rm, "_restart_services"):
        rm.activate_release(r1)
        assert (tmp_path / "current").resolve() == r1.resolve()

    # Attempt to activate r2, but health check fails!
    with patch.object(rm, "verify_health", side_effect=[False, True]), patch.object(rm, "_restart_services"):
        with pytest.raises(RuntimeError, match="Health probe failed.*rolled back"):
            rm.activate_release(r2)
        # Verify it automatically restored r1
        assert (tmp_path / "current").resolve() == r1.resolve()

def test_manual_rollback(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    releases = tmp_path / "releases"
    releases.mkdir(parents=True)
    r1 = releases / "rel_1"
    r1.mkdir()
    (r1 / "release.json").write_text(json.dumps({"commit": "sha1"}))
    r2 = releases / "rel_2"
    r2.mkdir()
    (r2 / "release.json").write_text(json.dumps({"commit": "sha2"}))

    with patch.object(rm, "verify_health", return_value=True), patch.object(rm, "_restart_services"):
        rm.activate_release(r1)
        rm.activate_release(r2)
        assert (tmp_path / "current").resolve() == r2.resolve()
        assert (tmp_path / "previous").resolve() == r1.resolve()

        # Rollback
        meta = rm.rollback()
        assert meta["commit"] == "sha1"
        assert (tmp_path / "current").resolve() == r1.resolve()
        assert (tmp_path / "previous").resolve() == r2.resolve()

def test_state_snapshot(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    data = tmp_path / "data"
    data.mkdir(parents=True)
    db1 = data / "sessions.db"
    source = sqlite3.connect(db1)
    source.execute("PRAGMA journal_mode=WAL")
    source.execute("PRAGMA wal_autocheckpoint=0")
    source.execute("CREATE TABLE sessions (value TEXT)")
    source.execute("INSERT INTO sessions VALUES ('committed in WAL')")
    source.commit()
    assert Path(str(db1) + '-wal').exists()

    with patch('harness.release_manager.time.time_ns', return_value=123):
        first = rm.snapshot_state()
        second = rm.snapshot_state()
    source.close()

    assert len(first) == len(second) == 1
    assert first[0] != second[0]
    assert "sessions.db.bak." in first[0].name
    with sqlite3.connect(first[0]) as backup:
        assert backup.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert backup.execute('SELECT value FROM sessions').fetchone() == ('committed in WAL',)


def test_release_snapshots_configured_state_outside_runtime(tmp_path):
    config = tmp_path / 'config/jarvis-voice/config.toml'
    config.parent.mkdir(parents=True)
    config.write_text(f'[memory]\npath="{tmp_path}/store"\n[control.tasks]\nroot="{tmp_path}/jobs"\n')
    sources = ['store/knowledge.db', 'store/mobile/sessions.db', 'jobs/tasks.sqlite3',
               'state/jarvis/workflows.sqlite', 'proactive/proactive.db']
    for name in sources + ['store/unrelated.db']:
        db = tmp_path / name
        db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(db) as conn:
            conn.execute('CREATE TABLE records (id INTEGER)')
            conn.execute('INSERT INTO records VALUES (42)')
        conn.close()
    backups = ReleaseManager(tmp_path / 'runtime').snapshot_state()
    assert {str(p.relative_to(tmp_path)).split('.bak.')[0] for p in backups} == set(sources)
    for backup in backups:
        assert not backup.stat().st_mode & 0o077
        with sqlite3.connect(backup) as conn:
            assert conn.execute('SELECT id FROM records').fetchone() == (42,)
        conn.close()


def test_invalid_database_stops_activation_without_false_backup(tmp_path):
    rm = ReleaseManager(root_dir=tmp_path)
    rm.init_directories()
    (rm.data_dir / 'broken.db').write_text('not a sqlite database')
    candidate = rm.releases_dir / 'candidate'
    candidate.mkdir()
    (candidate / 'release.json').write_text(json.dumps({'commit': 'candidate'}))

    with patch.object(rm, '_switch_release_locked') as switch, pytest.raises(RuntimeError, match='release activation stopped'):
        rm.activate_release(candidate)
    switch.assert_not_called()
    assert not list(rm.data_dir.glob('*.bak.*'))
    assert not list(rm.data_dir.glob('.*.backup.*.tmp'))

@pytest.fixture
def release_history(tmp_path):
    rm = ReleaseManager(tmp_path)
    rm.init_directories()
    releases = []
    for name in ('older', 'working', 'candidate'):
        release = rm.releases_dir / name
        release.mkdir()
        (release / 'release.json').write_text(json.dumps({'commit': name}))
        releases.append(release)
    rm.current_link.symlink_to(releases[1])
    rm.previous_link.symlink_to(releases[0])
    return rm, releases


@pytest.mark.parametrize('failure', [
    subprocess.TimeoutExpired('systemctl', 30),
    subprocess.CalledProcessError(1, 'systemctl'),
])
def test_restart_failure_restores_both_pointers(release_history, failure):
    rm, (older, working, candidate) = release_history
    with patch.object(rm, '_restart_services', side_effect=[failure, None]), \
         patch.object(rm, 'verify_health', return_value=True), pytest.raises(RuntimeError, match='automatically rolled back'):
        rm.activate_release(candidate)
    assert rm.current_link.resolve() == working
    assert rm.previous_link.resolve() == older


def test_health_failure_preserves_older_rollback_target(release_history):
    rm, (older, working, candidate) = release_history
    with patch.object(rm, '_restart_services'), \
         patch.object(rm, 'verify_health', side_effect=[False, True]), pytest.raises(RuntimeError, match='automatically rolled back'):
        rm.activate_release(candidate)
    assert rm.current_link.resolve() == working
    assert rm.previous_link.resolve() == older


def test_failed_manual_rollback_restores_working_release(release_history):
    rm, (older, working, _) = release_history
    with patch.object(rm, '_restart_services'), \
         patch.object(rm, 'verify_health', side_effect=[False, True]), pytest.raises(RuntimeError, match='automatically rolled back'):
        rm.rollback()
    assert rm.current_link.resolve() == working
    assert rm.previous_link.resolve() == older


def test_recovery_failure_is_reported(release_history):
    rm, (_, working, candidate) = release_history
    with patch.object(rm, '_restart_services'), \
         patch.object(rm, 'verify_health', side_effect=[False, False]), pytest.raises(RuntimeError, match='recovery failed'):
        rm.activate_release(candidate)
    assert rm.current_link.resolve() == working


def test_first_activation_failure_removes_current(tmp_path):
    rm = ReleaseManager(tmp_path)
    candidate = tmp_path / 'candidate'
    candidate.mkdir()
    (candidate / 'release.json').write_text('{}')
    with patch.object(rm, '_restart_services'), patch.object(rm, 'verify_health', return_value=False), pytest.raises(RuntimeError, match='no previous active release'):
        rm.activate_release(candidate)
    assert not rm.current_link.is_symlink()


@pytest.mark.parametrize('code', [1, 128])
def test_update_cannot_discard_active_history(release_history, code):
    rm, (older, working, _) = release_history
    with patch.object(rm, 'fetch_upstream', return_value='older'), \
         patch('harness.release_manager.subprocess.run', return_value=subprocess.CompletedProcess([], code)), \
         patch.object(rm, 'build_release') as build, pytest.raises(RuntimeError, match='ancestry'):
        rm.apply_update()
    build.assert_not_called()
    assert rm.current_link.resolve() == working
    assert rm.previous_link.resolve() == older


def service_status(voice_pid, voice_state='active'):
    return f'Id=jarvis-voice.service\nMainPID={voice_pid}\nActiveState={voice_state}\n'

def test_release_does_not_wake_stopped_voice_via_session(tmp_path):
    manager = ReleaseManager(tmp_path)
    manager._services = ()
    units = manager.current_link / 'systemd'
    units.mkdir(parents=True)
    states = {'voice': 'inactive', 'monitor': 'inactive', 'session': 'active', 'os-bridge': 'active'}
    blocks = []
    for name, state in states.items():
        unit = f'jarvis-{name}.service'
        (units / unit).touch()
        blocks.append(f'Id={unit}\nActiveState={state}\nUnitFileState=enabled')
    with patch('harness.release_manager.subprocess.run') as run:
        run.return_value.stdout = '\n\n'.join(blocks)
        manager._restart_services()
        restarts = [call.args[0][3:] for call in run.call_args_list if call.args[0][2] == 'restart']
    assert restarts == [['jarvis-os-bridge.service']]


@pytest.mark.parametrize("worker_failed", [False, True])
def test_session_check_waits_for_workers(tmp_path, worker_failed):
    manager = ReleaseManager(tmp_path)
    manager._services = ("jarvis-session.service", "jarvis-voice.service", "jarvis-os-bridge.service")
    running = set()
    checked = []

    def systemctl(command, **kwargs):
        if command[2] != "restart":
            return
        if "jarvis-session.service" in command:
            checked.append(running.copy())
        elif worker_failed:
            raise subprocess.CalledProcessError(1, command)
        else:
            running.update(command[3:])

    with patch("harness.release_manager.subprocess.run", side_effect=systemctl):
        if worker_failed:
            with pytest.raises(subprocess.CalledProcessError):
                manager._restart_services()
            assert not checked
        else:
            manager._restart_services()
            assert checked == [{"jarvis-voice.service", "jarvis-os-bridge.service"}]


@pytest.mark.parametrize("state,result,code,expected", [
    ("exited", "success", 0, (0,)),
    ("start", "success", 0, None),
    ("exited", "exit-code", 1, None),
    ("exited", "success", 1, None),
])
def test_session_check_requires_successful_oneshot(tmp_path, state, result, code, expected):
    manager = ReleaseManager(tmp_path)
    manager.current_link.symlink_to(Path.cwd())
    manager._services = ("jarvis-session.service",)
    output = ("Id=jarvis-session.service\nActiveState=active\nMainPID=0\n"
              f"SubState={state}\nResult={result}\nExecMainStatus={code}\n")
    with patch('harness.release_manager.subprocess.run', return_value=subprocess.CompletedProcess([], 0, output)):
        assert manager._release_pids(1) == expected


@pytest.mark.parametrize('state', ['failed', 'activating', 'inactive'])
def test_health_rejects_unhealthy_services(tmp_path, state):
    rm = ReleaseManager(tmp_path)
    rm.current_link.symlink_to(Path.cwd())
    output = service_status(os.getpid(), state)
    with patch('harness.release_manager.subprocess.run', return_value=subprocess.CompletedProcess([], 0, output)):
        assert rm._release_pids(1) is None


def test_health_rejects_other_release_even_when_active(tmp_path):
    rm = ReleaseManager(tmp_path)
    rm.current_link.symlink_to(Path.cwd())
    with subprocess.Popen(['sleep', '10'], cwd=tmp_path) as other:
        try:
            output = service_status(other.pid)
            with patch('harness.release_manager.subprocess.run', return_value=subprocess.CompletedProcess([], 0, output)):
                assert rm._release_pids(1) is None
        finally:
            other.terminate()


@pytest.mark.parametrize('same_owner', [True, False])
def test_health_checks_voice_socket_owner(tmp_path, monkeypatch, same_owner):
    rm = ReleaseManager(tmp_path)
    address = f'\0jarvis-release-{os.getpid()}'
    monkeypatch.setattr('voice.config.SOCKET_PATH', address)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(address)
        server.listen()
        def respond():
            with server.accept()[0] as client:
                client.settimeout(1)
                if client.recv(1024):
                    client.sendall(b'{"connected":true}\n')

        server.settimeout(1)
        with ThreadPoolExecutor(max_workers=1) as pool:
            response = pool.submit(respond)
            pid = os.getpid() if same_owner else os.getpid() + 1
            assert rm._voice_ready(1, pid) is same_owner
            response.result()


def test_health_requires_sustained_activity(tmp_path):
    rm = ReleaseManager(tmp_path)
    rm.current_link.symlink_to(Path.cwd())
    output = service_status(os.getpid())
    with patch('harness.release_manager.subprocess.run',
               return_value=subprocess.CompletedProcess([], 0, output)) as run, \
         patch.object(rm, '_voice_ready', return_value=True) as voice, \
         patch('harness.release_manager.time.sleep'), \
         patch('harness.release_manager.time.monotonic', side_effect=[0, 0, 0, 0, 0, 0.5, 0.5, 0.5, 1.1]):
        assert rm.verify_health(timeout=2)
    assert run.call_count == 2
    assert voice.call_count == 2
    assert 'jarvis-voice.service' in run.call_args.args[0]


def test_crash_loop_does_not_pass_sustained_health(tmp_path):
    rm = ReleaseManager(tmp_path)
    with patch.object(rm, '_release_pids', side_effect=[(11,), (13,)]), \
         patch.object(rm, '_voice_ready', return_value=True), \
         patch('harness.release_manager.time.sleep'), \
         patch('harness.release_manager.time.monotonic', side_effect=[0, 0, 0, 0, 0, 0.5, 0.5, 0.5, 1.1, 1.1, 3]):
        assert not rm.verify_health(timeout=2)


def test_active_services_without_responding_voice_are_unhealthy(tmp_path):
    rm = ReleaseManager(tmp_path)
    with patch.object(rm, '_release_pids', return_value=(11,)), \
         patch.object(rm, '_voice_ready', return_value=False) as voice, \
         patch('harness.release_manager.time.sleep'), \
         patch('harness.release_manager.time.monotonic', side_effect=[0, 0, 0, 0, 0.1, 0.1, 2]):
        assert not rm.verify_health(timeout=1)
    voice.assert_called_once()
