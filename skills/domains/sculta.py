"""Bounded Sculta model generation for explicit 3D requests."""
from __future__ import annotations

import asyncio
import os
import shutil
import stat
import struct
import uuid
from pathlib import Path

from kernel.secret_env import sanitized_subprocess_env
from skills.errors import SkillError
from widgets import store

MAX_SOURCE_BYTES = 16_000
MAX_MODEL_BYTES = 32 * 1024 * 1024
MAX_PREVIEW_BYTES = 16 * 1024 * 1024
MAX_ASSET_BYTES = 256 * 1024 * 1024
MAX_ASSETS = 32
TIMEOUT_SECONDS = 30

ADAPTERS = {'sculta.create_preview': '_adapter_sculta_create_preview'}
ADAPTER_COMMANDS = {'sculta.create_preview': ('sculta',)}


def _asset_root() -> Path:
    return store._safe_dir(store.session_dir() / 'sculta')


def _asset_usage(root: Path) -> tuple[int, int]:
    total = count = 0
    for directory in root.iterdir():
        if directory.is_symlink():
            raise ValueError('Sculta asset directory contains a symlink')
        if not directory.is_dir():
            continue
        count += 1
        for path in directory.iterdir():
            if path.is_symlink():
                raise ValueError('Sculta asset directory contains a symlink')
            if path.is_file():
                total += path.stat().st_size
    return count, total


def _checked_file(path: Path, limit: int) -> tuple[int, bytes]:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or not 0 < info.st_size <= limit):
        raise ValueError('Sculta output is missing, unsafe, or too large')
    with path.open('rb') as handle:
        return info.st_size, handle.read(24)


class ScultaDomain:
    async def _adapter_sculta_create_preview(self, source, title='3D model'):
        if not isinstance(source, str) or not source.strip():
            raise SkillError('Sculta source must be non-empty text under 16,000 bytes')
        try:
            source_bytes = source.encode('utf-8')
        except UnicodeEncodeError as error:
            raise SkillError('Sculta source must be valid UTF-8') from error
        if len(source_bytes) > MAX_SOURCE_BYTES:
            raise SkillError('Sculta source must be non-empty text under 16,000 bytes')
        if not isinstance(title, str) or not title.strip() or len(title) > 160:
            raise SkillError('Sculta title must be 1–160 characters')

        root = _asset_root()
        try:
            count, total = _asset_usage(root)
        except (OSError, ValueError) as error:
            raise SkillError(str(error)) from error
        if count >= MAX_ASSETS or total >= MAX_ASSET_BYTES:
            raise SkillError('Sculta asset storage is full; remove an old model before creating another')

        job = store._safe_dir(root / uuid.uuid4().hex)
        model, preview = job / 'model.glb', job / 'preview.png'
        env = sanitized_subprocess_env(HOME=str(job), TMPDIR=str(job))
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                'sculta', 'eval', '--strict', '--no-fs', '--out', model.name,
                '--render', preview.name,
                cwd=job, env=env, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(process.communicate(source_bytes), TIMEOUT_SECONDS)
            if process.returncode != 0:
                raise ValueError('Sculta could not build the model')
            model_size, glb = _checked_file(model, MAX_MODEL_BYTES)
            preview_size, png = _checked_file(preview, MAX_PREVIEW_BYTES)
            if (model_size < 20 or glb[:4] != b'glTF'
                    or struct.unpack_from('<I', glb, 4)[0] != 2
                    or struct.unpack_from('<I', glb, 8)[0] != model_size):
                raise ValueError('Sculta returned an invalid GLB model')
            if (preview_size < 24 or not png.startswith(b'\x89PNG\r\n\x1a\n')
                    or not 1 <= struct.unpack_from('>I', png, 16)[0] <= 4096
                    or not 1 <= struct.unpack_from('>I', png, 20)[0] <= 4096):
                raise ValueError('Sculta returned an invalid PNG preview')
            _, total = _asset_usage(root)
            if total > MAX_ASSET_BYTES:
                raise ValueError('Sculta asset storage limit exceeded')
            return {
                'status': 'completed', 'title': title,
                'model_path': str(model), 'preview_path': str(preview),
                'model_bytes': model_size, 'preview_bytes': preview_size,
                'preview_width': struct.unpack_from('>I', png, 16)[0],
                'preview_height': struct.unpack_from('>I', png, 20)[0],
            }
        except asyncio.TimeoutError as error:
            if process and process.returncode is None:
                process.kill()
                await process.wait()
            shutil.rmtree(job, ignore_errors=True)
            raise SkillError('Sculta timed out after 30 seconds') from error
        except asyncio.CancelledError:
            if process and process.returncode is None:
                process.kill()
                await process.wait()
            shutil.rmtree(job, ignore_errors=True)
            raise
        except FileNotFoundError:
            shutil.rmtree(job, ignore_errors=True)
            return {
                'ok': False, 'status': 'setup_required',
                'error': 'Sculta CLI is not installed or is not on the JARVIS voice service PATH.',
            }
        except (OSError, ValueError, struct.error) as error:
            shutil.rmtree(job, ignore_errors=True)
            raise SkillError(str(error)) from error
