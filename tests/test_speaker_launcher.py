"""The speaker service works with each supported runtime interpreter layout."""
import configparser
import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize('layout', ['release', 'shared', 'system'])
def test_speaker_service_selects_available_interpreter(tmp_path, layout):
    repo = Path(__file__).resolve().parents[1]
    home = tmp_path / 'home'
    release = home / '.local/share/jarvis-runtime/current'
    (release / 'bin').mkdir(parents=True)
    shutil.copy2(repo / 'bin/os-speaker', release / 'bin/os-speaker')
    system_bin = tmp_path / 'system-bin'
    system_bin.mkdir()
    candidates = {
        'release': release / '.venv/bin/python',
        'shared': home / '.local/share/jarvis-runtime/venv/bin/python',
        'system': system_bin / 'python3',
    }
    for name, interpreter in candidates.items():
        if name == 'release' and layout != 'release':
            continue
        if name == 'shared' and layout == 'system':
            continue
        interpreter.parent.mkdir(parents=True, exist_ok=True)
        interpreter.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@" "$PYTHONPATH"\n')
        interpreter.chmod(0o755)
    unit = configparser.ConfigParser(interpolation=None, strict=False)
    unit.read(repo / 'systemd/os-speaker.service')
    command = unit['Service']['ExecStart'].replace('%h', str(home))
    cwd = unit['Service']['WorkingDirectory'].replace('%h', str(home))
    env = dict(os.environ, HOME=str(home), PYTHONPATH='existing-path',
               PATH=f'{system_bin}:/usr/bin:/bin')
    result = subprocess.run([command, '--probe'], cwd=cwd, env=env,
                            capture_output=True, text=True, timeout=5, check=True)
    assert result.stdout.splitlines() == [
        str(candidates[layout]), '-m', 'voice.os_speaker', '--probe',
        f'{release}:existing-path',
    ]
