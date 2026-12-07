from unittest.mock import AsyncMock

import pytest

from voice.daemon import LiveVoice
from voice.playback import Playback


@pytest.mark.asyncio
async def test_response_timeout_retains_valid_session_resume_handle(monkeypatch):
    voice = LiveVoice(Playback('test'))
    voice.resume_handle = 'valid-session-handle'
    voice._reply_authorized = True
    voice._reply_started = True
    voice._last_progress = 0
    voice._user_text = 'What happened to my request?'

    monkeypatch.setattr('voice.daemon.time.monotonic', lambda: 36)
    monkeypatch.setattr('voice.daemon.asyncio.sleep', AsyncMock())

    with pytest.raises(ConnectionError, match='Voice response timed out'):
        await voice.monitor_response()

    assert voice.resume_handle == 'valid-session-handle'
