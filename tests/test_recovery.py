# tests/test_recovery.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voice.recovery import ConnectionRecovery


class FakeError(Exception):
    def __init__(self, code=None):
        self.code = code

def test_429_enforces_60s_minimum_delay():
    """Fix 1: rate-limit must wait at least 60 seconds."""
    recovery = ConnectionRecovery(retry_budget=5)
    decision = recovery.decide(FakeError(429))
    assert decision.delay >= 60.0
    assert not decision.fatal
    assert not decision.fresh_session

def test_429_repeated_still_enforces_60s():
    """Fix 1: repeated 429s still enforce 60s floor."""
    recovery = ConnectionRecovery(retry_budget=10)
    for _ in range(3):
        decision = recovery.decide(FakeError(429))
    assert decision.delay >= 60.0

def test_second_rate_limited_resume_keeps_floor_when_starting_fresh():
    recovery = ConnectionRecovery()
    first = recovery.decide(FakeError(429), attempted_resume=True)
    second = recovery.decide(FakeError(429), attempted_resume=True)
    assert first.delay >= 60 and second.delay >= 60
    assert second.fresh_session and not second.fatal

def test_setup_timeout_retains_resume_handle():
    """Fix 2: setup timeout without session_opened keeps resume context."""
    recovery = ConnectionRecovery(retry_budget=5)
    decision = recovery.decide(
        TimeoutError('connect timeout'),
        attempted_resume='handle-abc',
        session_opened=False,
    )
    # First failed resume: should NOT force fresh session yet
    assert not decision.fresh_session
    assert not decision.fatal

def test_setup_timeout_after_two_failures_goes_fresh():
    """Fix 2: after 2 failed resumes, fall back to fresh session with non-zero backoff."""
    recovery = ConnectionRecovery(retry_budget=5)
    first = recovery.decide(
        TimeoutError('timeout 1'),
        attempted_resume='handle-abc',
        session_opened=False,
    )
    decision = recovery.decide(
        TimeoutError('timeout 2'),
        attempted_resume='handle-abc',
        session_opened=False,
    )
    assert decision.fresh_session
    assert not decision.fatal
    assert first.delay > 0.0
    assert decision.delay > 0.0
    assert decision.delay >= first.delay

def test_400_on_resume_goes_fresh_immediately():
    """Fix 3: 400 on a resumed session = resume rejection → fresh session."""
    recovery = ConnectionRecovery(retry_budget=5)
    decision = recovery.decide(
        FakeError(400),
        attempted_resume='handle-xyz',
        session_opened=False,
    )
    assert decision.fresh_session
    assert decision.delay == 0.0
    assert not decision.fatal

def test_400_without_resume_is_fatal():
    """Fix 3: 400 on a non-resumed session is truly fatal."""
    recovery = ConnectionRecovery(retry_budget=5)
    decision = recovery.decide(
        FakeError(400),
        attempted_resume=None,
        session_opened=False,
    )
    assert decision.fatal

def test_successful_session_resets_failures():
    recovery = ConnectionRecovery(retry_budget=5)
    recovery.decide(FakeError(503))
    recovery.decide(FakeError(503))
    decision = recovery.decide(
        ConnectionError('closed'),
        session_opened=True,
        session_seconds=120.0,
    )
    # After a long session, failures should be reset
    assert decision.delay <= 2.0

def test_1008_on_resume_enforces_minimum_6s_delay_and_fresh_session():
    """1008 on resumed session must enforce minimum 6s backoff and fresh session reset."""
    recovery = ConnectionRecovery(retry_budget=5)
    decision = recovery.decide(
        FakeError(1008),
        attempted_resume='handle-xyz',
        session_opened=False,
    )
    assert decision.fresh_session is True
    assert decision.delay >= 6.0
    assert not decision.fatal
    assert decision.code == 1008

def test_1008_without_resume_enforces_minimum_6s_delay_and_fresh_session():
    """1008 without resume must also enforce minimum 6s backoff and fresh session reset."""
    recovery = ConnectionRecovery(retry_budget=5)
    decision = recovery.decide(
        FakeError(1008),
        attempted_resume=None,
        session_opened=False,
    )
    assert decision.fresh_session is True
    assert decision.delay >= 6.0
    assert not decision.fatal
    assert decision.code == 1008

def test_already_connected_error_message_enforces_6s_and_fresh():
    """Error message containing 'session is already connected to an existing client' triggers 6s backoff and fresh reset."""
    recovery = ConnectionRecovery(retry_budget=5)
    err = RuntimeError("BidiGenerateContent: session is already connected to an existing client")
    decision = recovery.decide(err, attempted_resume='handle-abc')
    assert decision.fresh_session is True
    assert decision.delay >= 6.0
    assert not decision.fatal
    assert decision.code == 1008

