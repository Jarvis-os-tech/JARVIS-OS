import subprocess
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


def test_prepare_widget_release_handles_symlinked_cli_and_current_repo(tmp_path, monkeypatch):
    import shutil

    from scripts import prepare_widget_release

    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "xdg_data" / "jarvis-runtime"
    release = runtime / "releases" / "rel1"
    release.mkdir(parents=True)
    for pkg in ("skills", "skill_manifests", "harness", "widgets", "bin", "control", "kernel", "voice", "memory", "connectors", "department_agents", "filesystem", "learning", "youtube_brain"):
        if (repo / pkg).exists():
            shutil.copytree(repo / pkg, release / pkg, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "tests"))
    (release / "release.json").write_text('{"commit":"test","schema_version":1}\n')
    (runtime / "current").symlink_to(release)
    monkeypatch.delenv("JARVIS_INSTALL_HOME", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg_data"))

    out = tmp_path / "out"
    out.mkdir()
    target, parent = prepare_widget_release.prepare(out)
    assert parent == release.resolve()
    assert (target / "bin" / "jarvis").is_symlink()
    assert (target / "bin" / "cli").is_file()
    assert (target / "widgets" / "backend.py").is_file()
