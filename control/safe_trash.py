"""SHA-256 verified safe trash, non-overwriting restore, and revisioned file snapshots.

Ported from OMA-JAR `control_core/file_actions.py` and `files.rs` invariants:
- Private 0700 trash & snapshot stores under `$XDG_STATE_HOME/jarvis/`
- `O_NOFOLLOW` symlink checks and SHA-256 digest verification before trash/undo
- Non-overwriting restore back to original vacant path (or explicit destination)
- 7-day / configurable retention metadata stored alongside trashed payloads
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class SafeTrashError(ValueError):
    """Raised when a trash, restore, or snapshot safety invariant fails."""


def _state_root() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    root = (Path(base) if base and os.path.isabs(base) else Path.home() / ".local/state") / "jarvis"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    return root


def trash_root() -> Path:
    path = _state_root() / "trash"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def snapshot_root() -> Path:
    path = _state_root() / "snapshots"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb", closefd=True) as stream:
        while chunk := stream.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_regular_target(raw_path: str | Path) -> Path:
    if not isinstance(raw_path, (str, Path)) or not str(raw_path).strip():
        raise SafeTrashError("path is required")
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    if not os.path.lexists(candidate):
        raise SafeTrashError(f"path does not exist: {candidate}")
    st = candidate.lstat()
    if stat.S_ISLNK(st.st_mode):
        raise SafeTrashError(f"refusing to trash symlink directly: {candidate}")
    if st.st_uid != os.getuid():
        raise SafeTrashError(f"refusing to operate on path not owned by current user: {candidate}")
    return candidate.resolve()


@dataclass
class TrashEntry:
    trash_id: str
    name: str
    original_path: str
    is_dir: bool
    size_bytes: int
    sha256: str | None
    mode: str
    trashed_at: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.trash_id,
            "name": self.name,
            "original_path": self.original_path,
            "is_dir": self.is_dir,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "mode": self.mode,
            "trashed_at": self.trashed_at,
        }


def _atomic_write_json(dest: Path, data: dict[str, Any]) -> None:
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=dest.parent, prefix=".meta-", mode="w", encoding="utf-8", delete=False
    ) as tmp:
        try:
            json.dump(data, tmp, indent=2, sort_keys=True)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp_path = Path(tmp.name)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, dest)
        except Exception:
            Path(tmp.name).unlink(missing_ok=True)
            raise


def safe_trash(path: str | Path, expected_sha256: str | None = None) -> dict[str, Any]:
    """Move a regular file or directory to private trash with SHA-256 verification."""
    target = _resolve_regular_target(path)
    st = target.lstat()
    is_dir = stat.S_ISDIR(st.st_mode)
    if not (is_dir or stat.S_ISREG(st.st_mode)):
        raise SafeTrashError(f"unsupported file type for trash: {target}")

    sha = None if is_dir else _sha256_file(target)
    if expected_sha256 is not None:
        if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
            raise SafeTrashError("expected_sha256 must be a 64-char hex digest")
        if is_dir or sha != expected_sha256.lower():
            raise SafeTrashError("stale_revision: SHA-256 mismatch before trashing")

    root = trash_root()
    trash_id = f"{int(time.time())}-{uuid.uuid4().hex[:12]}"
    payload_dir = root / "items"
    meta_dir = root / "meta"
    payload_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    meta_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

    dest = payload_dir / f"{trash_id}__{target.name}"
    if os.path.lexists(dest):
        raise SafeTrashError("trash destination collision")

    moved_cross_device = False
    try:
        os.rename(target, dest)
    except OSError:
        moved_cross_device = True
        if is_dir:
            shutil.copytree(target, dest, symlinks=True)
        else:
            shutil.copy2(target, dest)

    if not is_dir and _sha256_file(dest) != sha:
        if moved_cross_device:
            dest.unlink(missing_ok=True)
        else:
            try:
                os.rename(dest, target)
            except OSError:
                pass
        raise SafeTrashError("trash verification failed after move")

    if moved_cross_device:
        if is_dir:
            shutil.rmtree(target)
        else:
            target.unlink()

    entry = TrashEntry(
        trash_id=trash_id,
        name=target.name,
        original_path=str(target),
        is_dir=is_dir,
        size_bytes=st.st_size,
        sha256=sha,
        mode=oct(stat.S_IMODE(st.st_mode))[2:],
        trashed_at=time.time(),
    )
    _atomic_write_json(meta_dir / f"{trash_id}.json", entry.to_dict())
    return {"ok": True, "status": "trashed", **entry.to_dict()}


def trash_list(limit: int = 100) -> list[dict[str, Any]]:
    """List restorable items in private trash, newest first."""
    meta_dir = trash_root() / "meta"
    if not meta_dir.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for meta_file in sorted(meta_dir.glob("*.json"), reverse=True):
        if meta_file.is_symlink():
            continue
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        payload = trash_root() / "items" / f"{data.get('id')}__{data.get('name')}"
        if os.path.lexists(payload):
            data["restorable"] = not os.path.lexists(data.get("original_path", ""))
            entries.append(data)
        if len(entries) >= limit:
            break
    return entries


def trash_restore(identifier: str, destination: str | Path | None = None) -> dict[str, Any]:
    """Restore a trashed item without overwriting an existing destination."""
    if not isinstance(identifier, str) or not identifier.strip():
        raise SafeTrashError("trash item id or filename is required")
    ident = identifier.strip()
    entries = trash_list(limit=500)
    matched = [e for e in entries if e.get("id") == ident]
    if not matched:
        matched = [e for e in entries if e.get("name") == ident or e.get("original_path") == ident]
    if not matched:
        raise SafeTrashError(f"no trashed item matching {ident!r}")
    if len(matched) > 1:
        raise SafeTrashError(f"multiple trashed items match {ident!r}; specify exact id")

    entry = matched[0]
    trash_id = entry["id"]
    payload = trash_root() / "items" / f"{trash_id}__{entry['name']}"
    meta_file = trash_root() / "meta" / f"{trash_id}.json"
    if not os.path.lexists(payload):
        raise SafeTrashError("trashed payload is missing")

    if (not entry.get("is_dir") and entry.get("sha256")
            and _sha256_file(payload) != entry["sha256"]):
        raise SafeTrashError("trashed payload SHA-256 verification failed")
    dest = Path(destination).expanduser().resolve() if destination else Path(entry["original_path"])
    if os.path.lexists(dest):
        raise SafeTrashError(f"refusing to overwrite existing path: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(payload, dest)
    except OSError:
        shutil.move(str(payload), str(dest))
    meta_file.unlink(missing_ok=True)
    return {
        "ok": True,
        "status": "restored",
        "id": trash_id,
        "restored_path": str(dest),
        "sha256": entry.get("sha256"),
    }


def trash_empty(older_than_days: int | None = None) -> dict[str, Any]:
    """Permanently purge private trash (optionally only items older than N days)."""
    root = trash_root()
    items_dir = root / "items"
    meta_dir = root / "meta"
    removed = 0
    cutoff = (time.time() - older_than_days * 86400) if older_than_days is not None else None
    for entry in trash_list(limit=2000):
        if cutoff is not None and float(entry.get("trashed_at", 0)) >= cutoff:
            continue
        trash_id = entry["id"]
        payload = items_dir / f"{trash_id}__{entry['name']}"
        meta_file = meta_dir / f"{trash_id}.json"
        if payload.is_dir() and not payload.is_symlink():
            shutil.rmtree(payload)
        else:
            payload.unlink(missing_ok=True)
        meta_file.unlink(missing_ok=True)
        removed += 1
    return {"ok": True, "removed": removed, "empty": len(trash_list(limit=1)) == 0}


def create_file_snapshot(path: str | Path) -> dict[str, Any]:
    """Capture a verified SHA-256 backup snapshot before modifying a regular file."""
    target = _resolve_regular_target(path)
    if target.is_dir():
        raise SafeTrashError("snapshots only support regular files")
    with target.open('rb') as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise SafeTrashError("snapshot limit exceeded (max 1 MiB)")
    digest = hashlib.sha256(raw).hexdigest()
    key = hashlib.sha256(str(target).encode("utf-8")).hexdigest()[:24]
    snap_dir = snapshot_root()
    snap_file = snap_dir / f"{key}.bak"
    meta_file = snap_dir / f"{key}.json"
    with tempfile.NamedTemporaryFile(dir=snap_dir, prefix=".snap-", delete=False) as tmp:
        try:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.chmod(tmp.name, 0o600)
            os.replace(tmp.name, snap_file)
        except Exception:
            Path(tmp.name).unlink(missing_ok=True)
            raise
    _atomic_write_json(meta_file, {
        "path": str(target),
        "sha256": digest,
        "size_bytes": len(raw),
        "captured_at": time.time(),
    })
    return {"ok": True, "path": str(target), "sha256": digest, "size_bytes": len(raw)}


def undo_file_snapshot(path: str | Path, expected_current_sha256: str | None = None,
                       *, expected_previous_sha256: str | None = None) -> dict[str, Any]:
    """Restore the most recent SHA-256 verified snapshot for `path`."""
    target = Path(path).expanduser().resolve()
    key = hashlib.sha256(str(target).encode("utf-8")).hexdigest()[:24]
    snap_dir = snapshot_root()
    snap_file = snap_dir / f"{key}.bak"
    meta_file = snap_dir / f"{key}.json"
    if not snap_file.is_file() or not meta_file.is_file():
        raise SafeTrashError(f"no snapshot found for {target}")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    if meta.get("path") != str(target):
        raise SafeTrashError("snapshot path mismatch")
    if expected_previous_sha256 is not None and meta.get('sha256') != expected_previous_sha256:
        raise SafeTrashError('stale_revision: previous snapshot does not match expected SHA-256')
    if (expected_current_sha256 is not None
            and (not target.is_file() or _sha256_file(target) != expected_current_sha256.lower())):
        raise SafeTrashError("stale_revision: current file does not match expected SHA-256")
    raw = snap_file.read_bytes()
    if hashlib.sha256(raw).hexdigest() != meta.get("sha256"):
        raise SafeTrashError("snapshot integrity check failed")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".undo-", delete=False) as tmp:
        try:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, target)
        except Exception:
            Path(tmp.name).unlink(missing_ok=True)
            raise
    if _sha256_file(target) != meta["sha256"]:
        raise SafeTrashError("undo verification failed after restore")
    return {"ok": True, "status": "restored_snapshot", "path": str(target), "sha256": meta["sha256"]}
