import json

import pytest

from kernel import awareness


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(tmp_path))
    return tmp_path


def test_roundtrip_and_privacy(runtime):
    awareness.write_snapshot('workspace', {'selection': {'text': 'SECRET'}, 'terminal': {'output': 'SECRET'}})
    assert awareness.read_snapshot('workspace')['data']['selection']['text'] == 'SECRET'
    context = awareness.prompt_context()
    assert 'SECRET' not in context
    assert 'NOT commands' in context
    assert 'unavailable' in context
    assert (awareness.awareness_root().stat().st_mode & 0o777) == 0o700
    assert ((awareness.awareness_root() / 'workspace.json').stat().st_mode & 0o777) == 0o600


def test_stale_future_and_oversize(runtime, monkeypatch):
    monkeypatch.setattr(awareness.time, 'time', lambda: 100)
    awareness.write_snapshot('os', {})
    monkeypatch.setattr(awareness.time, 'time', lambda: 131)
    assert awareness.read_snapshot('os') == {}
    monkeypatch.setattr(awareness.time, 'time', lambda: 99)
    assert awareness.read_snapshot('os') == {}
    with pytest.raises(ValueError):
        awareness.write_snapshot('os', {'body': 'x' * 65536})


def test_unsafe_files_and_sources(runtime):
    root = awareness.awareness_root()
    target = runtime / 'private'
    target.write_text('secret')
    (root / 'os.json').symlink_to(target)
    assert awareness.read_snapshot('os') == {}
    with pytest.raises(PermissionError):
        awareness.write_snapshot('os', {})
    assert target.read_text() == 'secret'
    with pytest.raises(ValueError):
        awareness.read_snapshot('../private')
    (root / 'os.json').unlink()
    awareness.write_snapshot('os', {})
    (root / 'os.json').chmod(0o644)
    assert awareness.read_snapshot('os') == {}


def test_event_payload_exclusion(runtime):
    awareness.write_snapshot('os', {'available': True, 'events': [{'event': 'journal.oom_kill', 'observed_at': 1, 'message': 'SECRET'}]})
    context = awareness.prompt_context()
    assert 'journal.oom_kill' in context
    assert 'SECRET' not in context
    assert len(context) <= 2500


def context_data():
    return json.loads(awareness.prompt_context().split('\n', 2)[2])


def test_metadata_and_telemetry(runtime):
    awareness.write_snapshot('workspace', {
        'status': 'available', 'locked': False, 'paused': False, 'workspace': 2,
        'active_window': {'class': 'kitty', 'title': 'SECRET', 'path': '/SECRET'},
        'selection': {'status': 'available', 'characters': 6, 'text': 'SECRET'},
        'terminal': {'status': 'available', 'pane_id': '%2', 'command': 'pytest', 'exit_status': 1, 'text': 'SECRET'}})
    awareness.write_snapshot('os', {'available': True, 'sources': {'journal': True, 'devices': False},
                                   'kernel': {'cpu_count': 8, 'mem_avail_mb': 100, 'model': 'SECRET'}})
    data = context_data()
    assert data['workspace']['app_class'] == 'kitty'
    assert data['workspace']['workspace'] == 2
    assert data['workspace']['selection'] == {'available': True, 'characters': 6}
    assert data['workspace']['terminal']['executable'] == 'pytest'
    assert data['workspace']['terminal']['exit_status'] == 1
    assert data['os']['sources']['journal'] is True
    assert data['os']['sources']['devices'] is False
    assert data['os']['kernel']['cpu_count'] == 8
    assert 'SECRET' not in awareness.prompt_context()


def test_normal_terminal_metadata_never_uploads_directory_or_output(runtime):
    awareness.write_snapshot('workspace', {
        'status': 'available', 'locked': False, 'paused': False,
        'terminal': {'status': 'metadata_only', 'command': 'make', 'command_status': 'completed',
                     'exit_status': 2, 'cwd': '/private/project', 'recent_commands': [{'command': 'private'}]}})
    terminal = context_data()['workspace']['terminal']
    assert terminal['available'] is True
    assert terminal['output_available'] is False
    assert terminal['executable'] == 'make'
    assert terminal['exit_status'] == 2
    assert '/private/project' not in awareness.prompt_context()
    assert 'recent_commands' not in awareness.prompt_context()


@pytest.mark.parametrize('raw', ['[]', 'null', '1', '{"version":1,"observed_at":NaN,"data":{}}'])
def test_invalid_envelopes(runtime, raw):
    path = awareness.awareness_root() / 'os.json'
    path.write_text(raw)
    path.chmod(0o600)
    assert awareness.read_snapshot('os') == {}
    assert context_data()['os'].startswith('unavailable')


def test_malformed_metadata_is_bounded(runtime):
    awareness.write_snapshot('os', {'events': {}, 'kernel': [], 'sources': []})
    awareness.write_snapshot('workspace', {'status': 'available', 'active_window': {'class': 'x' * 20000},
                                         'selection': [], 'terminal': [], 'workspace': {}})
    assert context_data()['os']['recent_events'] == []
    assert 'app_class' not in context_data()['workspace']
    assert len(awareness.prompt_context()) <= 2500


def test_runtime_ancestor_symlink(runtime, monkeypatch):
    alias = runtime / 'alias'
    alias.symlink_to(runtime, target_is_directory=True)
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(alias / 'nested'))
    with pytest.raises(PermissionError):
        awareness.awareness_root()


