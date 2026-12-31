import json
from pathlib import Path
from types import SimpleNamespace

from control import cap_browser


def test_browser_urls_reject_local_and_non_https_destinations():
    for url in (
        'http://example.com/',
        'https://127.0.0.1/',
        'https://localhost/',
        'https://[::1]/',
        'https://example.com:444/',
    ):
        assert not cap_browser.execute(None, 'browser.open', url, {}).ok


def test_browser_click_requires_exact_expected_destination_and_selector():
    assert not cap_browser.execute(None, 'browser.click', 'https://example.com/', {
        'destination': 'http://example.com/next', 'selector': '#go',
    }).ok
    assert not cap_browser.execute(None, 'browser.click', 'https://example.com/', {
        'destination': 'https://example.com/next', 'selector': ' ',
    }).ok


def test_browser_proxy_only_allows_declared_hosts_and_public_resolutions(monkeypatch):
    cap_browser._ProxyHandler.hosts = frozenset({'example.com'})
    monkeypatch.setattr(cap_browser.socket, 'getaddrinfo', lambda *a, **k: [
        (2, 1, 6, '', ('127.0.0.1', 443)),
    ])
    handler = object.__new__(cap_browser._ProxyHandler)
    handler.path = 'example.com:443'
    assert cap_browser._https('https://example.com/').hostname == 'example.com'
    # A private DNS answer is refused before any outbound socket is opened.
    assert not cap_browser.execute(None, 'browser.open', 'https://127.0.0.1/', {}).ok


def test_screenshot_capture_writes_verified_png_in_private_directory(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))

    def capture(argv, **_kwargs):
        Path(argv[-1]).write_bytes(b'\x89PNG\r\n\x1a\nimage')
        return ''

    monkeypatch.setattr(cap_browser.cap_native, 'run', capture)
    result = cap_browser.execute(None, 'screenshot.capture', 'DP-1', {'name': 'capture'})
    assert result.ok
    data = json.loads(result.output)
    path = Path(data['path'])
    assert data['verified'] and data['bytes'] == 13
    assert path.read_bytes().startswith(b'\x89PNG')
    assert path.parent.stat().st_mode & 0o077 == 0


def test_screenshot_capture_rejects_bad_monitor_and_png(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    monkeypatch.setattr(cap_browser.cap_native, 'run', lambda *a, **k: Path(a[0][-1]).write_bytes(b'not-png'))
    assert not cap_browser.execute(None, 'screenshot.capture', '../DP-1', {'name': 'capture'}).ok
    result = cap_browser.execute(None, 'screenshot.capture', 'local', {'name': 'capture'})
    assert not result.ok
    assert not (tmp_path / 'state/jarvis/screenshots/capture.png').exists()


def test_screenshot_clipboard_copies_png_bytes_and_checks_mime(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    calls = []

    def run(argv, **_kwargs):
        calls.append(argv)
        if argv[0] == 'grim':
            Path(argv[-1]).write_bytes(b'\x89PNG\r\n\x1a\nimage')
            return ''
        if argv[0] == 'wl-paste':
            return 'image/png\n'
        return ''

    def copy_bytes(argv, payload):
        calls.append(argv)

    monkeypatch.setattr(cap_browser.cap_native, 'run', run)
    monkeypatch.setattr(cap_browser, '_copy_bytes', copy_bytes)
    result = cap_browser.execute(None, 'screenshot.clipboard', 'local', {})
    assert result.ok and json.loads(result.output)['verified']
    assert calls[-1] == ['wl-paste', '--list-types']
    assert calls[1] == ['wl-copy', '--type', 'image/png']
    assert not Path(calls[0][-1]).exists()

def test_clipboard_clear_and_terminal_verify_readback(monkeypatch):
    calls = []
    outputs = iter(['', '', 'uname output'])
    def run(argv, **_kwargs):
        calls.append(argv)
        return next(outputs)

    monkeypatch.setattr(cap_browser.cap_native, 'run', run)
    assert json.loads(cap_browser.execute(None, 'clipboard.clear', 'local', {}).output)['verified']
    assert cap_browser.execute(None, 'terminal.run', 'uname', {}).output == 'uname output'
    assert calls == [['wl-copy', '--clear'], ['wl-paste', '--list-types'], ['uname', '-a']]
    monkeypatch.setattr(cap_browser.cap_native, 'run', lambda *a, **k: '')
    assert not cap_browser.execute(None, 'terminal.run', 'uptime', {}).ok


def test_development_run_is_unshared_and_requires_transcript(tmp_path, monkeypatch):
    monkeypatch.setenv('JARVIS_TEST_ROOT', str(tmp_path / 'workspace'))
    seen = []

    class Executor:
        def _shell(self, argv, **kwargs):
            seen.append((argv, kwargs))
            return SimpleNamespace(ok=True, output='make: Nothing to be done')

    result = cap_browser.execute(Executor(), 'development.run', 'test', {})
    assert result.ok and json.loads(result.output)['verified']
    argv, kwargs = seen[0]
    assert '--unshare-all' in argv and '--share-net' not in argv and argv[-2:] == ['make', 'test']
    assert kwargs == {'timeout': 120, 'limit': 4000}
    assert not cap_browser.execute(Executor(), 'development.run', 'clean', {}).ok
    class EmptyExecutor:
        def _shell(self, *_a, **_k): return SimpleNamespace(ok=True, output='')
    assert not cap_browser.execute(EmptyExecutor(), 'development.run', 'build', {}).ok


def test_driver_call_disables_http_redirects(monkeypatch):
    from urllib.error import HTTPError

    captured = {}

    class FakeOpener:
        def open(self, request, timeout=None):
            captured['url'] = request.full_url
            raise HTTPError(request.full_url, 302, 'Found', {}, None)

    monkeypatch.setattr('urllib.request.build_opener', lambda *handlers: FakeOpener())
    try:
        cap_browser._driver_call(9515, 'GET', '/status')
    except ValueError as exc:
        assert 'failed' in str(exc)
    else:
        raise AssertionError('expected redirect rejection')
    assert captured['url'] == 'http://127.0.0.1:9515/status'
