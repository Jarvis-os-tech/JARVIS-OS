"""Isolated regression cases from the live memory audit; no user data writes."""
import asyncio
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from memory.bridge import MemoryBridge, MemoryError
from memory.config import Config, MemoryConfig
from memory.knowledge import KnowledgeStore
from memory.skills import MemorySkills


@pytest.fixture
def memory(tmp_path):
    bridge = MemoryBridge(MemoryConfig(path=str(tmp_path / 'memory'), obsidian_auto_sync=False))
    bridge.start()
    yield bridge
    bridge.close()


def test_failed_fact_read_cannot_replace_existing_file(memory):
    memory.store.add('Keep this fact')
    original = memory.store.path.read_bytes()
    with patch.object(Path, 'read_text', side_effect=PermissionError('unreadable facts')):
        with pytest.raises(PermissionError):
            memory.store.add('Must not replace the unreadable file')
    assert memory.store.path.read_bytes() == original


def test_forget_removes_legacy_device_families_after_correction(memory):
    memory.record_exchange('I prefer English.', '')
    original = memory.knowledge.list()[0]
    corrected = memory.correct(original['id'], 'I prefer French.')['memory']
    ledgers = [KnowledgeStore(memory.root / device / 'knowledge.db') for device in ('pc', 'mobile')]
    for ledger in ledgers:
        assert not ledger.path.exists()
        first = ledger.upsert('I prefer Hindi', key=original['key'])
        ledger.correct(first['id'], original['text'])
        ledger.upsert(original['text'], key=original['key'], scope='project:other')
    memory.forget(corrected['text'])
    assert memory.knowledge.stats()['revisions'] == 0
    for ledger in ledgers:
        assert [entry['scope'] for entry in ledger.list(False)] == ['project:other']
        assert ledger.stats()['revisions'] == 1
    assert memory.recall_history()[0]['content'] == 'I prefer English.'


def test_forget_device_only_and_clear_remaining_revisions(memory):
    ledger = KnowledgeStore(memory.root / 'mobile/knowledge.db')
    ledger.upsert('Only in the old mirror')
    first = ledger.upsert('Earlier fact')
    ledger.correct(first['id'], 'Later fact')
    memory.forget('Only in the old mirror')
    assert [entry['text'] for entry in ledger.list()] == ['Later fact']
    memory.clear()
    assert ledger.stats()['total'] == ledger.stats()['revisions'] == 0
    assert not (memory.root / 'pc/knowledge.db').exists()


def test_missing_query_does_not_manufacture_recent_matches(memory):
    memory.record_exchange('We discussed gardening.', 'Water plants tomorrow.')
    assert memory.recall_history('xylophonium-nonexistent-unique') == []
    assert memory.recall('xylophonium-nonexistent-unique')['conversation'] == []
    assert len(memory.recall_history('recent')) == 2


def test_conversation_query_respects_user_boundary(memory):
    memory.record_exchange('Our local notebook.', 'Saved our notes.')
    other = memory.sessions.get_or_create('another-user')
    memory.sessions.save_message(other.session_id, 'user', 'Private nebula project', channel='pc')
    assert memory.recall_history('nebula') == []
    assert all('nebula' not in row['content'] for row in memory.recall_history())
    assert all('nebula' not in row['text'] for row in memory._semantic_conversation_records())


@pytest.mark.asyncio
async def test_declared_device_filter_works_through_public_tools(tmp_path):
    config = Config(memory=MemoryConfig(path=str(tmp_path), obsidian_auto_sync=False))
    skills = MemorySkills(config)
    try:
        await skills.start()
        await skills._memory_operation('record_exchange', user_text='PC notebook', assistant_text='PC answer', device='pc')
        await skills._memory_operation('record_exchange', user_text='Mobile notebook', assistant_text='Mobile answer', device='mobile')
        for tool in ('recall_memory', 'recall_conversation'):
            result = await skills.execute(tool, {'query': 'notebook', 'device': 'mobile'})
            rows = result.get('conversation', result.get('messages'))
            assert rows and all(row['device'] == 'mobile' for row in rows)
    finally:
        await skills.close_agent_jobs()


