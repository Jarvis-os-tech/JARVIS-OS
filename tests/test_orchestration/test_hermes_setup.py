import json
import os

import pytest
import yaml

from harness.hermes_setup import apply, assert_offline, atomic_text, configured


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'config'))
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))


@pytest.mark.parametrize('empty_state', [False, True])
def test_orchestrator_uses_user_state_not_workspace(tmp_path, monkeypatch, empty_state):
    state = tmp_path / 'state'
    if empty_state:
        monkeypatch.setenv('XDG_STATE_HOME', '')
        state = tmp_path / 'home/.local/state'
    repo = tmp_path / 'workspace'
    config, _ = configured({}, repo, tmp_path / 'python')
    args = config['mcp_servers']['jarvis_orchestrator']['args']
    assert args[args.index('--state-dir') + 1] == str(state / 'jarvis/hermes-orchestration')
    assert args[args.index('--workspace-root') + 1] == str(repo)


def test_orchestrator_honors_private_integration_paths(tmp_path):
    integration = tmp_path / 'config/jarvis-voice/hermes-integration.json'
    integration.parent.mkdir(parents=True)
    integration.write_text(json.dumps({key: str(tmp_path / key)
                                       for key in ('project_root', 'goals_root', 'workers_root')}))
    integration.chmod(0o600)
    config, _ = configured({}, tmp_path / 'workspace', tmp_path / 'python')
    args = config['mcp_servers']['jarvis_orchestrator']['args']
    assert args[args.index('--state-dir') + 1] == str(tmp_path / 'workers_root')


def test_fresh_configuration_keeps_credentials_model_and_skills_untouched(tmp_path):
    original = {'model':{'provider':'example','default':'existing-model'},
                'memory':{'provider':'cognee'},
                'mcp_servers':{'cognee':{'url':'http://local'}, 'context7':{'command':'docs'}},
                'approvals':{'mode':'smart'}, 'custom_setting':'keep'}
    updated, disconnected = configured(original, tmp_path, tmp_path / 'python')
    assert updated['memory']['provider'] == 'builtin'
    assert original['memory']['provider'] == 'cognee'
    assert updated['model'] == original['model']
    assert updated['approvals'] == original['approvals']
    assert updated['custom_setting'] == 'keep'
    assert updated['mcp_servers']['cognee']['enabled'] is False
    assert updated['mcp_servers']['context7'] == original['mcp_servers']['context7']
    assert disconnected == ['cognee']
    assert updated['mcp_servers']['jarvis_orchestrator']['args'][0] == '-I'
    assert updated['delegation']['subagent_auto_approve'] is False


def test_apply_uses_home_state_when_xdg_state_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', '')
    repo = tmp_path / 'repo'
    (repo / 'scripts').mkdir(parents=True)
    (repo / 'scripts/hermes-jarvis-mcp.py').touch()
    python = tmp_path / 'python'
    python.touch()
    home = tmp_path / 'hermes'
    home.mkdir()
    (home / 'config.yaml').write_text('mcp_servers: {}\n')

    apply(home, repo, python)
    config = yaml.safe_load((home / 'config.yaml').read_text())
    args = config['mcp_servers']['jarvis_memory']['args']
    assert args[args.index('--database') + 1] == str(
        tmp_path / 'home/.local/state/jarvis/memory/knowledge.db')

def test_reset_refuses_running_gateway_and_atomic_text_is_private(tmp_path):
    (tmp_path / 'gateway.pid').write_text(str(os.getpid()))
    with pytest.raises(ValueError, match='Stop the Hermes gateway'):
        assert_offline(tmp_path)
    atomic_text(tmp_path / 'new-memory', '')
    assert (tmp_path / 'new-memory').stat().st_mode & 0o777 == 0o600


def test_scoped_memory_install_is_reproducible_and_cannot_commit(tmp_path):
    current={'mcp_servers':{'universal':{'enabled':True},'jarvis_memory':{'enabled':True}}}
    updated,disabled=configured(current,tmp_path,tmp_path/'python',tmp_path/'knowledge.db')
    memory=updated['mcp_servers']['jarvis_memory']
    assert memory['enabled'] and 'jarvis_memory' not in disabled
    assert memory['args'][-2:]==['--permission','propose']
    assert 'project:jarvis-os' in memory['args']
    assert 'commit' not in memory['args'] and '*' not in memory['args']
    assert updated['mcp_servers']['jarvis_orchestrator']['env']['JARVIS_BRIDGE_PROTOCOL']=='3'
