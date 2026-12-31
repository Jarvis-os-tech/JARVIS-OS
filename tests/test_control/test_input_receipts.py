import json
import sys
from pathlib import Path
from unittest.mock import Mock

from control.config import Config
from control.outcomes import classify_result
from control.tools import Executor, Result


def focused_window():
    return {'address': '0x123', 'pid': 42, 'class': 'fixture', 'focusHistoryID': 0}


def test_typing_receipt_does_not_prove_an_app_or_message_effect(monkeypatch):
    executor = Executor(Config())
    monkeypatch.setattr(executor, '_window_geometry', lambda _: (focused_window(), ''))
    monkeypatch.setattr('control.tools.shutil.which', lambda _: '/bin/wtype')
    monkeypatch.setattr(executor, '_shell', Mock(return_value=Result(True, '')))
    result = executor.call('type_text', {'text': 'hi'})
    assert result.ok
    receipt = json.loads(result.output)
    assert receipt['dispatched'] is True
    assert receipt['verified'] is False
    assert not classify_result(result.as_tool_result()).completed
    executor._shell.assert_called_once_with([
        sys.executable, str(Path(__file__).resolve().parents[2] / 'control/wayland_keyboard.py'),
        '--text'], input_text='hi')


def test_shortcut_delivery_is_not_message_submission_evidence(monkeypatch):
    executor = Executor(Config())
    monkeypatch.setattr(executor, '_window_geometry', lambda _: (focused_window(), ''))
    monkeypatch.setattr(executor, '_dispatch_lua', Mock(return_value=Result(True, 'ok')))
    monkeypatch.setattr('control.tools.shutil.which', lambda _: '/bin/wtype')
    monkeypatch.setattr(executor, '_shell', Mock(return_value=Result(True, '')))
    result = executor.call('send_shortcut', {'mods': '', 'key': 'Enter', 'window': 'address:0x123'})
    assert result.ok
    assert not classify_result(result.as_tool_result()).completed
    executor._shell.assert_called_once_with([
        sys.executable, str(Path(__file__).resolve().parents[2] / 'control/wayland_keyboard.py'),
        '', 'Return'], timeout=3)


def test_typing_never_dispatches_without_a_focused_window(monkeypatch):
    executor = Executor(Config())
    monkeypatch.setattr(executor, '_window_geometry', lambda _: (None, 'nothing is focused'))
    dispatch = Mock(return_value=Result(True, ''))
    monkeypatch.setattr(executor, '_shell', dispatch)
    assert not executor.call('type_text', {'text': 'hi'}).ok
    dispatch.assert_not_called()


def test_terminal_typing_rejects_multiline_before_injection(monkeypatch):
    executor = Executor(Config())
    window = dict(focused_window(), **{'class': 'foot'})
    monkeypatch.setattr(executor, '_window_geometry', lambda _: (window, ''))
    dispatch = Mock(return_value=Result(True, ''))
    monkeypatch.setattr(executor, '_shell', dispatch)
    for text in ('first\nsecond', 'first\rsecond'):
        assert not executor.call('type_text', {'text': text, 'press_enter': True}).ok
    dispatch.assert_not_called()


def test_terminal_typing_does_not_submit_an_existing_draft(monkeypatch):
    executor = Executor(Config())
    window = dict(focused_window(), **{'class': 'foot'})
    monkeypatch.setattr(executor, '_window_geometry', lambda _: (window, ''))
    dispatch = Mock(return_value=Result(True, ''))
    monkeypatch.setattr(executor, '_shell', dispatch)
    assert not executor.call('type_text', {'text': 'hello', 'press_enter': True}).ok
    dispatch.assert_not_called()


def test_editor_typing_still_accepts_multiline(monkeypatch):
    executor = Executor(Config())
    window = dict(focused_window(), **{'class': 'antigravity'})
    monkeypatch.setattr(executor, '_window_geometry', lambda _: (window, ''))
    paste = Mock()
    monkeypatch.setattr('control.tools.page_text.paste_text', paste)
    result = executor.call('type_text', {'text': 'first\nsecond'})
    assert result.ok
    assert paste.call_args.args[0] == 'first\nsecond'


def test_typing_aborts_if_target_window_does_not_retain_focus(monkeypatch):
    executor = Executor(Config())
    monkeypatch.setattr(executor, '_tool_system_control', lambda *a, **k: Result(True, 'focused'))
    monkeypatch.setattr(executor, '_window_geometry', lambda _: ({'address': '0x999', 'pid': 7, 'class': 'fixture'}, ''))
    monkeypatch.setattr('control.tools.time.sleep', lambda _: None)
    dispatch = Mock(return_value=Result(True, ''))
    monkeypatch.setattr(executor, '_shell', dispatch)
    result = executor.call('type_text', {'text': 'hi', 'target_window': 'address:0x123'})
    assert not result.ok
    assert 'did not retain focus' in result.output
    dispatch.assert_not_called()


def test_typing_does_not_replay_or_run_ydotool_after_failure(monkeypatch):
    executor = Executor(Config())
    monkeypatch.setattr(executor, '_window_geometry', lambda _: (focused_window(), ''))
    monkeypatch.setattr('control.tools.shutil.which', lambda name: '/bin/ydotool' if name == 'ydotool' else None)
    calls = []
    def fake_shell(cmd, **_kwargs):
        calls.append(cmd)
        return Result(False, 'wayland_keyboard.py timed out')
    monkeypatch.setattr(executor, '_shell', fake_shell)
    result = executor.call('type_text', {'text': 'secret'})
    assert not result.ok
    assert len(calls) == 1
    assert 'wayland_keyboard.py' in calls[0][1]
