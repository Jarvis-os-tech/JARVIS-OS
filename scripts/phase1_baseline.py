#!/usr/bin/env python3
"""Phase 1 baseline preservation and restoration for JARVIS OS.

Creates a consistent backup of configuration and state before changes,
and provides verified restoration on safe copies. Does not modify
boot settings or active services.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zlib
from contextlib import closing
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
BACKUP_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "jarvis/phase1-backups"
REQUIRED = (
    "config/config.toml.example", "systemd/monitor.service", "systemd/os-speaker.service",
    "scripts/behavior_gate.py", "scripts/develop.py",
    "pytest.ini", "requirements.txt", "requirements-dev.txt",
)

LEGACY_REQUIRED = (
    "config/config.toml.example", "config/omarchy/shell.json",
    "systemd/monitor.service", "systemd/os-speaker.service",
    "scripts/behavior_gate.py", "scripts/develop.py",
    "pytest.ini", "requirements.txt", "requirements-dev.txt",
)
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
             "node_modules", ".venv", "venv", "build", "dist", "cache"}


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    options = {"check": True, "capture_output": True, "text": True}
    options.update(kwargs)
    return subprocess.run(cmd, check=options.pop("check", True), **options)


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _inventory(cmd: list[str], **kwargs) -> dict:
    try:
        result = run(cmd, check=False, timeout=5, **kwargs)
    except subprocess.TimeoutExpired:
        return {"available": False, "error": "Inventory command timed out"}
    except OSError as error:
        return {"available": False, "error": str(error)}
    return {"available": result.returncode == 0, "returncode": result.returncode,
            "stdout": result.stdout.strip(), "stderr": result.stderr.strip()}


def collect_config_state() -> dict:
    """Record availability as well as failures; never inventory credential values."""
    return {
        "timestamp": time.time(),
        "git_head": _inventory(["git", "rev-parse", "HEAD"], cwd=ROOT),
        "git_dirty": _inventory(["git", "status", "--porcelain"], cwd=ROOT),
        "kernel": _inventory(["uname", "-r"]),
        "packages": {pkg: _inventory(["pacman", "-Q", pkg]) for pkg in (
            "linux-jarvisos", "linux-omarchy", "omarchy", "limine",
            "quickshell", "sddm", "uwsm", "snapper")},
        "services": {svc: _inventory([
            "systemctl", "--user", "show", svc, "-p", "ActiveState,UnitFileState"
        ]) for svc in ("jarvis-awareness.service", "jarvis-voice.service",
                      "jarvis-os-bridge.service", "jarvis-monitor.service")},
    }


def _backup_inputs():
    # Resolve with the application's loaders, without loading credentials or starting services.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from kernel.config import _find_config_file, load_config
    from memory.config import load_config as load_memory_config
    from memory.paths import get_config_dir

    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    runtime_home = Path(os.environ.get("XDG_RUNTIME_DIR") or state_home)
    kernel_path = _find_config_file()
    if os.environ.get("JARVIS_CONFIG") and kernel_path is None:
        raise FileNotFoundError("Explicit JARVIS_CONFIG is unavailable")
    kernel = load_config(kernel_path)
    voice_path = config_home / "jarvis-voice/config.toml"
    voice = load_memory_config(voice_path if voice_path.is_file() else None)
    inputs = [(ROOT / name, name, True) for name in
              ("config", "systemd", "scripts/behavior_gate.py", "scripts/develop.py",
               "pytest.ini", "requirements.txt", "requirements-dev.txt")]
    inputs += [(ROOT / ".env", "installed/project.env", False)]
    for name in ("jarvis", "jarvis-oma", "jarvis-voice", "omarchy-voice", "omarchy"):
        inputs.append((config_home / name, f"installed/config/{name}", False))
    if kernel_path is not None:
        inputs.append((kernel_path, "installed/kernel-config/" + kernel_path.name, True))
    for name in ("jarvis", "jarvis-oma", "omarchy-voice"):
        inputs.append((state_home / name, f"installed/state/{name}", False))
    if runtime_home != state_home:
        for name in ("jarvis", "omarchy-voice"):
            inputs.append((runtime_home / name, f"installed/runtime/{name}", False))
    for name in ("jarvis-runtime/data", "jarvis-oma/memory"):
        inputs.append((data_home / name, f"installed/data/{name}", False))
    memory_roots = {Path(cfg.memory.path or get_config_dir()).expanduser().absolute()
                    for cfg in (kernel, voice)}
    for index, path in enumerate(sorted(memory_roots)):
        if any(path.is_relative_to(source.absolute()) for source, _, _ in inputs if source.is_dir()):
            continue
        inputs.append((path, f"installed/memory/{index}", False))
    return inputs


def _snapshot(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with source.open("rb") as stream:
        sqlite = stream.read(16) == b"SQLite format 3\x00"
    if sqlite or source.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db, closing(
            sqlite3.connect(target)
        ) as backup:
            db.backup(backup)
    else:
        shutil.copyfile(source, target)
    target.chmod(0o600)


def create_backup() -> Path:
    """Snapshot configuration and SQLite state into a private, self-describing archive."""
    if BACKUP_DIR.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Backup storage must be outside the worktree")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = BACKUP_DIR.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Backup storage must be an owned private directory")
    inputs = _backup_inputs()
    for name in REQUIRED:
        if not (ROOT / name).is_file():
            raise FileNotFoundError(f"Required baseline file missing: {name}")
    manifest = {"version": 1, "files": {}, "inputs": [], "required": list(REQUIRED)}
    backup_file = BACKUP_DIR / f"phase1-baseline-{time.time_ns()}.tar.gz"
    with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=BACKUP_DIR) as temporary:
        staging = Path(temporary)

        def copy_input(source, archive, required):
            record = {"source": str(source.absolute()), "archive": archive,
                      "required": required, "files": [], "skipped": []}
            manifest["inputs"].append(record)
            if not source.exists() and not source.is_symlink():
                if required:
                    raise FileNotFoundError(source)
                record["status"] = "missing"
                return
            record["status"] = "present"

            def visit(path, name, parents):
                resolved = path.resolve(strict=True)
                if resolved == BACKUP_DIR.resolve():
                    record["skipped"].append({"source": str(path), "reason": "backup storage"})
                    return
                mode = resolved.stat().st_mode
                if stat.S_ISDIR(mode):
                    if resolved in parents:
                        raise ValueError(f"Configuration directory cycle: {path}")
                    for child in sorted(path.iterdir()):
                        if child.name in SKIP_DIRS or child.suffix in {".pyc", ".pyo"}:
                            record["skipped"].append({"source": str(child), "reason": "generated artifact"})
                            continue
                        visit(child, name + "/" + child.name, parents | {resolved})
                elif stat.S_ISREG(mode):
                    # WAL/SHM belong to the online SQLite backup, not independent file copies.
                    if path.name.endswith(("-wal", "-shm", "-journal")):
                        base = path.with_name(path.name.rsplit("-", 1)[0])
                        if base.is_file():
                            with base.open("rb") as stream:
                                if stream.read(16) == b"SQLite format 3\x00":
                                    record["skipped"].append({"source": str(path), "reason": "SQLite sidecar"})
                                    return
                    if name in manifest["files"]:
                        raise ValueError(f"Duplicate archive identity: {name}")
                    target = staging / name
                    _snapshot(path, target)
                    manifest["files"][name] = {
                        "source": str(path.absolute()), "type": "file",
                        "size": target.stat().st_size, "sha256": file_hash(target),
                    }
                    record["files"].append(name)
                else:
                    if required:
                        raise ValueError(f"Required input is not a regular file: {path}")
                    record["skipped"].append({"source": str(path), "reason": "non-regular runtime entry"})

            visit(source, archive, frozenset())

        for source, archive, required in inputs:
            copy_input(source, archive, required)
        state_file = staging / "state.json"
        state_file.write_text(json.dumps(collect_config_state(), indent=2), encoding="utf-8")
        state_file.chmod(0o600)
        manifest["files"]["state.json"] = {
            "source": "inventory", "type": "file",
            "size": state_file.stat().st_size, "sha256": file_hash(state_file),
        }
        manifest_file = staging / "manifest.json"
        manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        manifest_file.chmod(0o600)
        archive_created = False
        try:
            with backup_file.open("xb") as output:
                archive_created = True
                os.fchmod(output.fileno(), 0o600)
                with tarfile.open(fileobj=output, mode="w:gz") as tar:
                    for name in ["manifest.json", *manifest["files"]]:
                        tar.add(staging / name, arcname=name, recursive=False)
        except Exception:
            if archive_created:
                backup_file.unlink(missing_ok=True)
            raise
    print(f"Created backup: {backup_file}")
    return backup_file


def _safe_name(name):
    if (not isinstance(name, str) or not name or PurePosixPath(name).is_absolute()
            or any(part in {"", ".", ".."} for part in name.split("/"))
            or "\\" in name or "\x00" in name):
        raise ValueError("Unsafe archive identity")
    return name


def _manifest_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate manifest key")
    return result


def _validate_manifest(manifest):
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise ValueError("Missing or unsupported manifest")
    files = manifest.get("files")
    inputs = manifest.get("inputs")
    required = manifest.get("required")
    if (not isinstance(files, dict) or not isinstance(inputs, list)
            or required not in (list(REQUIRED), list(LEGACY_REQUIRED))
            or not set(required).issubset(files) or "state.json" not in files):
        raise ValueError("Incomplete manifest")
    claimed = set()
    for item in inputs:
        if (not isinstance(item, dict) or not isinstance(item.get("source"), str)
                or type(item.get("required")) is not bool
                or item.get("status") not in {"present", "missing"}
                or not isinstance(item.get("files"), list)
                or not isinstance(item.get("skipped"), list)):
            raise ValueError("Invalid input inventory")
        archive = _safe_name(item.get("archive"))
        if item["status"] == "missing" and (item["required"] or item["files"]):
            raise ValueError("Required input missing")
        for name in item["files"]:
            _safe_name(name)
            if name in claimed or (name != archive and not name.startswith(archive + "/")):
                raise ValueError("Invalid input file mapping")
            entry = files.get(name)
            if (not isinstance(entry, dict)
                    or entry.get("source") != item["source"] + name[len(archive):]):
                raise ValueError("Source/archive identity mismatch")
            claimed.add(name)
    if claimed != set(files) - {"state.json"}:
        raise ValueError("Incomplete input file mapping")
    for name, entry in files.items():
        _safe_name(name)
        if (name == "manifest.json" or not isinstance(entry, dict)
                or not isinstance(entry.get("source"), str) or not entry["source"]
                or entry.get("type") != "file" or type(entry.get("size")) is not int
                or entry["size"] < 0 or not isinstance(entry.get("sha256"), str)
                or len(entry["sha256"]) != 64
                or any(c not in "0123456789abcdef" for c in entry["sha256"])):
            raise ValueError("Invalid manifest file record")
    return files


def verify_restoration(backup_path: Path, test_dir: Path) -> bool:
    """Validate all members before writing only regular files to a fresh temporary tree."""
    created = False
    try:
        test_dir = Path(test_dir).absolute()
        if (test_dir.exists() or test_dir.is_symlink()
                or not test_dir.parent.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())):
            raise ValueError("Restore destination must be a fresh temporary directory")
        with tarfile.open(backup_path, "r:gz") as tar:
            members = {}
            for member in tar:
                name = _safe_name(member.name)
                if member.type not in {tarfile.REGTYPE, tarfile.AREGTYPE} or name in members:
                    raise ValueError("Archive contains a link, non-file, or duplicate member")
                members[name] = member
            while chunk := tar.fileobj.read(65536):
                if chunk.strip(b"\x00"):
                    raise ValueError("Unexpected trailing archive data")
            if "manifest.json" not in members:
                raise ValueError("Missing manifest")
            with tar.extractfile(members["manifest.json"]) as stream:
                files = _validate_manifest(json.load(stream, object_pairs_hook=_manifest_object))
            if set(members) != set(files) | {"manifest.json"}:
                raise ValueError("Missing or unexpected archive members")
            for name, entry in files.items():
                if members[name].size != entry["size"]:
                    raise ValueError("Archive size mismatch")
                digest = hashlib.sha256()
                with tar.extractfile(members[name]) as stream:
                    while chunk := stream.read(65536):
                        digest.update(chunk)
                if digest.hexdigest() != entry["sha256"]:
                    raise ValueError("Archive hash mismatch")
            test_dir.mkdir(mode=0o700)
            created = True
            # Manual extraction deliberately avoids version-dependent extractall filters.
            for name, member in members.items():
                target = test_dir / name
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with tar.extractfile(member) as source, target.open("xb") as output:
                    os.fchmod(output.fileno(), 0o600)
                    shutil.copyfileobj(source, output)
        print(f"Restoration verified on safe copy: {test_dir}")
        return True
    except (OSError, ValueError, TypeError, KeyError, EOFError, tarfile.TarError, zlib.error) as error:
        if created:
            shutil.rmtree(test_dir)
        print(f"RESTORATION FAILED: {error}")
        return False


def list_backups() -> list[Path]:
    """List available backups sorted by time."""
    if not BACKUP_DIR.exists():
        return []
    return sorted(BACKUP_DIR.glob("phase1-baseline-*.tar.gz"), reverse=True)


def main():
    parser = argparse.ArgumentParser(description="Phase 1 baseline preservation")
    parser.add_argument("action", choices=["backup", "restore-test", "list"],
                        help="Action to perform")
    parser.add_argument("--backup", type=Path, help="Backup file for restore-test")
    args = parser.parse_args()

    if args.action == "backup":
        create_backup()
    elif args.action == "list":
        for b in list_backups():
            print(b)
    elif args.action == "restore-test":
        if not args.backup:
            print("ERROR: --backup required for restore-test")
            return 1
        test_dir = Path(tempfile.gettempdir()) / f"jarvis-phase1-restore-{time.time_ns()}"
        if not verify_restoration(args.backup, test_dir):
            return 1
        print("Phase 1 baseline restoration demonstrated successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())