"""AT-08: explicit decisions, with real process restarts and isolated local state."""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from memory.bridge import MemoryBridge, MemoryError
from memory.config import MemoryConfig

SCOPE = 'project:cedar'
OTHER = 'project:birch'


@pytest.fixture
def memory(tmp_path):
    bridge = MemoryBridge(MemoryConfig(path=str(tmp_path / 'state'), record_sessions=False))
    yield bridge
    bridge.close()


def test_project_decision_across_cli_restarts(tmp_path):
    config = tmp_path / 'memory.json'
    config.write_text(json.dumps({'memory': {'record_sessions': False, 'semantic_retrieval': False}}))
    env = dict(os.environ, JARVIS_MEMORY_PATH=str(tmp_path / 'state'), JARVIS_MEMORY_ENABLED='true')

    def cli(*args, scope=SCOPE, code=0):
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'memory', '--config', config, '--json', *args, '--scope', scope],
            cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True, text=True, timeout=5, check=False)
        assert result.returncode == code, (result.stdout, result.stderr)
        return json.loads(result.stdout)

    saved = cli('store', '--category', 'decisions', 'We decided to use SQLite.')
    assert saved['confirmed']
    original = saved['memory_id']
    assert cli('search', 'SQLite')['memories'][0]['memory_id'] == original
    assert cli('search', 'SQLite', scope=OTHER)['count'] == 0
    corrected = cli('correct', original, 'We decided to use PostgreSQL.', '--reason', 'SQLite was replaced')
    current = corrected['memory_id']
    assert current != original and corrected['supersedes'] == original
    inspected = cli('inspect', original)
    assert inspected['memory']['status'] == 'superseded'
    assert inspected['memory']['superseded_by'] == current
    assert inspected['historical_data_not_current_facts']
    latest = inspected['revisions'][-1]
    assert latest['id'] == current and latest['action'] == 'corrected'
    assert latest['reason'] == 'SQLite was replaced' and latest['source'] == 'explicit-user-correction'
    assert cli('search', 'SQLite')['count'] == 0
    result = cli('search', 'PostgreSQL')
    assert [item['memory_id'] for item in result['memories']] == [current]
    assert 'SQLite' not in json.dumps(result)
    target = tmp_path / 'decisions.json'
    assert cli('export', target)['count'] == 1
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert 'SQLite' not in target.read_text()
    assert json.loads(target.read_text())['decisions'][0]['id'] == current
    assert cli('erase', current)['operation'] == 'SOFT_DELETE'
    assert cli('search', '*')['count'] == 0
    assert cli('inspect', original, code=1)['status'] == 'ERROR'
    assert cli('trash', 'purge', current)['deleted'] == 1
    assert cli('trash', 'list') == []
    assert cli('export', tmp_path / 'empty.json')['count'] == 0


def test_only_corroborated_current_project_decisions_are_exported(memory, tmp_path):
    def insert(text, **changes):
        attrs = {'scope': SCOPE, 'kind': 'decision', 'source': 'explicit-user-memory', 'authority': 'user',
                     'evidence': {'role': 'user', 'quote': text}}
        return memory.knowledge.upsert(text, **(attrs | changes))

    saved = memory.remember('We chose to ship on Friday.', scope=SCOPE, category='decisions')
    bad = [insert('Wrong scope', scope=OTHER), insert('Not a decision', kind='task'),
           insert('Global', scope='user'), insert('Stale', expires_at=1), insert('Untrusted', agent_id='bot'),
           insert('Third party', source='mobile-conversation'), insert('Unconfirmed', authority='agent'),
           insert('Wrong evidence', evidence={'quote': 'Another statement', 'role': 'user'}),
           insert('Reclassified', sensitivity='secret-forbidden'), insert('Mismatched digest', source_hash='bad')]
    proposed = memory.knowledge.propose('Proposal', scope=SCOPE, kind='decision')
    for entry in bad + [proposed]:
        with pytest.raises(MemoryError):
            memory.inspect(entry['id'], scope=SCOPE)
        with pytest.raises(MemoryError):
            memory.correct(entry['id'], 'Should not promote this', scope=SCOPE)
    result = memory.recall('*', scope=SCOPE, category='decisions')
    assert [row['id'] for row in result['memories']] == [saved['memory_id']]
    target = tmp_path / 'decisions.json'
    memory.export_decisions(target, scope=SCOPE)
    assert [row['id'] for row in json.loads(target.read_text())['decisions']] == [saved['memory_id']]
    with pytest.raises(ValueError):
        memory.export_decisions(tmp_path / 'shared.json', scope='shared:team')