def test_transcript_opt_out_prevents_all_raw_transcript_writes(tmp_path):
    root = tmp_path / 'opt-out'
    bridge = MemoryBridge(MemoryConfig(path=str(root), record_sessions=False, obsidian_auto_sync=False))
    try:
        bridge.start()
        bridge.record_exchange('I prefer English.', 'Synthetic assistant reply.')
        assert bridge.recall()['memories']
        assert not list(root.rglob('sessions.db'))
        assert not list(root.rglob('history.md'))
        assert not list(root.rglob('transcripts'))
        assert not bridge.status()['continuous_memory']

    finally:
        bridge.close()


def test_private_current_session_blocks_exchange_and_worker_capture(tmp_path):
    bridge = MemoryBridge(MemoryConfig(path=str(tmp_path / 'private'), obsidian_auto_sync=False))
    try:
        bridge.start()
        bridge.mark_private_session(bridge.session.session_id)
        bridge.record_exchange('Private current turn', 'Private response')
        bridge.record_exchange('Private current turn', 'Private response', session_id='unrelated')
        assert bridge.recall_history() == []
        assert bridge.knowledge.list() == []
        assert not (bridge.root / 'pc' / 'history.md').exists()
    finally:
        bridge.close()


def test_external_id_exchange_is_atomic_idempotent_and_role_complete(memory):
    first = memory.record_exchange('External user turn', 'External assistant turn', external_id='both-roles')
    count = memory.sessions.count_messages()
    second = memory.record_exchange('External user turn', 'External assistant turn', external_id='both-roles')
    assert first is None and second is None
    assert memory.sessions.count_messages() == count == 2
    assert [row['role'] for row in memory.recall_history('External')] == ['user', 'assistant']


def test_context_package_excludes_other_scopes_and_sensitive_sections(memory):
    memory.knowledge.upsert('Other project task', kind='task', scope='project:other')
    memory.knowledge.upsert('Other project entity', kind='entity', scope='project:other')
    memory.knowledge.upsert('Sensitive project task', kind='task', scope='project:home')
    memory.knowledge.upsert('Blocked task', kind='task', scope='project:home', sensitivity='secret-forbidden')
    memory.knowledge.upsert('Allowed project task', kind='task', scope='project:home')
    memory.knowledge.upsert('User task', kind='task')
    memory.manager.set_working('conversation', 'Current conversation')
    memory.manager.set_working('task:other', 'Project task content')
    user_context = memory.manager.build_context_package()
    project_context = memory.manager.build_context_package(scope='project:home')
    assert 'Other project' not in str(user_context)
    assert 'Project task content' not in str(project_context)
    assert 'Sensitive project task' not in str(project_context)
    assert 'Blocked task' not in str(project_context)
    assert 'User task' not in str(project_context)
    assert [item['text'] for item in project_context['task_state']] == ['Allowed project task']
    assert [item['text'] for item in user_context['working_memory']] == ['Current conversation']


def test_sensitive_extracted_candidates_are_not_promoted(memory):
    from unittest.mock import patch

    candidate = {'text': 'I have diabetes', 'kind': 'fact', 'key': 'health', 'confidence': 1.0,
                 'evidence': 'I have diabetes'}
    with patch('memory.bridge.extract_memories', return_value=[candidate]):
        memory.record_exchange('I have diabetes.', '')
    assert not any(row['text'] == candidate['text'] for row in memory.knowledge.list())


def test_sensitive_profiles_are_not_in_context(memory):
    (memory.root / 'USER.md').write_text('My medical diagnosis is diabetes.', encoding='utf-8')
    assert 'diabetes' not in memory.context()


