import subprocess
import os
import sys
from pathlib import Path


def test_jarvis_cli_help_includes_release_commands():
    bin_jarvis = Path(__file__).resolve().parents[1] / "bin" / "jarvis"
    res = subprocess.run([str(bin_jarvis), "--help"], capture_output=True, text=True, check=True)
    assert "update" in res.stdout
    assert "rollback" in res.stdout
    assert "releases" in res.stdout

def test_jarvis_release_script_help():
    script = Path(__file__).resolve().parents[1] / "scripts" / "jarvis_release.py"
    res = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, check=True)
    assert "check" in res.stdout
    assert "update" in res.stdout
    assert "rollback" in res.stdout
    assert "list" in res.stdout


def test_update_does_not_report_offline_as_current(monkeypatch, capsys):
    from scripts import release

    monkeypatch.setattr(sys, 'argv', ['release', 'update'])
    monkeypatch.setattr(release.ReleaseManager, 'check_remote_update',
                        lambda self: {'has_update': False, 'error': 'offline'})
    assert release.main() == 1
    captured = capsys.readouterr()
    assert 'offline' in captured.err and 'up to date' not in captured.out


def test_checkout_launchers_follow_managed_release(tmp_path):
    root = Path(__file__).resolve().parents[1]
    home = tmp_path / 'home'
    runtime = home / '.local/share/jarvis-runtime'
    release = runtime / 'releases/deployed'
    (release / 'bin').mkdir(parents=True)
    (release / '.venv/bin').mkdir(parents=True)
    (release / 'foundation').mkdir()
    (release / 'foundation/setup.py').touch()
    python = runtime / 'venv/bin/python'
    python.parent.mkdir(parents=True)
    python.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@"\n')
    python.chmod(0o755)
    (release / '.venv/bin/python').symlink_to(python)
    for name in ('jarvis', 'jarvis-control'):
        launcher = release / 'bin' / name
        launcher.write_text('#!/bin/sh\nexit 0\n')
        launcher.chmod(0o755)
        (home / '.local/bin').mkdir(parents=True, exist_ok=True)
        (home / '.local/bin' / name).symlink_to(root / 'bin' / ('cli' if name == 'jarvis' else 'control'))
    (runtime / 'current').symlink_to(release)
    env = dict(os.environ, HOME=str(home), JARVIS_INSTALL_HOME=str(home),
               XDG_CONFIG_HOME=str(home / '.config'))

    setup = subprocess.run([str(home / '.local/bin/jarvis'), 'setup'], env=env,
                           capture_output=True, text=True, check=True)
    control = subprocess.run([str(home / '.local/bin/jarvis-control'), '--help'], env=env,
                             capture_output=True, text=True, check=True)
    assert str(release / 'foundation/setup.py') in setup.stdout
    assert '-m\ncontrol' in control.stdout