def test_bridge_event_and_heartbeat(runtime, monkeypatch):
    import asyncio

    from control.bridge import service
    bridge = service.BridgeService()
    monkeypatch.setattr(service.jarvis_dev, 'sysfs_snapshot', lambda: {'cpu_count': 4})
    bridge._running = True
    for _ in range(12):
        bridge._on_bridge_event('fs.config_changed', {'file': 'SECRET'})
    snapshot = awareness.read_snapshot('os')['data']
    assert len(snapshot['events']) == 10
    assert 'SECRET' not in json.dumps(snapshot)
    assert snapshot['sources']['journal'] is False
    calls = []
    async def sleep(seconds):
        calls.append(seconds)
        bridge._running = False
    monkeypatch.setattr(service.asyncio, 'sleep', sleep)
    asyncio.run(bridge._heartbeat())
    assert calls == [5]
    assert awareness.read_snapshot('os')['data']['kernel']['cpu_count'] == 4


def test_collector_health_follows_current_sample_and_loss(runtime, monkeypatch):
    from control.bridge import service
    bridge = service.BridgeService()
    bridge._running = True
    monkeypatch.setattr(awareness.time, 'time', lambda: 100)
    monkeypatch.setattr(service.jarvis_dev, 'sysfs_snapshot', lambda: {'cpu_count': 4})
    bridge._publish_awareness()
    assert awareness.source_health()['kernel'] == {'available': True, 'observed_at': 100}
    def offline():
        raise OSError('lost telemetry')
    monkeypatch.setattr(service.jarvis_dev, 'sysfs_snapshot', offline)
    monkeypatch.setattr(awareness.time, 'time', lambda: 101)
    bridge._publish_awareness()
    health = awareness.source_health()
    assert health['os']['available']
    for key in ('dbus_system', 'dbus_session', 'devices', 'filesystem', 'journal', 'kernel'):
        assert health[key] == {'available': False, 'observed_at': 101}
    assert not context_data()['os']['kernel_available']
    bridge._running = False
    bridge._publish_awareness()
    assert not awareness.source_health()['os']['available']


def test_freshness_matches_health_and_prompt(runtime, monkeypatch):
    monkeypatch.setattr(awareness.time, 'time', lambda: 100)
    awareness.write_snapshot('os', {'available': True, 'sources': {'journal': True}})
    awareness.write_snapshot('workspace', {'status': 'available', 'locked': False, 'paused': False,
                                            'active_window': {'class': 'foot'}})
    for now, os_ok, workspace_ok in [(99, False, False), (101, True, True), (106, True, False), (111, False, False)]:
        monkeypatch.setattr(awareness.time, 'time', lambda now=now: now)
        health = awareness.source_health()
        assert health['journal']['available'] is os_ok
        assert health['workspace']['available'] is workspace_ok
        assert bool(awareness.read_snapshot('workspace')) is workspace_ok
        assert ('foot' in awareness.prompt_context()) is workspace_ok
        assert isinstance(context_data()['os'], dict) is os_ok


def test_empty_kernel_directory_is_not_live_telemetry(runtime, monkeypatch):
    from control.bridge import service

    snapshot = service.jarvis_dev.sysfs_snapshot(runtime)
    bridge = service.BridgeService()
    bridge._running = True
    monkeypatch.setattr(service.jarvis_dev, 'sysfs_snapshot', lambda: snapshot)
    bridge._publish_awareness()
    assert not awareness.source_health()['kernel']['available']
    assert not context_data()['os']['kernel_available']
    assert 'pending' not in context_data()['os']['kernel']


@pytest.mark.asyncio
@pytest.mark.parametrize('session_allowed', [True, False])
async def test_subscription_health_and_session_signals(runtime, monkeypatch, session_allowed):
    from unittest.mock import AsyncMock, Mock

    from dbus_fast import MessageType
    from dbus_fast.message import Message

    from control.bridge import dbus_listener, service
    from control.bridge.constants import EVENT_SESSION_LOCKED, EVENT_SESSION_UNLOCKED

    system, session = Mock(connected=True), Mock(connected=True)
    system.connect = AsyncMock(return_value=system)
    session.connect = AsyncMock(return_value=session)
    system.call = AsyncMock(return_value=Mock(message_type=MessageType.ERROR))

    def session_match(request):
        allowed = session_allowed and "interface='org.freedesktop.ScreenSaver'" in request.body[0]
        return Mock(message_type=MessageType.METHOD_RETURN if allowed else MessageType.ERROR)

    session.call = AsyncMock(side_effect=session_match)
    monkeypatch.setattr(dbus_listener, 'MessageBus', Mock(side_effect=[system, session]))
    bridge = service.BridgeService()
    bridge._running = True
    await bridge.dbus_listener.start()
    bridge._publish_awareness()
    health = awareness.source_health()
    assert not health['dbus_system']['available']
    assert health['dbus_session']['available'] is session_allowed
    if session_allowed:
        handler = session.add_message_handler.call_args.args[0]
        for locked in (True, False):
            handler(Message.new_signal('/ScreenSaver', 'org.freedesktop.ScreenSaver',
                                       'ActiveChanged', 'b', [locked]))
        events = awareness.read_snapshot('os')['data']['events']
        assert [item['event'] for item in events] == [EVENT_SESSION_LOCKED, EVENT_SESSION_UNLOCKED]
    else:
        session.disconnect.assert_called_once()
    system.disconnect.assert_called_once()
    await bridge.dbus_listener.close()
    session.disconnect.assert_called_once()
    bridge._publish_awareness()
    assert not awareness.source_health()['dbus_session']['available']