def test_sensitive_correction_is_scoped_one_shot_and_not_export_consent(memory, tmp_path):
    mid = memory.remember('Ordinary decision', category='decisions', scope=SCOPE)['memory_id']
    with pytest.raises(MemoryError):
        memory.correct(mid, 'Replacement', reason='Do not store passwords', scope=SCOPE)
    pending = memory.correct(mid, 'Replacement', reason='Confidential marker', scope=SCOPE)
    assert pending['status'] == 'confirmation_required'
    assert memory.inspect(mid, scope=SCOPE)['memory']['text'] == 'Ordinary decision'
    with pytest.raises(MemoryError):
        memory.approve_consent(pending['event_id'], scope=OTHER)
    approved = memory.approve_consent(pending['event_id'], scope=SCOPE)
    assert approved['supersedes'] == mid
    with pytest.raises(MemoryError):
        memory.approve_consent(pending['event_id'], scope=SCOPE)
    current = approved['memory_id']
    assert memory.knowledge.get(current)['evidence']['consent'] == 'approved'
    inspected = memory.inspect(current, scope=SCOPE)
    assert inspected['memory']['withheld'] and 'Confidential marker' not in json.dumps(inspected)
    assert not memory.recall('*', scope=SCOPE)['memories']
    target = tmp_path / 'private.json'
    assert memory.export_decisions(target, scope=SCOPE)['withheld'] == 1
    assert json.loads(target.read_text())['decisions'] == []
    pending = memory.correct(current, 'Another confidential marker', scope=SCOPE)
    memory.erase(current, scope=SCOPE)
    assert 'Replacement' not in json.dumps(memory.trash(scope=SCOPE))
    assert memory.pending_consent(scope=SCOPE) == []
    with pytest.raises(MemoryError):
        memory.approve_consent(pending['event_id'], scope=SCOPE)


def test_supersession_erasure_restore_and_purge_are_scope_bound(memory):
    original = memory.remember('Pick red', category='decisions', scope=SCOPE)['memory_id']
    other = memory.remember('Pick red', category='decisions', scope=OTHER)['memory_id']
    with pytest.raises(MemoryError):
        memory.correct(original, 'Pick blue', scope=OTHER)
    current = memory.correct(original, 'Pick green', scope=SCOPE)['memory_id']
    with pytest.raises(MemoryError):
        memory.correct(original, 'Pick yellow', scope=SCOPE)
    with pytest.raises(ValueError):
        memory.remember('Pick red', category='decisions', scope=SCOPE)
    assert memory.remember('Pick green', category='decisions', scope=SCOPE)['memory_id'] == current
    with pytest.raises(MemoryError):
        memory.erase(current, scope=OTHER, purge=True)
    assert memory.inspect(current, scope=SCOPE)['memory']['status'] == 'active'
    memory.erase(current, scope=SCOPE)
    assert memory.trash(scope=OTHER) == []
    with pytest.raises(MemoryError):
        memory.purge(current, scope=OTHER)
    assert memory.restore(current, scope=SCOPE)['memory_id'] == current
    assert memory.inspect(original, scope=SCOPE)['memory']['superseded_by'] == current
    memory.erase(current, scope=SCOPE, purge=True)
    assert memory.knowledge.history(original) == [] and memory.knowledge.get(current) is None
    assert memory.lifecycle.is_tombstoned(current)
    assert memory.inspect(other, scope=OTHER)['memory']['text'] == 'Pick red'


def test_atomic_export_does_not_replace_files_or_publish_partial_json(memory, tmp_path, monkeypatch):
    target = tmp_path / 'decisions.json'
    memory.remember('Decision one', category='decisions', scope=SCOPE)
    target.write_text('keep this file')
    with pytest.raises(FileExistsError):
        memory.export_decisions(target, scope=SCOPE)
    assert target.read_text() == 'keep this file'
    link = tmp_path / 'link'
    link.symlink_to(tmp_path / 'missing')
    with pytest.raises(FileExistsError):
        memory.export_decisions(link, scope=SCOPE)
    assert link.is_symlink() and not link.exists()

    def fail(_fd):
        raise OSError('simulated disk failure')

    monkeypatch.setattr(os, 'fsync', fail)
    unpublished = tmp_path / 'unpublished.json'
    with pytest.raises(OSError, match='disk failure'):
        memory.export_decisions(unpublished, scope=SCOPE)
    assert not unpublished.exists() and not list(tmp_path.glob('.decisions-*'))
