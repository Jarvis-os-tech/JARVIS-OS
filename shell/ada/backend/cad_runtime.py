"""Restricted geometry execution; no API keys, network, or project-store mounts."""
from __future__ import annotations

import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .projects import WorkspaceError


def _cad_runtime_prefix() -> Path | None:
    """Resolve the Python prefix providing build123d (active venv or Ada's sibling venv)."""
    if importlib.util.find_spec('build123d'):
        return Path(sys.prefix)
    candidates = []
    if env_prefix := os.getenv('ADA_CAD_PREFIX'):
        candidates.append(Path(env_prefix))
    candidates.extend([
        Path(__file__).resolve().parents[1] / '.venv',
        Path('/home/gopi/jarvis-reference/Projects/ada-jarvis-public/.venv'),
    ])
    for prefix in candidates:
        python_bin = prefix / 'bin' / 'python'
        if not python_bin.is_file():
            continue
        if any((prefix / 'lib').glob('python*/site-packages/build123d')):
            return prefix
    return None


def availability():
    if _cad_runtime_prefix() is None:
        return 'Install the CAD dependencies with setup.sh, then restart Ada.'
    if not shutil.which('bwrap'):
        return 'Install bubblewrap to enable isolated CAD builds (sudo apt install bubblewrap).'
    return ''


def command(mode, inputs, output):
    runtime_prefix = _cad_runtime_prefix() or Path(sys.prefix)
    cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--new-session', '--cap-drop', 'ALL', '--clearenv']
    for path in ('/usr', '/lib', '/lib64'):
        if Path(path).exists():
            cmd += ['--ro-bind', path, path]
    if Path('/etc/ld.so.cache').exists():
        cmd += ['--ro-bind', '/etc/ld.so.cache', '/etc/ld.so.cache']
    cmd += ['--ro-bind', str(runtime_prefix), '/runtime', '--ro-bind', str(Path(__file__).with_name('cad_worker.py')), '/worker.py',
            '--ro-bind', str(inputs), '/input', '--bind', str(output), '/output',
            '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--chdir', '/output']
    for key, value in {'HOME': '/tmp', 'PATH': '/runtime/bin:/usr/bin', 'OPENBLAS_NUM_THREADS': '1',
                       'OMP_NUM_THREADS': '1', 'PYTHONDONTWRITEBYTECODE': '1'}.items():
        cmd += ['--setenv', key, value]
    return cmd + ['--', '/runtime/bin/python', '-I', '/worker.py', mode]


def run_worker(mode, inputs, output, cancelled=lambda: False):
    output.mkdir(parents=True, exist_ok=True)
    message = availability()
    if message:
        raise WorkspaceError(message)
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command(mode, inputs, output), stdout=log, stderr=log,
                                   env={'PATH': '/usr/bin:/bin'}, start_new_session=True)
        deadline = time.monotonic() + 120
        try:
            while process.poll() is None:
                if cancelled():
                    raise WorkspaceError('CAD generation was cancelled.')
                if time.monotonic() > deadline:
                    raise WorkspaceError('This CAD build exceeded the two-minute geometry limit. Simplify the design and retry.')
                time.sleep(0.15)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        if process.returncode:
            log.seek(0, os.SEEK_END)
            log.seek(max(0, log.tell() - 5000))
            detail = log.read().decode('utf-8', errors='replace')
            raise WorkspaceError(f'CAD {mode} failed: {detail.strip()[:4000]}')
    for file in output.rglob('*'):
        if file.is_symlink() or (file.is_file() and file.stat().st_size > 20 * 1024**2):
            raise WorkspaceError('Generated CAD output exceeds the supported file limits.')
