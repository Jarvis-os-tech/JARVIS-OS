"""Kernel and department config discovery preserve explicit and legacy choices."""
import importlib
import json
import os
from pathlib import Path

import pytest


@pytest.fixture
def readers(tmp_path, monkeypatch):
    department = importlib.import_module('department_agents.memory.config')
    kernel = importlib.import_module('kernel.config')

    for name in tuple(os.environ):
        if name.startswith(('JARVIS_', 'XDG_')):
            monkeypatch.delenv(name)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(department, '_load_env_file', lambda path: {})
    base = tmp_path / 'repo' / 'department_agents' / 'memory'
    base.mkdir(parents=True)

    def read():
        return (kernel.load_config().memory.obsidian_vault,
                str(department.MemoryConfig(base_dir=base).obsidian_vault_path))

    return read


def write_config(path, vault):
    path.parent.mkdir(parents=True, exist_ok=True)
    vault.mkdir(parents=True, exist_ok=True)
    data = {'memory': {'obsidian_vault': str(vault)}}
    if path.suffix == '.json':
        path.write_text(json.dumps(data))
    else:
        path.write_text('[memory]\nobsidian_vault = ' + json.dumps(str(vault)) + '\n')


@pytest.mark.parametrize('xdg', [False, True])
@pytest.mark.parametrize('suffix', ['toml', 'json'])
def test_new_config_wins_then_legacy_falls_back(readers, tmp_path, monkeypatch, xdg, suffix, caplog):
    config_home = tmp_path / 'xdg' if xdg else Path.home() / '.config'
    if xdg:
        monkeypatch.setenv('XDG_CONFIG_HOME', str(config_home))
    # Primary config is now jarvis-voice, legacy is jarvis-oma
    new = config_home / 'jarvis-voice' / ('config.' + suffix)
    old = config_home / 'jarvis-oma' / ('config.json' if suffix == 'toml' else 'config.toml')
    new_vault, old_vault = tmp_path / 'new-vault', tmp_path / 'old-vault'
    write_config(old, old_vault)
    write_config(new, new_vault)
    assert readers() == (str(new_vault), str(new_vault))
    assert 'Using legacy config' not in caplog.text
    previous = old.read_bytes()
    new.unlink()
    assert readers() == (str(old_vault), str(old_vault))
    assert str(config_home / 'jarvis-voice' / old.name) in caplog.text
    assert old.read_bytes() == previous
    assert not (config_home / 'jarvis-voice' / old.name).exists()


@pytest.mark.parametrize('install', [False, True])
def test_kernel_config_override_stays_in_selected_root(readers, tmp_path, monkeypatch, install):
    from kernel.config import load_config

    root = tmp_path / 'xdg'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(root))
    if install:
        monkeypatch.setenv('JARVIS_INSTALL_HOME', str(tmp_path / 'install'))
        write_config(root / 'jarvis/config.toml', tmp_path / 'xdg-vault')
        root = tmp_path / 'install/.config'
    write_config(Path.home() / '.config/jarvis-oma/config.toml', tmp_path / 'home-vault')
    write_config(tmp_path / 'config.json', tmp_path / 'cwd-vault')
    assert load_config().memory.obsidian_vault == ''
    vault = tmp_path / 'selected-vault'
    write_config(root / 'jarvis-voice/config.json', vault)
    assert load_config().memory.obsidian_vault == str(vault)



def test_kernel_config_preserves_voice_and_memory_tuning(tmp_path, monkeypatch, caplog):
    from kernel.config import load_config

    config_home = tmp_path / 'config'
    config = config_home / 'jarvis-voice/config.toml'
    config.parent.mkdir(parents=True)
    config.write_text(
        '[vad]\nvad_silence_duration_ms = 950\n'
        '[standby]\narming_delay = 0.3\n'
        '[memory]\nobsidian_layout = "organized"\n',
        encoding='utf-8',
    )
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config_home))
    monkeypatch.delenv('JARVIS_INSTALL_HOME', raising=False)
    monkeypatch.delenv('JARVIS_CONFIG', raising=False)

    with caplog.at_level('WARNING', logger='kernel.config'):
        loaded = load_config()
    assert loaded.vad.vad_silence_duration_ms == 950
    assert loaded.standby.arming_delay == 0.3
    assert loaded.memory.obsidian_layout == 'organized'
    assert 'Unknown config key ignored' not in caplog.text

def test_kernel_keeps_local_config_when_root_overrides_are_empty(readers, tmp_path, monkeypatch):
    monkeypatch.setenv('JARVIS_INSTALL_HOME', '')
    monkeypatch.setenv('XDG_CONFIG_HOME', '')
    vault = tmp_path / 'cwd-vault'
    write_config(tmp_path / 'config.json', vault)
    assert readers()[0] == str(vault)


def test_explicit_config_and_vault_override_discovery(readers, tmp_path, monkeypatch):
    discovered_vault = tmp_path / 'discovered-vault'
    write_config(Path.home() / ".config/jarvis-voice/config.toml", discovered_vault)
    explicit = Path.home() / 'explicit.json'
    explicit_vault = tmp_path / 'explicit-vault'
    write_config(explicit, explicit_vault)
    monkeypatch.setenv('JARVIS_CONFIG', '~/explicit.json')
    assert readers() == (str(explicit_vault), str(explicit_vault))
    override = tmp_path / 'override-vault'
    override.mkdir()
    monkeypatch.setenv('JARVIS_OBSIDIAN_VAULT', str(override))
    assert readers() == (str(override), str(override))


def test_missing_explicit_config_does_not_use_other_vault(readers, tmp_path, monkeypatch):
    write_config(Path.home() / ".config/jarvis-voice/config.toml", tmp_path / "other-vault")
    monkeypatch.setenv('JARVIS_CONFIG', str(tmp_path / 'missing.toml'))
    kernel_vault, department_vault = readers()
    assert kernel_vault == ''
    assert department_vault == str(tmp_path / 'repo/memory/data/obsidian-vault')


def test_department_keeps_voice_config_fallback(readers, tmp_path):
    vault = tmp_path / 'voice-vault'
    write_config(Path.home() / '.config/jarvis-voice/config.toml', vault)
    assert readers()[1] == str(vault)
