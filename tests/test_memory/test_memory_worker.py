import asyncio
import threading
from unittest.mock import patch

import pytest

from memory.config import Config
from memory.skills import MemorySkills


@pytest.mark.asyncio
async def test_memory_writes_leave_audio_loop_free_and_keep_order(tmp_path):
    config = Config()
    config.memory.path = str(tmp_path)
    skills = MemorySkills(config)
    entered, release = threading.Event(), threading.Event()
    writes, threads = [], []
    loop_thread = threading.get_ident()
    def record(user_text, assistant_text, *args, **kwargs):
        threads.append(threading.get_ident())
        entered.set()
        assert release.wait(2)
        writes.append(user_text)
    try:
        with patch.object(skills.memory, 'record_exchange', side_effect=record):
            skills.queue_memory_exchange('first', 'reply')
            async with asyncio.timeout(1):
                while not entered.is_set():
                    await asyncio.sleep(.01)
            # We can run this coroutine while storage is still waiting in its worker.
            assert not release.is_set()
            assert threads[0] != loop_thread
            skills.queue_memory_exchange('second', 'reply')
            release.set()
            await skills.close_agent_jobs()
        assert writes == ['first', 'second']
        assert len(set(threads)) == 1
    finally:
        release.set()
        await skills.close_agent_jobs()


@pytest.mark.asyncio
async def test_queued_exchange_carries_private_session_scope(tmp_path):
    config = Config()
    config.memory.path = str(tmp_path)
    skills = MemorySkills(config)
    try:
        await skills.start()
        session_id = skills.memory.session.session_id
        skills.memory.mark_private_session('private-origin')
        skills.queue_memory_exchange('Another session', 'Private reply', session_id='private-origin')
        await asyncio.gather(*tuple(skills._memory_writes))
        assert skills.memory.recall_history() == []
        skills.memory.mark_private_session(session_id)
        skills.queue_memory_exchange('Queued private turn', 'Queued private answer')
        await asyncio.gather(*tuple(skills._memory_writes))
        assert skills.memory.recall_history() == []
        assert not (skills.memory.root / 'pc' / 'history.md').exists()
    finally:
        await skills.close_agent_jobs()


@pytest.mark.asyncio
async def test_unreadable_profile_does_not_block_context_recovery(tmp_path):
    config = Config()
    config.memory.path = str(tmp_path)
    skills = MemorySkills(config)
    try:
        await skills.start()
        profile = tmp_path / 'USER.md'
        profile.write_bytes(b'\xff')
        assert await skills.context_async() == ''
        assert profile.read_bytes() == b'\xff'
        profile.write_text('Prefers copper notebooks')
        assert 'copper notebooks' in await skills.context_async()
    finally:
        await skills.close_agent_jobs()
