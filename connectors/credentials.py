"""Private connector credentials; no shell evaluation or secret logging."""
from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import shlex
import stat
import tempfile
from pathlib import Path

from kernel.env import is_placeholder

PROJECT_ROOT = Path(__file__).resolve().parents[1]
XDG_DATA_HOME = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
SECRET_DIR = Path(os.environ.get('JARVIS_CONNECTOR_SECRET_DIR') or XDG_DATA_HOME / 'jarvis/connectors').expanduser()


def read_env(path):
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except FileNotFoundError:
        return {}
    except OSError as error:
        if error.errno == errno.ELOOP:
            return {}
        raise
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise PermissionError('credential file must be a private owner-only regular file')
        if info.st_size > 1024 * 1024:
            raise ValueError('credential file is too large')
        with os.fdopen(fd, 'rb') as stream:
            fd = -1
            content = stream.read(1024 * 1024 + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(content) > 1024 * 1024:
        raise ValueError('credential file is too large')
    try:
        lines = content.decode('utf-8').splitlines()
    except UnicodeDecodeError:
        raise ValueError('credential file must be UTF-8') from None
    values = {}
    for line in lines:
        line = line.strip()
        if line.startswith('export '):
            line = line[7:].strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, raw = line.split('=', 1)
        key = key.strip()
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
            continue
        raw = raw.strip()
        if raw.startswith(("'", '"')):
            try:
                words = shlex.split(raw, comments=True)
            except ValueError:
                continue
            if len(words) != 1:
                continue
            raw = words[0]
        values[key] = raw
    return values


def project_env_path():
    return None if os.environ.get('JARVIS_TESTING') == '1' else PROJECT_ROOT / '.env'


def get(name, default=''):
    """Prefer configured process credentials, then project .env, then connector store."""
    val = os.environ.get(name)
    if not is_placeholder(val):
        return val
    paths = [SECRET_DIR / 'credentials.env']
    if (project_env := project_env_path()) is not None:
        paths.insert(0, project_env)
    for path in paths:
        try:
            values = read_env(path)
        except (OSError, ValueError):
            continue
        val = values.get(name)
        if not is_placeholder(val):
            return val
    return default


def token_path():
    return SECRET_DIR / 'google_tokens.json'

def secure_write(path, content, *, chmod_parent=True):
    """Atomically save owner-only connector state; reject symlink destinations."""
    path = Path(path)
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError('credential destination must not contain symlinks')
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = path.parent.stat(follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise PermissionError('credential directory must be owned by the current user')
    if chmod_parent:
        path.parent.chmod(0o700)
    descriptor, temporary = tempfile.mkstemp(prefix='.private-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)

def _save_to_env_file(path, values, *, chmod_parent=True):
    """Merge single-line key/value pairs into an owner-only env file under a directory lock."""
    path = Path(path)
    for component in (path, *path.parents):
        if component.is_symlink():
            raise ValueError('credential destination must not contain symlinks')
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = path.parent.stat(follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise PermissionError('credential directory must be owned by the current user')
    directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        existing = read_env(path)
        for key, value in values.items():
            if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key) or not isinstance(value, str):
                raise ValueError('credential keys and values must be strings with valid keys')
            if '\n' in value or '\r' in value:
                raise ValueError('credential values must be single-line strings')
        existing.update({key: value for key, value in values.items() if value})
        content = ''.join(
            key + '=' + shlex.quote(value) + '\n'
            for key, value in sorted(existing.items())
        )
        secure_write(path, content, chmod_parent=chmod_parent)
    finally:
        os.close(directory_fd)


def load_tokens():
    raw = os.environ.get('GOOGLE_TOKENS_JSON')
    project_env = project_env_path()
    if not raw and project_env is not None:
        try:
            raw = read_env(project_env).get('GOOGLE_TOKENS_JSON')
        except (OSError, ValueError):
            raw = None
    if raw:
        tokens = json.loads(raw)
        if not isinstance(tokens, dict):
            raise TypeError('GOOGLE_TOKENS_JSON must decode to an object')
        return tokens
    with open(token_path(), encoding='utf-8') as stream:
        tokens = json.load(stream)
    if not isinstance(tokens, dict):
        raise TypeError('google_tokens.json must decode to an object')
    return tokens


def save_tokens(tokens):
    env_file = project_env_path()
    if env_file is not None and env_file.is_file() and not env_file.is_symlink():
        _save_to_env_file(env_file, {'GOOGLE_TOKENS_JSON': json.dumps(tokens, separators=(',', ':'))}, chmod_parent=False)
        return
    secure_write(token_path(), json.dumps(tokens, indent=2))


def save_env_values(values):
    """Merge connector credentials into owner-only storage under a directory lock."""
    _save_to_env_file(SECRET_DIR / 'credentials.env', values)
