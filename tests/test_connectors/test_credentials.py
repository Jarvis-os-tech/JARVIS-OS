import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from connectors import credentials


def test_secret_store_defaults_to_xdg_and_honors_override(tmp_path):
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path / 'xdg'))
    env.pop('JARVIS_CONNECTOR_SECRET_DIR', None)
    result = subprocess.run(
        [sys.executable, '-I', '-c',
         ('import sys; sys.path.insert(0, sys.argv[1]); '
         'from connectors.credentials import SECRET_DIR; print(SECRET_DIR)'), str(root)],
        env=env, capture_output=True, text=True, check=True,
    )
    assert Path(result.stdout.strip()) == tmp_path / 'xdg/jarvis/connectors'

    env['JARVIS_CONNECTOR_SECRET_DIR'] = str(tmp_path / 'custom')
    result = subprocess.run(
        [sys.executable, '-I', '-c',
         ('import sys; sys.path.insert(0, sys.argv[1]); '
         'from connectors.credentials import SECRET_DIR; print(SECRET_DIR)'), str(root)],
        env=env, capture_output=True, text=True, check=True,
    )
    assert Path(result.stdout.strip()) == tmp_path / 'custom'


def test_saved_credentials_are_owner_only_in_xdg_store(tmp_path, monkeypatch):
    secret_dir = tmp_path / 'xdg/jarvis/connectors'
    monkeypatch.setattr(credentials, 'SECRET_DIR', secret_dir)
    credentials.save_env_values({'SYNTHETIC_TOKEN': 'not-real'})
    assert stat.S_IMODE(secret_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE((secret_dir / 'credentials.env').stat().st_mode) == 0o600

def test_saved_credentials_reject_invalid_keys_and_multiline_values(tmp_path, monkeypatch):
    secret_dir = tmp_path / 'secret'
    monkeypatch.setattr(credentials, 'SECRET_DIR', secret_dir)

    for values in ({'BAD-KEY': 'value'}, {'TOKEN': 1}, {'TOKEN': 'first\nsecond'}):
        try:
            credentials.save_env_values(values)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid credential value was accepted')

    assert not (secret_dir / 'credentials.env').exists()


def test_read_env_rejects_public_and_symlinked_credential_files(tmp_path):
    credential_file = tmp_path / 'credentials.env'
    credential_file.write_text('TOKEN=first # preserve\nQUOTED="two  spaces" # comment\n')
    with pytest.raises(PermissionError):
        credentials.read_env(credential_file)
    credential_file.chmod(0o600)
    assert credentials.read_env(credential_file) == {
        'TOKEN': 'first # preserve', 'QUOTED': 'two  spaces'
    }
    link = tmp_path / 'link.env'
    link.symlink_to(credential_file)
    assert credentials.read_env(link) == {}



def test_project_env_is_ignored_in_test_mode(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    (project / '.env').write_text('SYNTHETIC_TOKEN=project-only\n')
    monkeypatch.setattr(credentials, 'PROJECT_ROOT', project)
    monkeypatch.setattr(credentials, 'SECRET_DIR', tmp_path / 'secrets')
    monkeypatch.setenv('JARVIS_TESTING', '1')
    monkeypatch.delenv('SYNTHETIC_TOKEN', raising=False)

    assert credentials.get('SYNTHETIC_TOKEN', 'unset') == 'unset'

def test_google_tokens_use_private_store_in_test_mode(tmp_path, monkeypatch):
    project = tmp_path / 'project'
    project.mkdir()
    project_env = project / '.env'
    project_env.write_text('GOOGLE_TOKENS_JSON={"project":"synthetic"}\n')
    monkeypatch.setattr(credentials, 'PROJECT_ROOT', project)
    monkeypatch.setattr(credentials, 'SECRET_DIR', tmp_path / 'secrets')
    monkeypatch.setenv('JARVIS_TESTING', '1')
    monkeypatch.delenv('GOOGLE_TOKENS_JSON', raising=False)

    with pytest.raises(FileNotFoundError):
        credentials.load_tokens()
    tokens = {'refresh_token': 'synthetic'}
    credentials.save_tokens(tokens)
    assert project_env.read_text() == 'GOOGLE_TOKENS_JSON={"project":"synthetic"}\n'
    assert credentials.load_tokens() == tokens



def test_placeholder_environment_key_falls_back_to_private_store(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, 'PROJECT_ROOT', tmp_path / 'project')
    monkeypatch.setattr(credentials, 'SECRET_DIR', tmp_path / 'secrets')
    monkeypatch.setenv('SYNTHETIC_TOKEN', 'PASTE_TOKEN')
    credentials.save_env_values({'SYNTHETIC_TOKEN': 'stored-token'})
    assert credentials.get('SYNTHETIC_TOKEN') == 'stored-token'
