import pytest

from kernel.proactive.events import EventStatus
from kernel.proactive.runtime import ProactiveRuntime


@pytest.mark.asyncio
async def test_invalid_reminder_does_not_strand_other_claimed_events(tmp_path):
    runtime = ProactiveRuntime(tmp_path, None)
    try:
        broken = runtime.bus.publish('calendar_reminder', {'expires_at': 'invalid'})
        focus = runtime.bus.publish('focus_suggested', {'tasks': ['study']})
        result = await runtime.tick()
        assert runtime.bus.get(broken.id).status == EventStatus.FAILED
        assert runtime.bus.get(focus.id).status == EventStatus.COMPLETED
        assert [entry['status'] for entry in result['results']] == ['failed', 'suggested']
    finally:
        await runtime.close()
