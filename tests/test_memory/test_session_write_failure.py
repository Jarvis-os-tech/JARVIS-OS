import pytest

from memory.session import SessionStore


def test_failed_write_does_not_acknowledge_or_consume_stable_id(tmp_path):
    import sqlite3
    store = SessionStore(tmp_path / 'sessions.db', consolidation_threshold=0)
    session = store.get_or_create('test-user')
    with pytest.raises(sqlite3.IntegrityError):
        store.save_message(session.session_id, None, 'not saved', external_id='retry-same-id')
    assert store.save_message(session.session_id, 'user', 'saved after retry', external_id='retry-same-id')
    assert store.count_messages() == 1


def test_upgrade_preserves_consumed_ids_and_retries_both_roles_atomically(tmp_path):
    import sqlite3
    path = tmp_path / 'sessions.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE companion_message_ids (external_id TEXT PRIMARY KEY)')
        db.execute("INSERT INTO companion_message_ids VALUES ('old')")
    db.close()
    store = SessionStore(path)
    session = store.get_or_create('owner')
    pair = [('user', 'question'), ('assistant', 'answer')]
    assert not store.save_messages(session.session_id, pair, external_id='old')
    with pytest.raises(sqlite3.IntegrityError):
        store.save_messages(session.session_id, [pair[0], (None, 'bad')], external_id='new')
    assert store.count_messages() == 0
    assert store.save_messages(session.session_id, pair, external_id='new') == ['user', 'assistant']
    assert store.count_messages() == 2
    store.close()
