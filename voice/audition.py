"""Render three basic eSpeak NG fallback samples. Never play or select a voice."""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import tempfile
import wave
from pathlib import Path

from control import guardian

from .pronunciation import speech_text

_SAMPLES = (
    ('english', 'en', 'The video is ready. Shall we check the GPU usage before recording?'),
    ('telugu', 'te', 'వీడియో సిద్ధంగా ఉంది. రికార్డింగ్ ముందు గ్రాఫిక్స్ కార్డు వాడకాన్ని చూద్దామా?'),
    ('telglish', 'te', 'వీడియో ready. Recording ముందు GPU usage check cheddam.'),
)


def render_samples(directory: Path) -> None:
    """Write only to a new private directory in this checkout, outside frozen assets."""
    root = Path(__file__).resolve().parents[1]
    directory = directory.resolve()
    if not directory.is_relative_to(root) or directory.is_relative_to(root / 'voice' / 'assets'):
        raise ValueError('Choose a new directory in this checkout, outside voice/assets.')
    engine = shutil.which('espeak-ng')
    if not engine:
        raise FileNotFoundError('eSpeak NG is unavailable. No audio was generated.')
    args = {'directory': str(directory)}
    epoch = guardian.check_action('render_voice_samples', args)
    if directory.exists():
        raise FileExistsError(f'Output directory already exists: {directory}')
    staging = Path(tempfile.mkdtemp(dir=directory.parent, prefix='.audition-'))
    staging.chmod(0o700)
    try:
        for label, language, line in _SAMPLES:
            target = staging / f'{label}.wav'
            guardian.check_action('render_voice_samples', args, epoch=epoch)
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            subprocess.run(
                [engine, '-v', language, '-b', '1', '-w', str(target), '--stdin'],
                input=speech_text(line).encode('utf-8'), check=True, timeout=10,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            with wave.open(str(target), 'rb') as audio:
                frames = audio.getnframes()
                data = audio.readframes(frames)
                if (audio.getnchannels() != 1 or audio.getsampwidth() != 2
                        or len(data) != frames * 2 or not any(data)):
                    raise ValueError(f'Invalid or silent sample: {label}')
        staging.rename(directory)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='New private output directory inside this checkout')
    args = parser.parse_args()
    try:
        render_samples(args.directory)
    except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error, wave.Error, EOFError) as error:
        parser.exit(1, f'Voice audition failed: {error}\n')
    print(f'Basic eSpeak NG fallback, not a permanent voice: {args.directory}')


if __name__ == '__main__':
    main()
