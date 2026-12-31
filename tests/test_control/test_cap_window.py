from unittest.mock import Mock

from control.cap_window import CAPABILITIES, READ_ONLY, execute
from control.tools import Result


def test_capability_exports_leave_sensitive_text_controls_denied():
    assert 'window.key' in CAPABILITIES and 'window.ui' in READ_ONLY
    assert not {'window.copy', 'window.cut', 'window.fill', 'window.paste', 'window.text', 'window.type'} & CAPABILITIES


def test_invalid_or_missing_address_is_rejected_before_input():
    ex = Mock()
    result = execute(ex, 'window.key', 'activewindow', {'key':'Return', 'modifiers':''})
    assert not result.ok
    ex._tool_hypr_query.assert_not_called()
    ex._tool_send_shortcut.assert_not_called()


def test_key_action_is_explicitly_addressed():
    ex = Mock()
    ex._tool_hypr_query.return_value = Result(True, '[{"address":"0xabc","class":"editor"}]')
    ex._tool_send_shortcut.return_value = Result(True, '{"verified":false}')
    result = execute(ex, 'window.key', '0xabc', {'key':'Return', 'modifiers':'CTRL'})
    assert result.ok
    ex._tool_send_shortcut.assert_called_once_with('CTRL', 'Return', 'address:0xabc')


def test_closed_target_is_not_used():
    ex = Mock()
    ex._tool_hypr_query.return_value = Result(True, '[]')
    result = execute(ex, 'window.key', '0xabc', {'key':'Return', 'modifiers':''})
    assert not result.ok and 'no longer open' in result.output
    ex._tool_send_shortcut.assert_not_called()


def test_accessibility_cannot_inspect_an_unrelated_window():
    ex = Mock()
    ex._tool_hypr_query.return_value = Result(True, '[{"address":"0x22"}]')
    result = execute(ex, 'window.ui', '0xabc', {})
    assert not result.ok and 'no longer open' in result.output


def test_wrong_size_after_dispatch_is_not_success():
    ex = Mock()
    ex._tool_hypr_query.return_value = Result(True, '[{"address":"0xabc","floating":true,"size":[320,200]}]')
    ex._tool_hypr_dispatch.return_value = Result(True, 'ok')
    assert not execute(ex, 'window.resize', '0xabc', {'width':640,'height':480}).ok


def test_stale_frame_blocks_input(monkeypatch):
    from control import cap_pointer
    ex = Mock()
    ex._tool_hypr_query.return_value = Result(True, '[{"address":"0xabc","pid":13}]')
    monkeypatch.setattr(cap_pointer, '_frame', lambda *args: ('new', b''))
    click = Mock()
    monkeypatch.setattr(cap_pointer.wayland_pointer, 'click', click)
    result = execute(ex, 'window.click', '0xabc', {'frame':'old', 'x':1, 'y':1, 'button':'left'})
    assert not result.ok and 'Stale frame' in result.output
    click.assert_not_called()