def test_1008_exponential_backoff_scales_above_6s():
    """Multiple consecutive 1008 errors scale exponential backoff above 6s floor."""
    recovery = ConnectionRecovery(retry_budget=10)
    delays = []
    for _ in range(5):
        d = recovery.decide(FakeError(1008))
        delays.append(d.delay)
    # Failures: 1->6.0, 2->6.0, 3->6.0, 4->8.0, 5->16.0
    assert delays[0] >= 6.0
    assert delays[3] == 8.0
    assert delays[4] == 16.0


def test_repeated_opening_handshake_timeouts_transition_to_degraded_probing():
    recovery = ConnectionRecovery(retry_budget=5)
    decisions = [
        recovery.decide(TimeoutError('provider opening handshake timed out'), session_opened=False)
        for _ in range(12)
    ]
    within_budget = decisions[:5]
    exhausted = decisions[5:]
    assert [d.delay for d in within_budget] == [1.0, 2.0, 4.0, 8.0, 16.0]
    assert all(not d.degraded and not d.fatal and not d.fresh_session for d in within_budget)
    assert all(d.degraded and d.delay == recovery.offline_probe_delay for d in exhausted)
    assert all(0 < d.delay <= 60.0 and not d.fatal and not d.fresh_session for d in exhausted)
    assert recovery.degraded is True


def test_repeated_400_on_resume_bounds_tight_loop_after_budget():
    recovery = ConnectionRecovery(retry_budget=2)
    d1 = recovery.decide(FakeError(400), attempted_resume='h1')
    d2 = recovery.decide(FakeError(400), attempted_resume='h2')
    d3 = recovery.decide(FakeError(400), attempted_resume='h3')
    assert d1.fresh_session and d1.delay == 0.0 and not d1.degraded
    assert d2.fresh_session and d2.delay == 0.0 and not d2.degraded
    assert d3.fresh_session and d3.degraded and d3.delay == recovery.offline_probe_delay
    assert not d3.fatal


def test_retry_after_attribute_and_header_respected_and_capped():
    class RetryAfterError(Exception):
        def __init__(self, code, retry_after=None, headers=None):
            self.code = code
            if retry_after is not None:
                self.retry_after = retry_after
            if headers is not None:
                self.headers = headers

    recovery = ConnectionRecovery(retry_budget=5)
    d1 = recovery.decide(RetryAfterError(503, retry_after=45))
    assert d1.delay == 45.0
    d2 = recovery.decide(RetryAfterError(503, headers={'Retry-After': '120'}))
    assert d2.delay == 120.0
    d3 = recovery.decide(RetryAfterError(503, retry_after=9999))
    assert d3.delay == 300.0
    # Invalid Retry-After values are ignored safely.
    for bad in (-5, float('nan'), float('inf'), True, 'not-a-number'):
        d = recovery.decide(RetryAfterError(503, retry_after=bad))
        assert 0 < d.delay <= 300.0


def test_jitter_stays_bounded_above_floor():
    class RetryAfterError(Exception):
        def __init__(self, code, retry_after):
            self.code = code
            self.retry_after = retry_after

    recovery = ConnectionRecovery(retry_budget=5, jitter_ratio=0.2)
    for _ in range(20):
        d = recovery.decide(FakeError(429))
        assert 60.0 <= d.delay <= 72.0
        assert not d.fatal
    for _ in range(20):
        d = recovery.decide(RetryAfterError(503, retry_after=120))
        assert 120.0 <= d.delay <= 144.0
        assert not d.fatal


def test_long_successful_session_clears_degraded_state():
    recovery = ConnectionRecovery(retry_budget=2)
    for _ in range(4):
        recovery.decide(FakeError(503))
    assert recovery.degraded is True
    recovered = recovery.decide(ConnectionError('closed'), session_opened=True, session_seconds=120.0)
    assert recovered.degraded is False
    assert recovery.degraded is False
    assert recovered.delay == 1.0


def test_non_transient_error_becomes_fatal_after_budget():
    recovery = ConnectionRecovery(retry_budget=2)
    d1 = recovery.decide(ValueError('weird 1'))
    d2 = recovery.decide(ValueError('weird 2'))
    d3 = recovery.decide(ValueError('weird 3'))
    assert not d1.fatal and not d2.fatal and d3.fatal

