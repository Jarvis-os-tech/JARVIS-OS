"""Focused unit tests for Phase 1 control modes, Stop gate, and observation state IDs."""
from control.execution_policy import (
    CONTROL_MODE_BACKGROUND,
    CONTROL_MODE_DRIVE,
    CONTROL_MODE_DRY_RUN,
    CONTROL_MODE_GUIDE,
    ObservationState,
    StopController,
    evaluate_control_mode,
    normalize_control_mode,
    requires_confirmation,
)


def test_normalize_control_mode_defaults_and_rejects_unknown():
    assert normalize_control_mode(None) == CONTROL_MODE_BACKGROUND
    assert normalize_control_mode('Dry run') == CONTROL_MODE_DRY_RUN
    assert normalize_control_mode('guide') == CONTROL_MODE_GUIDE
    assert normalize_control_mode('DRIVE') == CONTROL_MODE_DRIVE
    assert normalize_control_mode('unsafe_mode') is None
    assert normalize_control_mode(123) is None


def test_evaluate_control_mode_matrix():
    assert evaluate_control_mode('guide', 'window.click').effect == 'point_only'
    assert evaluate_control_mode('guide', 'window.click').allowed is False

    assert evaluate_control_mode('dry_run', 'window.click').effect == 'preview_only'
    assert evaluate_control_mode('dry_run', 'window.click').allowed is False

    bg_pointer = evaluate_control_mode('background', 'window.click')
    assert bg_pointer.allowed is False
    assert bg_pointer.effect == 'pointer_blocked'
    bg_non_pointer = evaluate_control_mode('background', 'desktop.workspaces')
    assert bg_non_pointer.allowed is True
    assert bg_non_pointer.effect == 'execute'

    drive_ok = evaluate_control_mode('drive', 'window.click', pointer_moved=False)
    assert drive_ok.allowed is True
    assert drive_ok.effect == 'execute'

    drive_paused = evaluate_control_mode('drive', 'window.click', pointer_moved=True)
    assert drive_paused.allowed is False
    assert drive_paused.effect == 'paused_user_moved_pointer'

    invalid = evaluate_control_mode('unknown', 'window.click')
    assert invalid.allowed is False
    assert invalid.effect == 'invalid_mode'


def test_stop_controller_invalidates_approvals_and_runs_callbacks():
    ctl = StopController(double_tap_window_s=0.45)
    cancelled: list[str] = []
    ctl.register_cancel_callback(cancelled.append)

    token = ctl.issue_approval_token()
    assert ctl.is_approval_valid(token) is True

    # Single Esc tap does not trigger stop.
    assert ctl.record_escape_tap(10.0) is False
    assert ctl.stopped is False

    # Slow second Esc tap does not trigger stop.
    assert ctl.record_escape_tap(11.0) is False
    assert ctl.stopped is False

    # Fast double-tap Esc triggers stop and invalidates prior approvals.
    assert ctl.record_escape_tap(11.2) is True
    assert ctl.stopped is True
    assert ctl.reason == 'double_tap_escape'
    assert cancelled == ['double_tap_escape']
    assert ctl.is_approval_valid(token) is False

    # Clearing stop keeps the incremented epoch so pre-stop approvals stay invalid.
    ctl.clear_stop()
    assert ctl.stopped is False
    assert ctl.is_approval_valid(token) is False
    assert ctl.is_approval_valid(ctl.issue_approval_token()) is True


def test_stop_controller_ignores_failing_callback():
    ctl = StopController()
    seen: list[str] = []

    def boom(_reason: str) -> None:
        raise RuntimeError('callback failure')

    ctl.register_cancel_callback(boom)
    ctl.register_cancel_callback(seen.append)
    ctl.trigger_stop('socket_stop')
    assert ctl.stopped is True
    assert seen == ['socket_stop']


def test_observation_state_is_single_use_and_supersedes_previous():
    obs = ObservationState()
    first = obs.next_state_id()
    second = obs.next_state_id()
    assert first != second
    assert obs.consume_state_id(first) is False
    assert obs.consume_state_id(second) is True
    assert obs.consume_state_id(second) is False
    assert obs.consume_state_id('') is False


def test_existing_requires_confirmation_unchanged():
    assert requires_confirmation('shutdown_system') is True
    assert requires_confirmation('system_control', {'action': 'volume_set', 'value': 50}) is False