def test_temporary_stores_cannot_retarget_workspace_links(memory):
    with patch.object(Path, 'symlink_to', side_effect=AssertionError('Implicit workspace relink')):
        memory.get_device_dir('pc')
        memory.record_exchange('A synthetic test turn.', 'Test response.')


def test_expired_memory_is_not_recalled_or_reintroduced_as_legacy_fact(memory):
    memory.knowledge.upsert('The test coupon expires today', key='coupon', expires_at=time.time() - 1)
    memory.store.add_with_trust('The test coupon expires today', trust='trusted')
    result = memory.recall('coupon')
    assert result['memories'] == [] and result['facts'] == []
    assert 'coupon' not in memory.context()


@pytest.mark.parametrize('kwargs', [{'limit': -1}, {'limit': True}, {'query': None},
                                  {'device': 'unknown-device'}, {'device': 17}])
def test_invalid_recall_arguments_fail_explicitly(memory, kwargs):
    with pytest.raises(MemoryError):
        memory.recall_history(**kwargs)


def test_disabled_status_is_truthful_and_does_not_create_state(tmp_path):
    root = tmp_path / 'disabled'
    bridge = MemoryBridge(MemoryConfig(path=str(root), enabled=False))
    try:
        status = bridge.status()
        assert not status['continuous_memory']
        assert not status['continuous_history']
        assert not root.exists()
    finally:
        bridge.close()


def test_corrupt_conversation_store_is_not_reported_as_empty_healthy_memory(tmp_path):
    (tmp_path / 'sessions.db').write_bytes(b'not a sqlite database')
    bridge = MemoryBridge(MemoryConfig(path=str(tmp_path)))
    try:
        with pytest.raises(MemoryError, match='counts are unavailable'):
            bridge.status()
    finally:
        bridge.close()


def test_device_mirror_preserves_original_event_time(memory):
    import sqlite3
    from datetime import datetime
    timestamp = time.time() - 3 * 86400
    memory.record_exchange('Synthetic offline phone note', '', device='mobile', timestamp=timestamp)
    with sqlite3.connect(memory.root / 'mobile/sessions.db') as connection:
        stored = connection.execute('SELECT timestamp FROM session_messages').fetchone()[0]
    assert stored == pytest.approx(timestamp)
    transcript = memory.root / 'mobile/transcripts' / (datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d') + '.md')
    assert transcript.exists()


@pytest.mark.asyncio
async def test_capture_failures_are_visible_in_status(tmp_path):
    skills = MemorySkills(Config(memory=MemoryConfig(path=str(tmp_path), obsidian_auto_sync=False)))
    try:
        await skills.start()
        with patch.object(skills.memory, 'record_exchange', side_effect=OSError('synthetic disk failure')):
            skills.queue_memory_exchange('Synthetic user text', 'Synthetic reply')
            await asyncio.gather(*tuple(skills._memory_writes), return_exceptions=True)
            await asyncio.sleep(0)
        status = await skills.execute('memory_status')
        assert status['capture_worker']['failed_exchanges'] == 1
        assert status['capture_worker']['pending'] == 0
    finally:
        await skills.close_agent_jobs()


@pytest.mark.asyncio
async def test_correction_reason_survives_public_adapter(tmp_path):
    skills = MemorySkills(Config(memory=MemoryConfig(path=str(tmp_path), obsidian_auto_sync=False)))
    try:
        await skills.start()
        saved = await skills.execute('remember_memory', {'text': 'I prefer English.'})
        await skills.execute('correct_memory', {'memory_id': saved['memory_id'], 'text': 'I prefer French.', 'reason': 'Explicit synthetic correction'})
        history = await skills.execute('memory_history', {'memory_id': saved['memory_id']})
        assert any(row.get('reason') == 'Explicit synthetic correction' for row in history['revisions'])
    finally:
        await skills.close_agent_jobs()
