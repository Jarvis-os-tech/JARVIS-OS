"""Input delivery, foreground identity and application effects are distinct."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from skills import action_verification, ground_truth, system_control

WINDOW = {'address': '0x123', 'pid': 42, 'class': 'editor'}


@pytest.fixture
def boundary(monkeypatch):
    before = AsyncMock(return_value={'verified': True, 'window': WINDOW, 'healed': False})
    after = AsyncMock(return_value=dict(WINDOW))
    monkeypatch.setattr(ground_truth, 'prepare_action_target', before)
    monkeypatch.setattr(system_control, '_query_active_window', after)
    return SimpleNamespace(_gui_control=lambda: object()), before, after


@pytest.mark.asyncio
@pytest.mark.parametrize('adapter', sorted(action_verification.VERIFIED_ADAPTERS - {'window.manage'}))
async def test_same_foreground_never_proves_input_effect(boundary, adapter):
    owner, _, _ = boundary
    dispatch = AsyncMock(return_value={'status': 'success'})

    result = await action_verification.verify_adapter_action(owner, adapter, {}, dispatch)

    assert result['status'] == 'unverified_effect'
    assert result['verified'] is False
    assert result['pre_action_verified'] and result['post_action_focus_verified']
    dispatch.assert_awaited_once_with()


@pytest.mark.asyncio
@pytest.mark.parametrize('response', [
    {'status': 'success', 'verified': False},
    {'status': 'success', 'verified': True, 'target_verified': True},
    {'status': 'effect_observed'},
    {'status': 'effect_observed', 'verified': False},
])
async def test_delivery_or_status_label_cannot_be_promoted_to_verified_effect(boundary, response):
    owner, _, _ = boundary
    result = await action_verification.verify_adapter_action(
        owner, 'input.type', {}, AsyncMock(return_value=response))
    assert result['status'] == 'unverified_effect'
    assert result['verified'] is False


@pytest.mark.asyncio
async def test_explicit_effect_observation_is_preserved(boundary):
    owner, _, _ = boundary
    result = await action_verification.verify_adapter_action(owner, 'gui.type_at', {},
        AsyncMock(return_value={'status': 'effect_observed', 'verified': True}))
    assert result['status'] == 'effect_observed' and result['verified'] is True


@pytest.mark.asyncio
async def test_same_address_with_different_pid_cannot_verify_input(boundary):
    owner, _, after = boundary
    after.return_value = {**WINDOW, 'pid': 99}
    result = await action_verification.verify_adapter_action(owner, 'input.key', {},
        AsyncMock(return_value={'status': 'effect_observed', 'verified': True}))
    assert result['status'] == 'unverified_effect'
    assert not result['verified'] and not result['post_action_focus_verified']


@pytest.mark.asyncio
async def test_unknown_target_blocks_dispatch(boundary):
    owner, before, after = boundary
    before.return_value = {'verified': False, 'reason': 'foreground identity unavailable'}
    dispatch = AsyncMock()
    result = await action_verification.verify_adapter_action(owner, 'input.type', {}, dispatch)
    assert result['status'] == 'blocked' and not result['dispatched']
    dispatch.assert_not_awaited()
    after.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('action', ['close', 'minimize'])
async def test_verified_window_outcome_does_not_require_target_to_remain_focused(boundary, action):
    owner, _, after = boundary
    result = await action_verification.verify_adapter_action(owner, 'window.manage', {'action': action},
        AsyncMock(return_value={'status': 'success', 'verified': True, 'action': action}))
    assert result['verified'] and result['post_action_verified']
    after.assert_not_awaited()


@pytest.mark.asyncio
async def test_dispatch_failure_releases_bound_target(boundary):
    owner, _, _ = boundary
    with pytest.raises(OSError, match='input helper failed'):
        await action_verification.verify_adapter_action(owner, 'input.type', {},
            AsyncMock(side_effect=OSError('input helper failed')))
    assert ground_truth.ACTION_TARGET.get() is None

@pytest.mark.asyncio
async def test_named_editable_field_focus_is_bound_and_rechecked(monkeypatch):
    import json

    from control import cap_access
    from control.tools import Result

    token = '0.1:0123456789abcdef'
    calls = []

    def accessibility(_executor, capability, target, params):
        calls.append((capability, target, params))
        return Result(True, json.dumps({'verified': True, 'control': token}))

    monkeypatch.setattr(cap_access, 'execute', accessibility)
    monkeypatch.setattr(system_control, '_query_active_window', AsyncMock(return_value=WINDOW))

    context = await ground_truth.prepare_action_target({'target_field': 'Search box'})
    assert context['verified'] and context['field_control'] == token
    bound = ground_truth.ACTION_TARGET.set(context)
    try:
        assert await ground_truth.ensure_dispatch_focus() == (True, 'exact target is focused')
    finally:
        ground_truth.ACTION_TARGET.reset(bound)

    assert calls == [
        ('window.focus_editable', WINDOW['address'], {'label': 'Search box'}),
        ('window.verify_editable', WINDOW['address'], {'control': token}),
    ]


@pytest.mark.asyncio
async def test_named_editable_field_is_never_focused_in_a_terminal(monkeypatch):
    from control import cap_access

    terminal = {**WINDOW, 'class': 'foot'}
    monkeypatch.setattr(system_control, '_query_active_window', AsyncMock(return_value=terminal))
    focus = AsyncMock()
    monkeypatch.setattr(cap_access, 'execute', focus)

    result = await ground_truth.prepare_action_target({'target_field': 'Search box'})

    assert not result['verified'] and 'terminals' in result['reason']
    focus.assert_not_awaited()


@pytest.mark.asyncio
async def test_named_editable_field_requires_verified_registry_context():
    result = await system_control.type_text('Halloween', target_field='Search box')
    assert result['status'] == 'blocked' and not result['dispatched']


@pytest.mark.asyncio
@pytest.mark.parametrize('receipt', ['{"verified":false}', '{"verified":true,"control":"other"}'])
async def test_named_field_lost_before_dispatch_blocks_keyboard(monkeypatch, receipt):
    from control import cap_access
    from control.tools import Result

    monkeypatch.setattr(system_control, '_query_active_window', AsyncMock(return_value=WINDOW))
    monkeypatch.setattr(cap_access, 'execute', lambda *_: Result(True, receipt))
    send = AsyncMock()
    monkeypatch.setattr(system_control, '_subprocess_exec_bytes', send)
    token = ground_truth.ACTION_TARGET.set({'window': WINDOW, 'field_control': 'original'})
    try:
        result = await system_control.type_text('hello', target_field='Search')
    finally:
        ground_truth.ACTION_TARGET.reset(token)
    assert result['status'] == 'blocked' and not result['dispatched']
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_keyboard_timeout_never_replays_text_via_ydotool(monkeypatch):
    monkeypatch.setattr(system_control, '_query_active_window', AsyncMock(return_value=WINDOW))
    monkeypatch.setattr(system_control.shutil, 'which', lambda name: '/bin/' + name)
    send = AsyncMock(return_value=(-1, b'', b'command timed out'))
    monkeypatch.setattr(system_control, '_subprocess_exec_bytes', send)
    result = await system_control.type_text('hello')
    assert result['status'] == 'error' and result['partial']
    send.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('text', ['hello', 'first line\nsecond line'])
async def test_failed_return_after_typing_is_partial_failure(text):
    clipboard = {'value': b'prior'}

    async def command(*args, input_bytes=None, **_kwargs):
        if args[0].endswith('wl-paste'):
            return 0, b'text/plain\n' if '--list-types' in args else clipboard['value'], b''
        if args[0].endswith('wl-copy'):
            clipboard['value'] = input_bytes
            return 0, b'', b''
        return (1 if args[-1] == 'Return' else 0), b'', b''

    with patch.object(system_control.shutil, 'which', side_effect=lambda name, *, path=None: '/bin/' + name), \
            patch.object(system_control, '_query_active_window', AsyncMock(return_value=WINDOW)), \
            patch.object(system_control, '_subprocess_exec_bytes', AsyncMock(side_effect=command)) as run:
        result = await system_control.type_text(text, press_enter=True)

    assert result['status'] == 'error'
    assert result['verified'] is False and result['partial'] is True
    assert sum(call.args[-1] == 'Return' for call in run.await_args_list) == 1
    assert clipboard['value'] == b'prior'


@pytest.mark.asyncio
async def test_failed_clipboard_copy_never_pastes_old_clipboard():
    async def command(*args, **_kwargs):
        if args[0].endswith('wl-paste'):
            return 0, b'text/plain\n' if '--list-types' in args else b'prior', b''
        return 1, b'', b''

    with patch.object(system_control.shutil, 'which', side_effect=lambda name, *, path=None: '/bin/' + name), \
            patch.object(system_control, '_query_active_window', AsyncMock(return_value=WINDOW)), \
            patch.object(system_control, '_subprocess_exec_bytes', AsyncMock(side_effect=command)) as run:
        result = await system_control.type_text('first line\nsecond line', press_enter=True)

    assert result['status'] == 'error' and result['dispatched'] is False
    assert not any(call.args[-1] in ('v', 'Return') for call in run.await_args_list)


@pytest.mark.asyncio
async def test_clipboard_readback_mismatch_aborts_paste():
    async def command(*args, **_kwargs):
        if args[0].endswith('wl-paste'):
            return 0, b'text/plain\n' if '--list-types' in args else b'other', b''
        return 0, b'', b''

    with patch.object(system_control.shutil, 'which', side_effect=lambda name, *, path=None: '/bin/' + name), \
            patch.object(system_control, '_query_active_window', AsyncMock(return_value=WINDOW)), \
            patch.object(system_control, '_subprocess_exec_bytes', AsyncMock(side_effect=command)) as run:
        result = await system_control.type_text('hello\nworld', press_enter=True)

    assert result['status'] == 'error' and result['dispatched'] is False
    assert not any(call.args[-1] in ('v', 'Return') for call in run.await_args_list)


@pytest.mark.asyncio
async def test_rich_clipboard_is_not_overwritten():
    with patch.object(system_control.shutil, 'which', side_effect=lambda name, *, path=None: '/bin/' + name), \
            patch.object(system_control, '_query_active_window', AsyncMock(return_value=WINDOW)), \
            patch.object(system_control, '_subprocess_exec_bytes', AsyncMock(return_value=(0, b'image/png\n', b''))) as run:
        result = await system_control.type_text('hello\nworld')

    assert result['status'] == 'error'
    assert run.await_count == 1


@pytest.mark.asyncio
async def test_clipboard_restore_failure_is_reported_and_return_is_not_sent():
    clipboard = {'value': b'prior'}

    async def command(*args, input_bytes=None, **_kwargs):
        if args[0].endswith('wl-paste'):
            return 0, b'text/plain\n' if '--list-types' in args else clipboard['value'], b''
        if args[0].endswith('wl-copy'):
            if input_bytes == b'prior':
                return 1, b'', b''
            clipboard['value'] = input_bytes
        return 0, b'', b''

    with patch.object(system_control.shutil, 'which', side_effect=lambda name, *, path=None: '/bin/' + name), \
            patch.object(system_control, '_query_active_window', AsyncMock(return_value=WINDOW)), \
            patch.object(system_control, '_subprocess_exec_bytes', AsyncMock(side_effect=command)) as run:
        result = await system_control.type_text('hello\nworld', press_enter=True)
    assert result['status'] == 'error' and result['partial'] and result['dispatched']
    assert 'clipboard' in result['message'].lower()
    assert not any(call.args[-1] == 'Return' for call in run.await_args_list)


@pytest.mark.asyncio
async def test_bound_target_is_not_healed_before_return():
    other = {'address': '0x456', 'pid': 43, 'class': 'editor'}
    token = ground_truth.ACTION_TARGET.set({'window': WINDOW, 'healed': False})
    try:
        with patch.object(ground_truth, 'ensure_dispatch_focus', AsyncMock(return_value=(True, 'focused'))) as guard, \
                patch.object(system_control, '_query_active_window', AsyncMock(return_value=other)), \
                patch.object(system_control, '_subprocess_exec_bytes', AsyncMock(return_value=(0, b'', b''))) as run:
            result = await system_control.type_text('hello', press_enter=True)
    finally:
        ground_truth.ACTION_TARGET.reset(token)
    assert result['status'] == 'unverified_effect' and result['partial'] is True
    assert guard.await_count == 2
    assert run.await_count == 1 and run.await_args.args[-1] == '--text'