def test_ipc_emergency_stop_cancels_and_invalidates_globally():
    import asyncio
    import json

    from control.execution_policy import OBSERVATION_STATE, STOP_CONTROLLER
    from voice.ipc import ControlServer

    events: list[str] = []
    server = ControlServer(
        interrupt_cb=lambda: events.append('interrupt'),
        cancel_cb=lambda: events.append('cancel'),
        emergency_stop_cb=lambda reason: events.append(f'stop:{reason}'),
    )
    STOP_CONTROLLER.clear_stop()
    token = STOP_CONTROLLER.issue_approval_token()
    obs_id = OBSERVATION_STATE.next_state_id()
    try:
        raw = asyncio.run(server._handle_json_command({'command': 'emergency_stop', 'reason': 'cli_test'}))
        payload = json.loads(raw)
        assert payload['status'] == 'stopped'
        assert payload['stopped'] is True
        assert payload['reason'] == 'cli_test'
        assert STOP_CONTROLLER.stopped is True
        assert STOP_CONTROLLER.is_approval_valid(token) is False
        assert OBSERVATION_STATE.consume_state_id(obs_id) is False
        assert events == ['interrupt', 'cancel', 'stop:cli_test']

        # Plain-text socket command uses the same path.
        events.clear()
        raw_text = asyncio.run(server._dispatch('emergency-stop hotkey'))
        payload_text = json.loads(raw_text)
        assert payload_text['status'] == 'stopped'
        assert payload_text['reason'] == 'hotkey'
        assert events == ['interrupt', 'cancel', 'stop:hotkey']
    finally:
        STOP_CONTROLLER.clear_stop()
        OBSERVATION_STATE.invalidate()


def test_cap_pointer_aborts_on_stop_and_occlusion(monkeypatch):
    from unittest.mock import Mock

    import pytest

    from control import cap_pointer
    from control.execution_policy import STOP_CONTROLLER

    window = {'address': '0xabc', 'pid': 13, 'at': [0, 0], 'size': [400, 300], 'workspace': {'id': 1}, 'floating': False}
    ex = Mock()
    ex._screen_unavailable.return_value = ''

    # Stop aborts immediately before any query or input.
    STOP_CONTROLLER.trigger_stop('test_abort')
    try:
        with pytest.raises(ValueError, match='emergency_stop'):
            cap_pointer.execute(ex, 'window.pointer', window, {'x': 10, 'y': 10})
    finally:
        STOP_CONTROLLER.clear_stop()

    # Floating window covering the target point aborts as occluded.
    monkeypatch.setattr(cap_pointer.wayland_pointer, 'query', lambda kind: [
        {'address': '0xabc', 'pid': 13, 'at': [0, 0], 'size': [400, 300], 'workspace': {'id': 1}, 'floating': False, 'focusHistoryID': 1},
        {'address': '0xdef', 'pid': 99, 'at': [0, 0], 'size': [200, 200], 'workspace': {'id': 1}, 'floating': True, 'focusHistoryID': 0},
    ] if kind == 'clients' else {**window, 'locked': False})
    with pytest.raises(ValueError, match='occluded'):
        cap_pointer.execute(ex, 'window.pointer', window, {'x': 50, 'y': 50})

    # Locked seat aborts before verifying window match.
    monkeypatch.setattr(cap_pointer.wayland_pointer, 'query', lambda _kind: {**window, 'locked': True})
    with pytest.raises(ValueError, match='locked'):
        cap_pointer._focused(ex, window)


def test_ipc_control_mode_and_background_receipt_non_replay():
    import asyncio
    import json

    from kernel.background_tasks import BackgroundTaskManager
    from voice.ipc import ControlServer

    state = {'control_mode': 'background'}
    def set_mode(mode: str) -> dict:
        state['control_mode'] = mode
        return {'control_mode': mode}

    server = ControlServer(status_provider=lambda: dict(state), set_control_mode_cb=set_mode)
    assert json.loads(asyncio.run(server._dispatch('control_mode')))['control_mode'] == 'background'
    res = json.loads(asyncio.run(server._dispatch('control_mode drive')))
    assert res == {'status': 'ok', 'control_mode': 'drive'}
    assert 'error' in json.loads(asyncio.run(server._dispatch('control_mode bogus')))

    mgr = BackgroundTaskManager()
    try:
        assert mgr.claim_receipt('rcpt-1', 'task-1') is True
        assert mgr.claim_receipt('rcpt-1', 'task-1') is False
        assert mgr.claim_receipt('') is False
    finally:
        mgr.close()
