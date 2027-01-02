"""Address-scoped AT-SPI window capability tests."""
import json
from unittest.mock import patch

from control.cap_access import CAPABILITIES, READ_ONLY, execute


def test_all_accessibility_capabilities_are_exported():
    assert CAPABILITIES == {
        'window.ui', 'window.controls', 'window.activate', 'window.caret',
        'window.control_focus', 'window.focus_editable', 'window.verify_editable',
        'window.delete', 'window.replace_sentence', 'window.select_item', 'window.select_text',
        'window.value', 'window.wait_event',
    }
    assert READ_ONLY == {'window.ui', 'window.controls', 'window.wait_event'}


def test_invalid_address_and_parameters_fail_before_subprocess():
    with patch('control.cap_access.cap_native.run') as run:
        assert not execute(None, 'window.ui', 'activewindow', {}).ok
        assert not execute(None, 'window.caret', '0xabc', {'offset': -1}).ok
        assert not execute(None, 'window.replace_sentence', '0xabc', {'index': 1, 'text': ''}).ok
        run.assert_not_called()


def test_read_passes_exact_request_to_isolated_interpreter():
    with patch('control.cap_access.cap_native.run', return_value='{"verified":true,"controls":[]}') as run:
        result = execute(None, 'window.ui', '0xabc', {})
    assert result.ok and json.loads(result.output) == {'verified': True, 'controls': []}
    argv = run.call_args.args[0]
    assert argv[:3] == ['/usr/bin/python3', '-I', '-c']
    assert json.loads(argv[4]) == {'capability': 'window.ui', 'target': '0xabc', 'params': {}}
    assert run.call_args.kwargs == {'timeout': 6, 'limit': 32000}


def test_mutating_operation_preserves_verified_false():
    params = {'control': '0.1:0123456789abcdef', 'action': 'press'}
    with patch('control.cap_access.cap_native.run', return_value='{"verified":false,"operation":"window.activate"}') as run:
        result = execute(None, 'window.activate', '0xabc', params)
    assert result.ok and json.loads(result.output)['verified'] is False
    assert json.loads(run.call_args.args[0][4]) == {'capability': 'window.activate', 'target': '0xabc', 'params': params}


def test_named_editable_focus_is_address_scoped_and_rechecked():
    token = '0.1:0123456789abcdef'
    with patch('control.cap_access.cap_native.run', side_effect=[
            json.dumps({'verified': True, 'control': token}),
            json.dumps({'verified': True, 'control': token}),
    ]) as run:
        focused = execute(None, 'window.focus_editable', '0xabc', {'label': 'Search box'})
        verified = execute(None, 'window.verify_editable', '0xabc', {'control': token})

    assert json.loads(focused.output) == {'verified': True, 'control': token}
    assert json.loads(verified.output) == {'verified': True, 'control': token}
    assert [json.loads(call.args[0][4]) for call in run.call_args_list] == [
        {'capability': 'window.focus_editable', 'target': '0xabc', 'params': {'label': 'Search box'}},
        {'capability': 'window.verify_editable', 'target': '0xabc', 'params': {'control': token}},
    ]


def test_wait_event_is_bounded_and_bad_child_json_fails():
    with patch('control.cap_access.cap_native.run', return_value='not json') as run:
        result = execute(None, 'window.wait_event', '0xabc', {'event': 'object:text-changed', 'timeout_ms': 60000})
    assert not result.ok and run.call_args.kwargs['timeout'] == 65


def test_mutating_accessibility_action_aborts_on_emergency_stop():
    from control.execution_policy import STOP_CONTROLLER
    params = {'control': '0.1:0123456789abcdef', 'action': 'press'}
    STOP_CONTROLLER.trigger_stop('atspi_abort')
    try:
        with patch('control.cap_access.cap_native.run') as run:
            result = execute(None, 'window.activate', '0xabc', params)
            assert not result.ok and 'emergency_stop' in result.output
            run.assert_not_called()
        with patch('control.cap_access.cap_native.run', return_value='{"verified":true,"controls":[]}'):
            assert execute(None, 'window.ui', '0xabc', {}).ok
    finally:
        STOP_CONTROLLER.clear_stop()
