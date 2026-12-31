"""Constrained workspace file operations for tiered capabilities."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from filesystem.filesystem import _rename_noreplace

from . import safe_trash
from .tools import Result

CAPABILITIES = frozenset({
    'file.chmod', 'file.compress', 'file.copy', 'file.cut', 'file.extract', 'file.move',
    'file.restore', 'file.snapshot', 'file.trash', 'file.trash_empty', 'file.undo',
    'folder.create', 'folder.rename', 'folder.search',
})
READ_ONLY = frozenset({'folder.search'})
_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')
_HASH = re.compile(r'^[a-f0-9]{64}$')
_MAX_ARCHIVE_FILES = 1000
_MAX_ARCHIVE_BYTES = 100 * 1024 * 1024


def _root() -> Path:
    raw = os.environ.get('JARVIS_WORKSPACE')
    if not raw:
        base = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
        raw = str(base / 'jarvis' / 'workspace')
    root = Path(raw).expanduser()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('workspace must be a private directory owned by the current user')
    return root.resolve()


def _path(root: Path, name: str, *, exists: bool = True) -> Path:
    if not isinstance(name, str) or not _NAME.fullmatch(name) or name in ('.', '..'):
        raise ValueError('target must be one workspace filename')
    path = root / name
    if os.path.lexists(path):
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
            raise ValueError('Refusing a shared file inode')
        if stat.S_ISLNK(info.st_mode):
            raise ValueError('workspace symlinks are not allowed')
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise ValueError('unsupported workspace object')
        if not path.resolve().is_relative_to(root):
            raise ValueError('workspace path escapes its root')
    elif exists:
        raise ValueError('workspace target does not exist')
    return path


def _digest(path: Path) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('operation requires a regular file')
    digest = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        for block in iter(lambda: stream.read(65536), b''):
            digest.update(block)
    return digest.hexdigest()


def _walk_safe(path: Path):
    if path.is_file():
        yield path
        return
    for current, dirs, files in os.walk(path, followlinks=False):
        current_path = Path(current)
        for name in dirs + files:
            child = current_path / name
            info = child.lstat()
            if stat.S_ISLNK(info.st_mode) or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                raise ValueError('workspace tree contains an unsupported or symlink entry')
        yield current_path
        yield from (current_path / name for name in files)


def _tree_size(path: Path) -> int:
    total = 0
    for count, item in enumerate(_walk_safe(path), 1):
        if count > _MAX_ARCHIVE_FILES:
            raise ValueError('archive member limit exceeded')
        if item.is_file():
            total += item.stat().st_size
            if total > _MAX_ARCHIVE_BYTES:
                raise ValueError('archive size limit exceeded')
    return total


def _stage_path(root: Path, prefix: str) -> Path:
    fd, name = tempfile.mkstemp(prefix=prefix, dir=root)
    os.close(fd)
    os.unlink(name)
    return Path(name)


def _result(data) -> Result:
    return Result(True, json.dumps(data, sort_keys=True))


def _cut_file() -> Path:
    state = Path(os.environ.get('XDG_STATE_HOME') or (Path.home() / '.local/state')) / 'jarvis'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(state, 0o700)
    return state / 'workspace-cut.json'


def _workspace_trash_empty(root: Path) -> dict:
    trash = safe_trash.trash_root()
    items = trash / 'items'
    meta = trash / 'meta'
    removed = 0
    for entry in safe_trash.trash_list(limit=2000):
        try:
            original = Path(entry['original_path'])
            if original.parent != root or original.name != entry['name']:
                continue
            if not re.fullmatch(r'[0-9]+-[0-9a-f]{12}', entry['id']) or not _NAME.fullmatch(entry['name']):
                raise ValueError('Invalid trash metadata')
            payload = items / f"{entry['id']}__{entry['name']}"
            metadata = meta / f"{entry['id']}.json"
            if payload.is_dir() and not payload.is_symlink():
                shutil.rmtree(payload)
            else:
                payload.unlink(missing_ok=True)
            metadata.unlink(missing_ok=True)
            removed += 1
        except (KeyError, OSError, ValueError) as error:
            raise ValueError(f'Could not completely empty workspace trash; removed {removed} entries') from error
    return {'ok': True, 'removed': removed}


def execute(executor, capability: str, target: str, params: dict) -> Result:
    try:
        if capability not in CAPABILITIES or not isinstance(params, dict):
            raise ValueError('unsupported capability or invalid parameters')
        root = _root()
        if capability == 'file.trash_empty':
            if target != 'local':
                raise ValueError('target must be local')
            return _result(_workspace_trash_empty(root))
        if capability == 'file.restore':
            src = _path(root, target, exists=False)
            entries = [entry for entry in safe_trash.trash_list() if entry.get('name') == target and entry.get('original_path') == str(src.resolve()) and entry.get('sha256')]
            if len(entries) != 1:
                raise ValueError('no unique matching workspace trash entry')
            entry = entries[0]
            if not re.fullmatch(r'[0-9]+-[0-9a-f]{12}', entry['id']):
                raise ValueError('Invalid trash metadata')
            trash_root = safe_trash.trash_root()
            payload = trash_root / 'items' / f"{entry['id']}__{entry['name']}"
            metadata = trash_root / 'meta' / f"{entry['id']}.json"
            if _digest(payload) != entry['sha256']:
                raise ValueError('trashed payload SHA-256 mismatch')
            _rename_noreplace(payload, src)
            if _digest(src) != entry['sha256']:
                raise ValueError('restore verification failed')
            metadata.unlink(missing_ok=True)
            return _result({'status': 'restored', 'path': target, 'sha256': entry['sha256'], 'verified': True})
        if capability == 'folder.search':
            if target != 'local':
                raise ValueError('target must be local')
            query = params.get('query', '')
            if not isinstance(query, str) or len(query) > 128 or not re.fullmatch(r'[\w.-]*', query):
                raise ValueError('invalid search query')
            matches: list[str] = []
            for current, dirs, _files in os.walk(root, followlinks=False):
                current_path = Path(current)
                dirs[:] = sorted(name for name in dirs if not (current_path / name).is_symlink())
                matches.extend(str((current_path / name).relative_to(root)) for name in dirs if query.casefold() in name.casefold())
            return _result({'matches': sorted(matches)})
        if capability == 'folder.create':
            dest = _path(root, target, exists=False)
            stage = _stage_path(root, '.folder-')
            try:
                stage.mkdir(mode=0o700)
                _rename_noreplace(stage, dest)
            finally:
                if stage.exists(): stage.rmdir()
            return _result({'path': target, 'created': dest.is_dir()})
        src = _path(root, target)
        if capability == 'file.snapshot':
            result = safe_trash.create_file_snapshot(src)
            if _digest(src) != result['sha256']:
                raise ValueError('snapshot source changed during capture')
            return _result(result)
        if capability == 'file.trash':
            digest = params.get('sha256')
            if not isinstance(digest, str) or not _HASH.fullmatch(digest) or digest != _digest(src):
                raise ValueError('stale_revision: SHA-256 mismatch')
            return _result(safe_trash.safe_trash(src, expected_sha256=digest))
        if capability == 'file.undo':
            current_hash, previous_hash = params.get('sha256'), params.get('previous')
            if not isinstance(current_hash, str) or not _HASH.fullmatch(current_hash) or not isinstance(previous_hash, str) or not _HASH.fullmatch(previous_hash):
                raise ValueError('current and previous SHA-256 values are required')
            result = safe_trash.undo_file_snapshot(src, expected_current_sha256=current_hash,
                                                   expected_previous_sha256=previous_hash)
            if result.get('sha256') != previous_hash or _digest(src) != previous_hash:
                raise ValueError('previous snapshot SHA-256 mismatch')
            return _result(result)
        if capability == 'file.chmod':
            mode = params.get('mode')
            if mode not in ('600', '644', '700', '755') or not src.is_file():
                raise ValueError('mode must be 600, 644, 700, or 755 on a file')
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb'):
                os.fchmod(fd, int(mode, 8))
            if stat.S_IMODE(src.lstat().st_mode) != int(mode, 8):
                raise ValueError('mode readback mismatch')
            return _result({'path': target, 'mode': mode, 'verified': True})
        if capability == 'folder.rename':
            if not src.is_dir():
                raise ValueError('target is not a folder')
            dest_name = params.get('to')
            if not isinstance(dest_name, str):
                raise ValueError('destination is required')
            dest = _path(root, dest_name, exists=False)
            _rename_noreplace(src, dest)
            return _result({'path': dest.name, 'verified': dest.is_dir() and not src.exists()})
        if capability == 'file.cut':
            if not src.is_file():
                raise ValueError('cut staging supports regular files only')
            digest = _digest(src)
            state = _cut_file()
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=state.parent, prefix='.cut-', delete=False) as stream:
                stage = Path(stream.name)
                json.dump({'path': str(src), 'sha256': digest}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(stage, state)
            return _result({'source': target, 'sha256': digest, 'staged': True})
        if capability in ('file.copy', 'file.move', 'file.compress', 'file.extract'):
            dest_name = params.get('to')
            if not isinstance(dest_name, str):
                raise ValueError('destination is required')
            dest = _path(root, dest_name, exists=False)
            if capability == 'file.move':
                cut = _cut_file()
                staged: dict[str, Any] = {}
                if cut.exists():
                    staged = json.loads(cut.read_text(encoding='utf-8'))
                    if staged.get('path') == str(src) and src.is_file() and _digest(src) != staged.get('sha256'):
                        raise ValueError('stale_revision: cut source changed')
                before = _digest(src) if src.is_file() else None
                _rename_noreplace(src, dest)
                if before and _digest(dest) != before:
                    raise ValueError('move verification failed')
                if cut.exists() and staged.get('path') == str(src):
                    cut.unlink()
                return _result({'source': target, 'destination': dest_name, 'verified': True})
            stage = _stage_path(root, '.file-')
            try:
                if capability == 'file.copy':
                    if src.is_dir():
                        for _entry in _walk_safe(src):
                            pass
                        shutil.copytree(src, stage, symlinks=True)
                        for _entry in _walk_safe(stage):
                            pass
                    else:
                        shutil.copyfile(src, stage, follow_symlinks=False)
                    if src.is_file() and _digest(src) != _digest(stage):
                        raise ValueError('copy verification failed')
                elif capability == 'file.compress':
                    if _tree_size(src) > _MAX_ARCHIVE_BYTES:
                        raise ValueError('archive size limit exceeded')
                    with tarfile.open(stage, 'w:gz') as archive:
                        archive.add(src, arcname=src.name, recursive=True, filter=lambda info: _tar_info(info))
                else:
                    if not src.is_file():
                        raise ValueError('source must be a tar archive')
                    with tarfile.open(src, 'r:*') as archive:
                        members: list[tarfile.TarInfo] = []
                        total = 0
                        seen: set[str] = set()
                        for member in archive:
                            if len(members) >= _MAX_ARCHIVE_FILES:
                                raise ValueError('archive member limit exceeded')
                            members.append(member)
                            name = PurePosixPath(member.name)
                            if name.is_absolute() or not name.parts or any(part in ('', '.', '..') for part in name.parts) or member.issym() or member.islnk() or not (member.isfile() or member.isdir()) or member.name in seen:
                                raise ValueError('archive contains an unsafe member')
                            seen.add(member.name)
                            total += member.size
                            if member.size < 0 or total > _MAX_ARCHIVE_BYTES:
                                raise ValueError('archive size limit exceeded')
                        stage.mkdir(mode=0o700)
                        archive.extractall(stage, members=members, filter='data')
                _rename_noreplace(stage, dest)
            finally:
                if stage.is_dir():
                    shutil.rmtree(stage)
                else:
                    stage.unlink(missing_ok=True)
            if capability == 'file.copy' and src.is_file() and _digest(src) != _digest(dest):
                raise ValueError('copy readback verification failed')
            if capability == 'file.compress':
                with tarfile.open(dest, 'r:gz') as archive:
                    if not archive.getmembers():
                        raise ValueError('compression readback failed')
            return _result({'source': target, 'destination': dest_name, 'verified': True})
        raise ValueError(f'unsupported capability: {capability}')
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, safe_trash.SafeTrashError) as exc:
        return Result(False, str(exc))


def _tar_info(info):
    if info.issym() or info.islnk() or not (info.isfile() or info.isdir()):
        raise ValueError('workspace tree contains an unsafe archive entry')
    return info
