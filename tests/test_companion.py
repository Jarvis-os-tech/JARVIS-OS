"""AT-13/15/16: local simulation only, real proactive Store, HTTP and optional Chromium."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time

import httpx
import pytest

from connectors.companion import Conflict, Mailbox, desktop_update
from connectors.companion.__main__ import Server, origin, sync, token
from control import lifecycle
from memory.proactive import ProactiveRuntime

NOW = datetime(2099, 1, 5, 11, tzinfo=UTC)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    monkeypatch.setenv('AUTONOMY_MODE', 'Balanced')
    rt = ProactiveRuntime(tmp_path / 'memory', runtime_dir=tmp_path / 'run', clock=NOW.timestamp)
    rt.add_goal('edit', 'Edit captions')
    rt.add_slot('edit', NOW)
    rt.tick()
    return rt


@contextmanager
def running(root, rt=None):
    with Server(root, runtime=rt, clock=NOW.timestamp) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=server.origin, trust_env=False,
                              headers={'Authorization': 'Bearer ' + server.owner}) as client:
                yield server, client
        finally:
            server.shutdown()
            thread.join()


def test_local_private_scope_and_ack(runtime, tmp_path, capsys):
    runtime.add_goal('private', 'Password: never-share')
    runtime.add_slot('private', NOW)
    runtime.tick()
    root = tmp_path / 'local'
    with running(root, runtime) as (server, client):
        assert server.server_address[0] == '127.0.0.1'
        assert (root / 'owner.token').stat().st_mode & 0o777 == 0o600
        assert client.get('/owner.token').status_code == 404
        assert client.get('/inbox', headers={'Authorization': ''}).status_code == 401
        assert client.get('/sync').status_code == 401
        assert client.get('/inbox', headers={'Host': 'attacker.invalid'}).status_code == 403
        assert client.get('/inbox', headers={'Origin': 'https://attacker.invalid'}).status_code == 403
        response = client.get('/inbox')
        assert response.headers['cache-control'] == 'no-store'
        assert 'never-share' not in response.text and 'prepared' not in response.text
        cards = response.json()['cards']
        key, = [k for k, v in cards.items() if 'Edit captions' in v['title']]
        assert set(cards[key]) == {'title', 'due', 'urgent', 'expires'}
        assert client.post('/ack', json={'key': key, 'command': 'execute'}).status_code == 400
        assert client.post('/ack', json={'key': 'f' * 64}).status_code == 409
        assert client.post('/ack', content='{}').status_code == 400
        for _ in range(2):
            assert client.post('/ack', json={'key': key}).json() == {'status': 'read'}
        assert key not in client.get('/inbox').json()['cards']
        assert runtime.get_goal('edit')['status'] == 'open'
        assert [c['goal_id'] for c in runtime.inbox()] == ['private']
        assert json.loads((tmp_path / 'run/proactive.json').read_text())['count'] == 1
        assert server.owner not in capsys.readouterr().err


def test_sensitive_card_title_is_hidden(runtime, tmp_path):
    runtime.add_goal('sensitive', 'My medical diagnosis is asthma')
    runtime.add_slot('sensitive', NOW)
    runtime.tick()
    with running(tmp_path / 'local', runtime) as (_, client):
        titles = [card['title'] for card in client.get('/inbox').json()['cards'].values()]
    assert 'My medical diagnosis is asthma' not in titles
    assert 'Private item — review on desktop' in titles


def test_node_desktop_offline_restart_and_lost_response(runtime, tmp_path):
    root = tmp_path / 'node'
    credential = root / 'desktop.token'
    with running(root) as (node, client):
        assert client.get('/inbox').json()['heartbeat'] is None
        assert client.get('/sync').status_code == 401
        assert client.get('/inbox', headers={'Authorization': 'Bearer ' + node.desktop}).status_code == 401
        assert sync(runtime, node.origin, credential) == 1
        assert sync(runtime, node.origin, credential) == 0
        view = client.get('/inbox').json()
        key, = view['cards']
        assert view['heartbeat'] > 0
        assert client.post('/ack', json={'key': key}).json() == {'status': 'queued'}
        assert runtime.inbox() and client.get('/inbox').json()['heartbeat'] == view['heartbeat']
    # Simulate a disconnect between committing the acknowledgement and returning its result.
    box = Mailbox(root, clock=NOW.timestamp)
    lost = desktop_update(runtime, box.cursor())
    assert not runtime.inbox()
    with running(root) as (node, client):
        assert client.get('/inbox').json()['actions'][key] == 'queued'
        sync(runtime, node.origin, credential)
        assert client.get('/inbox').json()['actions'][key] == 'read'
        assert not client.get('/inbox').json()['cards']
        with pytest.raises(Conflict):
            box.apply(lost)
    assert len([row for row in runtime.store.ledger_entries() if row['kind'] == 'companion_read']) == 1


@pytest.mark.parametrize('change', ['snooze', 'stop', 'pause', 'privacy', 'observer'])
def test_queued_action_never_overrides_newer_state(change, runtime, tmp_path, monkeypatch):
    with running(tmp_path / 'node') as (node, client):
        box = node.mailbox
        box.apply(desktop_update(runtime, box.cursor()))
        key, = box.view()['cards']
        client.post('/ack', json={'key': key}).raise_for_status()
        card, = runtime.inbox()
        if change == 'snooze':
            runtime.snooze(card['id'], NOW + timedelta(minutes=3))
            runtime.tick(NOW + timedelta(minutes=4))
        elif change == 'stop':
            lifecycle.store().emergency_stop()
            assert client.get('/inbox').status_code == 403
            lifecycle.store().emergency_stop(False)
        elif change == 'pause':
            runtime.pause()
        elif change == 'privacy':
            runtime.activity('privacy')
        else:
            monkeypatch.setenv('AUTONOMY_MODE', 'Observer')
        box.apply(desktop_update(runtime, box.cursor()))
        view = box.view()
        assert view['actions'][key] in {'blocked', 'conflict'}
        if change in ('pause', 'privacy'):
            assert not view['cards']
        assert runtime.show(card['id'])['item']['status'] == 'ready'


def test_transport_and_credential_boundaries(tmp_path):
    assert origin('https://inbox.internal:9443') == 'https://inbox.internal:9443'
    for value in ('http://localhost', 'http://192.168.1.2', 'https://owner@host',
                  'https://host?secret', 'https://host/path', 'https://host#token', 'file:///inbox',
                  'https://..:443', 'https://-bad:443', 'https://bad-.example:443'):
        with pytest.raises(ValueError):
            origin(value)
    path = tmp_path / 'credential'
    token(path, create=True)
    link = tmp_path / 'symlink'
    link.symlink_to(path)
    with pytest.raises(PermissionError):
        token(link)
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        token(path)


@pytest.mark.skipif(os.getenv('JARVIS_TEST_COMPANION_BROWSER') != '1' or not shutil.which('chromium'),
                    reason='Opt in to isolated Chromium with JARVIS_TEST_COMPANION_BROWSER=1')
def test_mobile_offline_replay(runtime, tmp_path):
    """Use a disposable profile, real keyboard interaction and CDP network emulation."""
    from websockets.sync.client import connect

    profile = tmp_path / 'profile'
    env = {**os.environ, 'HOME': str(tmp_path), 'TMPDIR': str(tmp_path),
           'DBUS_SESSION_BUS_ADDRESS': 'disabled:', 'XDG_CONFIG_HOME': str(tmp_path / 'config'),
           'XDG_CACHE_HOME': str(tmp_path / 'cache'), 'XDG_DATA_HOME': str(tmp_path / 'data')}
    args = ['chromium', '--headless', '--disable-background-networking', '--disable-sync',
            '--disable-component-update', '--disable-default-apps', '--disable-gpu', '--no-first-run',
            '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
            '--remote-debugging-port=0', f'--user-data-dir={profile}', 'about:blank']
    with running(tmp_path / 'local', runtime) as (server, _), subprocess.Popen(
            args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as chrome:
        try:
            active = profile / 'DevToolsActivePort'
            for _ in range(100):
                if active.exists() or chrome.poll() is not None:
                    break
                time.sleep(.05)
            port = active.read_text().splitlines()[0]
            targets = httpx.get(f'http://127.0.0.1:{port}/json/list', trust_env=False).json()
            page = next(t for t in targets if t['type'] == 'page')
            with connect(page['webSocketDebuggerUrl'], proxy=None) as socket:
                def cdp(method, **params):
                    socket.send(json.dumps({'id':  1, 'method': method, 'params': params}))
                    while True:
                        reply = json.loads(socket.recv(timeout=4))
                        if reply.get('id') == 1:
                            return reply['result']

                def wait_for(expression):
                    for _ in range(80):
                        if cdp('Runtime.evaluate', expression=expression)['result'].get('value'):
                            return
                        time.sleep(.05)
                    pytest.fail(expression)

                def press(key, code):
                    for event in ('keyDown', 'keyUp'):
                        cdp('Input.dispatchKeyEvent', type=event, key=key, code=key, windowsVirtualKeyCode=code)

                cdp('Emulation.setDeviceMetricsOverride', width=360, height=740, deviceScaleFactor=1, mobile=True)
                cdp('Page.navigate', url=server.origin)
                wait_for('document.readyState === "complete" && !!document.querySelector("input")')
                tree = cdp('Accessibility.getFullAXTree')['nodes']
                assert any(n.get('name', {}).get('value') == 'Unlock inbox' for n in tree)
                press('Tab', 9)
                assert cdp('Runtime.evaluate', expression='document.activeElement.id')['result']['value'] == 'password'
                cdp('Input.insertText', text=server.owner)
                assert cdp('Runtime.evaluate', expression='document.querySelector("input").value')['result']['value'] == server.owner
                press('Tab', 9)
                assert cdp('Runtime.evaluate', expression='document.activeElement.textContent')['result']['value'] == 'Unlock inbox'
                press(' ', 32)
                wait_for('document.body.innerText.includes("Edit captions")')
                wait_for('document.documentElement.scrollWidth <= innerWidth')
                cdp('Network.enable')
                cdp('Network.emulateNetworkConditions', offline=True, latency=0, downloadThroughput=-1, uploadThroughput=-1)
                for _ in range(3):
                    press('Tab', 9)
                assert cdp('Runtime.evaluate', expression='document.activeElement.textContent')['result']['value'] == 'Mark read'
                press(' ', 32)
                wait_for('document.body.innerText.includes("Sync unavailable") && localStorage.length === 1')
                assert runtime.inbox()
                cdp('Network.emulateNetworkConditions', offline=False, latency=0, downloadThroughput=-1, uploadThroughput=-1)
                wait_for('document.body.innerText.includes("Marked read") && localStorage.length === 0')
                assert not runtime.inbox()
        finally:
            chrome.terminate()
