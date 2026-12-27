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
