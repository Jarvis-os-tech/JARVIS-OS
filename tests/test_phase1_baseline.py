"""Baseline recovery uses synthetic files only; no host inventory or services."""
import copy
import io
import json
import os
import socket
import sqlite3
import stat
import subprocess
import tarfile
from contextlib import closing

import pytest

from scripts import phase1_baseline as baseline


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    for name in baseline.REQUIRED:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("baseline fixture\n")
    for name in ("config", "state", "runtime", "home"):
        (tmp_path / name).mkdir()
    for key in tuple(os.environ):
        if key.startswith("JARVIS_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.chdir(root)
    monkeypatch.setattr(baseline, "ROOT", root)
    monkeypatch.setattr(baseline, "BACKUP_DIR", tmp_path / "private-backups")
    monkeypatch.setattr(baseline, "collect_config_state", lambda: {"fixture": True})
    return root


@pytest.fixture
def archive(sandbox):
    return baseline.create_backup()


def read_archive(path):
    with tarfile.open(path, "r:gz") as tar:
        return [(copy.copy(member), tar.extractfile(member).read() if member.isfile() else b"")
                for member in tar]


def rewrite_archive(source, target, mutate):
    entries = read_archive(source)
    mutate(entries)
    with tarfile.open(target, "w:gz") as tar:
        for member, data in entries:
            member.size = len(data) if member.isfile() else 0
            tar.addfile(member, io.BytesIO(data) if member.isfile() else None)
    return target


def alter_manifest(entries, mutate):
    for index, (member, data) in enumerate(entries):
        if member.name == "manifest.json":
            manifest = json.loads(data)
            mutate(manifest)
            entries[index] = member, json.dumps(manifest).encode()
            return
    raise AssertionError("fixture manifest missing")


def test_nested_configuration_and_complete_private_restore(sandbox, tmp_path):
    extra = sandbox / "config/omarchy/themes/jarvis/colors.toml"
    extra.parent.mkdir(parents=True)
    extra.write_text('name = "fixture"\n')
    for relative in ("config/__pycache__/ignored.pyc", "config/build/generated.txt",
                     "config/node_modules/ignored.js"):
        path = sandbox / relative
        path.parent.mkdir(parents=True)
        path.write_text("generated")
    archive = baseline.create_backup()
    assert not archive.is_relative_to(sandbox)
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert stat.S_IMODE(archive.parent.stat().st_mode) == 0o700
    destination = tmp_path / "restore"
    assert baseline.verify_restoration(archive, destination)
    assert stat.S_IMODE(destination.stat().st_mode) == 0o700
    assert (destination / "config/config.toml.example").read_bytes() == (
        sandbox / "config/config.toml.example").read_bytes()
    assert (destination / extra.relative_to(sandbox)).read_bytes() == extra.read_bytes()
    manifest = json.loads((destination / "manifest.json").read_text())
    assert set(manifest["files"]) == {
        str(path.relative_to(destination)) for path in destination.rglob("*")
        if path.is_file() and path.name != "manifest.json"
    }
    for name, entry in manifest["files"].items():
        restored = destination / name
        assert entry["type"] == "file"
        assert entry["size"] == restored.stat().st_size
        assert entry["sha256"] == baseline.file_hash(restored)
        assert stat.S_IMODE(restored.stat().st_mode) == 0o600
    assert all("node_modules" not in name and "__pycache__" not in name
               and "/build/" not in name for name in manifest["files"])
    assert any(item["status"] == "missing" and not item["required"]
               for item in manifest["inputs"])


def test_resolved_installed_configuration_runtime_and_wal_recovery(sandbox, tmp_path,
                                                                  monkeypatch, capsys):
    kernel_memory = tmp_path / "custom-kernel-memory"
    voice_memory = tmp_path / "custom-voice-memory"
    kernel_memory.mkdir()
    voice_memory.mkdir()
    kernel_config = tmp_path / "external-kernel.toml"
    kernel_config.write_text(f'[memory]\npath = "{kernel_memory}"\n')
    monkeypatch.setenv("JARVIS_CONFIG", str(kernel_config))
    voice_config = tmp_path / "config/jarvis-voice/config.toml"
    voice_config.parent.mkdir()
    voice_config.write_text(f'[memory]\npath = "{voice_memory}"\n')
    credentials = voice_config.with_name("env")
    credentials.write_text("FIXTURE_KEY=not-a-real-secret\n")
    (kernel_memory / "facts.json").write_text('{"fact": "recover me"}')
    runtime = tmp_path / "runtime/jarvis"
    runtime.mkdir()
    (runtime / "state.json").write_text('{"listening": false}')
    state = tmp_path / "state/jarvis-voice"
    state.mkdir()
    (state / "checkpoint.json").write_text('{"pending": true}')
    with closing(socket.socket(socket.AF_UNIX)) as control_socket:
        control_socket.bind(str(runtime / "control.sock"))
        with closing(sqlite3.connect(voice_memory / "sessions.db")) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE messages (body TEXT)")
            db.execute("INSERT INTO messages VALUES ('committed in WAL')")
            db.commit()
            assert (voice_memory / "sessions.db-wal").exists()
            archive = baseline.create_backup()
            destination = tmp_path / "recover-state"
            assert baseline.verify_restoration(archive, destination)
    manifest = json.loads((destination / "manifest.json").read_text())
    by_source = {entry["source"]: destination / name
                 for name, entry in manifest["files"].items()}
    for source in (kernel_config, voice_config, credentials, kernel_memory / "facts.json",
                   runtime / "state.json", state / "checkpoint.json"):
        assert by_source[str(source)].read_bytes() == source.read_bytes()
    recovered_db = by_source[str(voice_memory / "sessions.db")]
    with closing(sqlite3.connect(recovered_db)) as db:
        assert db.execute("SELECT body FROM messages").fetchall() == [("committed in WAL",)]
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert not any(name.endswith(("-wal", "-shm", "control.sock"))
                   for name in manifest["files"])
    assert any(skipped["reason"] == "non-regular runtime entry"
               for item in manifest["inputs"] for skipped in item["skipped"])
    assert "not-a-real-secret" not in capsys.readouterr().out


def test_new_config_and_data_home_state_are_preserved(sandbox, tmp_path, monkeypatch):
    data_home = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    sources = [
        tmp_path / "config/jarvis-voice/extra-policy.json",
        data_home / "jarvis-voice/data/checkpoint.json",
        data_home / "jarvis-oma/memory/graph.json",
    ]
    for source in sources:
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text('{"saved": true}')
    archive = baseline.create_backup()
    destination = tmp_path / "recover-data"
    assert baseline.verify_restoration(archive, destination)
    manifest = json.loads((destination / "manifest.json").read_text())
    restored = {entry["source"]: destination / name for name, entry in manifest["files"].items()}
    for source in sources:
        assert restored[str(source)].read_bytes() == source.read_bytes()


def test_memory_environment_override_is_resolved(sandbox, tmp_path, monkeypatch):
    memory = tmp_path / "override-memory"
    memory.mkdir()
    (memory / "facts.json").write_text("[]")
    monkeypatch.setenv("JARVIS_MEMORY_PATH", str(memory))
    archive = baseline.create_backup()
    manifest = json.loads({member.name: data for member, data in read_archive(archive)}[
        "manifest.json"])
    assert any(entry["source"] == str(memory / "facts.json")
               for entry in manifest["files"].values())


def test_legacy_baseline_remains_restorable(sandbox, tmp_path, monkeypatch):
    shell_settings = sandbox / "config/omarchy/shell.json"
    shell_settings.parent.mkdir(parents=True)
    shell_settings.write_text('{"version": 1}\n')
    current_required = baseline.REQUIRED
    monkeypatch.setattr(baseline, "REQUIRED", baseline.LEGACY_REQUIRED)
    archive = baseline.create_backup()
    monkeypatch.setattr(baseline, "REQUIRED", current_required)

    destination = tmp_path / "legacy-restore"
    assert baseline.verify_restoration(archive, destination)
    assert (destination / "config/omarchy/shell.json").read_text() == '{"version": 1}\n'


@pytest.mark.parametrize("failure", ["required", "explicit-config", "invalid-db"])
def test_required_input_errors_abort_backup(sandbox, tmp_path, monkeypatch, failure):
    if failure == "required":
        (sandbox / "config/config.toml.example").unlink()
    elif failure == "explicit-config":
        monkeypatch.setenv("JARVIS_CONFIG", str(tmp_path / "does-not-exist.toml"))
    else:
        memory = tmp_path / "state/jarvis/memory"
        memory.mkdir(parents=True)
        (memory / "sessions.db").write_bytes(b"not a SQLite database")
    with pytest.raises((OSError, ValueError, sqlite3.DatabaseError)):
        baseline.create_backup()
    assert not list(baseline.BACKUP_DIR.glob("*.tar.gz"))


def test_run_accepts_subprocess_option_overrides(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 2, "", "unavailable")

    monkeypatch.setattr(baseline.subprocess, "run", fake_run)
    result = baseline.run(["fixture-command"], check=False, text=False, capture_output=False)
    assert result.returncode == 2
    assert seen == {"check": False, "text": False, "capture_output": False}


def test_inventory_records_unavailable_and_failed_commands(monkeypatch):
    def fake_run(command, **kwargs):
        assert kwargs["check"] is False
        if command[0] == "pacman":
            raise FileNotFoundError("fixture pacman missing")
        return subprocess.CompletedProcess(command, 3, "fixture output", "fixture failure")

    monkeypatch.setattr(baseline.subprocess, "run", fake_run)
    state = baseline.collect_config_state()
    assert state["packages"]["omarchy"] == {
        "available": False, "error": "fixture pacman missing"}
    assert state["services"]["jarvis-voice.service"] == {
        "available": False, "returncode": 3,
        "stdout": "fixture output", "stderr": "fixture failure"}
    assert state["git_head"]["available"] is False


def test_inventory_timeout_discards_partial_output_and_continues(monkeypatch, capsys):
    def fake_run(command, *, timeout, **kwargs):
        assert 0 < timeout < float("inf")
        if command[:2] == ["git", "status"]:
            raise subprocess.TimeoutExpired(command, timeout, output=b"private-stdout",
                                            stderr=b"private-stderr")
        return subprocess.CompletedProcess(command, 0, "fixture result", "")

    monkeypatch.setattr(baseline.subprocess, "run", fake_run)
    state = baseline.collect_config_state()
    assert state["git_dirty"]["available"] is False
    assert "timed out" in state["git_dirty"]["error"]
    assert state["kernel"]["stdout"] == "fixture result"
    assert state["services"]["jarvis-monitor.service"]["available"] is True
    captured = capsys.readouterr()
    assert "private-" not in json.dumps(state) + captured.out + captured.err


@pytest.mark.parametrize("key", ["version", "state.json", "sha256", "status"])
def test_duplicate_manifest_keys_rejected_before_restore(archive, tmp_path, key):
    def mutate(entries):
        for index, (member, data) in enumerate(entries):
            if member.name == "manifest.json":
                field = json.dumps(key).encode() + b":"
                # A last-key-wins parser would still see the original valid manifest.
                duplicate = data.replace(field, field + b"null," + field, 1)
                assert duplicate != data and json.loads(duplicate) == json.loads(data)
                entries[index] = member, duplicate
                return

    damaged = rewrite_archive(archive, tmp_path / "duplicate.tar.gz", mutate)
    destination = tmp_path / "must-not-restore"
    assert not baseline.verify_restoration(damaged, destination)
    assert not destination.exists()


@pytest.mark.parametrize("damage", [
    "missing-manifest", "truncated-manifest", "missing-entry", "missing-record",
    "missing-record-field", "invalid-manifest-type", "missing-input-mapping",
    "wrong-source", "wrong-type", "wrong-size", "wrong-hash", "missing-required",
    "replaced", "truncated-file", "directory", "extra", "duplicate",
])
def test_corrupt_or_incomplete_archive_is_rejected(archive, tmp_path, damage):
    required = "config/config.toml.example"

    def mutate(entries):
        if damage == "missing-manifest":
            entries[:] = [(m, d) for m, d in entries if m.name != "manifest.json"]
        elif damage == "truncated-manifest":
            entries[:] = [(m, b'{"files":' if m.name == "manifest.json" else d)
                          for m, d in entries]
        elif damage == "missing-entry":
            entries[:] = [(m, d) for m, d in entries if m.name != required]
        elif damage == "missing-record":
            alter_manifest(entries, lambda manifest: manifest["files"].pop(required))
        elif damage == "missing-record-field":
            alter_manifest(entries, lambda manifest: manifest["files"][required].pop("sha256"))
        elif damage == "invalid-manifest-type":
            alter_manifest(entries, lambda manifest: manifest.update(files=[]))
        elif damage == "missing-input-mapping":
            alter_manifest(entries, lambda manifest: manifest.update(inputs=[]))
        elif damage == "missing-required":
            alter_manifest(entries, lambda manifest: manifest.pop("required"))
        elif damage in {"wrong-source", "wrong-type", "wrong-size", "wrong-hash"}:
            field, value = {"wrong-source": ("source", "/wrong/source"),
                            "wrong-type": ("type", "directory"),
                            "wrong-size": ("size", 999999),
                            "wrong-hash": ("sha256", "0" * 64)}[damage]
            alter_manifest(entries, lambda manifest: manifest["files"][required].update({field: value}))
        elif damage in {"replaced", "truncated-file", "directory"}:
            for index, (member, data) in enumerate(entries):
                if member.name == required:
                    if damage == "directory":
                        member.type = tarfile.DIRTYPE
                    entries[index] = member, b"x" * len(data) if damage == "replaced" else data[:1]
        elif damage == "extra":
            entries.append((tarfile.TarInfo("unexpected.txt"), b"unexpected"))
        elif damage == "duplicate":
            entries.append(copy.deepcopy(entries[-1]))

    damaged = rewrite_archive(archive, tmp_path / "damaged.tar.gz", mutate)
    destination = tmp_path / "must-not-restore"
    assert not baseline.verify_restoration(damaged, destination)
    assert not destination.exists()


@pytest.mark.parametrize("kind", ["traversal", "absolute", "symlink", "hardlink"])
def test_archive_escape_and_link_entries_never_extract(archive, tmp_path, kind):
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched")

    def mutate(entries):
        member = tarfile.TarInfo({"traversal": "../outside.txt", "absolute": str(outside),
                                  "symlink": "link", "hardlink": "hardlink"}[kind])
        if kind in {"symlink", "hardlink"}:
            member.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
            member.linkname = str(outside)
        entries.append((member, b"overwrite"))

    damaged = rewrite_archive(archive, tmp_path / "hostile.tar.gz", mutate)
    destination = tmp_path / "unsafe-restore"
    assert not baseline.verify_restoration(damaged, destination)
    assert outside.read_text() == "untouched"
    assert not destination.exists()


@pytest.mark.parametrize("truncation", ["payload", "gzip-trailer"])
def test_truncated_archive_is_rejected(archive, tmp_path, truncation):
    data = archive.read_bytes()
    truncated = tmp_path / "truncated.tar.gz"
    truncated.write_bytes(data[:len(data) // 2] if truncation == "payload" else data[:-8])
    destination = tmp_path / "truncated-restore"
    assert not baseline.verify_restoration(truncated, destination)
    assert not destination.exists()


@pytest.mark.parametrize("kind", ["directory", "file", "symlink"])
def test_preexisting_restore_destination_is_not_modified(archive, tmp_path, kind):
    destination = tmp_path / "existing"
    if kind == "directory":
        destination.mkdir()
        protected = destination / "keep.txt"
        protected.write_text("untouched")
    elif kind == "file":
        protected = destination
        protected.write_text("untouched")
    else:
        protected = tmp_path / "protected.txt"
        protected.write_text("untouched")
        destination.symlink_to(protected)
    assert not baseline.verify_restoration(archive, destination)
    assert protected.read_text() == "untouched"
    if kind == "directory":
        assert list(destination.iterdir()) == [protected]


def test_restore_outside_temporary_root_is_rejected(archive, tmp_path, monkeypatch):
    temporary_root = tmp_path / "allowed-temporary-root"
    temporary_root.mkdir()
    monkeypatch.setattr(baseline.tempfile, "gettempdir", lambda: str(temporary_root))
    destination = tmp_path / "not-temporary"
    assert not baseline.verify_restoration(archive, destination)
    assert not destination.exists()


def test_backup_collision_preserves_existing_archive(sandbox, monkeypatch):
    baseline.BACKUP_DIR.mkdir(mode=0o700)
    existing = baseline.BACKUP_DIR / "phase1-baseline-123.tar.gz"
    existing.write_bytes(b"existing recovery data")
    monkeypatch.setattr(baseline.time, "time_ns", lambda: 123)
    with pytest.raises(FileExistsError):
        baseline.create_backup()
    assert existing.read_bytes() == b"existing recovery data"
