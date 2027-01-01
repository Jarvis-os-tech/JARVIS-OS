"""Isolated browser, clipboard, screenshot, development and terminal capabilities."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import cap_files, cap_native
from .security import child_env
from .tools import Result

CAPABILITIES = frozenset({
    'browser.click', 'browser.open', 'browser.point', 'clipboard.clear', 'clipboard.types',
    'development.run', 'screenshot.capture', 'screenshot.clipboard', 'terminal.run',
})
READ_ONLY = frozenset({'clipboard.types', 'terminal.run'})
_URL = re.compile(r'^https://[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]{1,5})?/[^\s\\]*$')
_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')
_MONITOR = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')


def _https(url):
    if not isinstance(url, str) or not _URL.fullmatch(url):
        raise ValueError('browser target must be an exact HTTPS URL')
    parsed = urlsplit(url)
    try:
        port = parsed.port
        host = parsed.hostname
    except ValueError:
        raise ValueError('invalid public HTTPS destination') from None
    if parsed.username or parsed.password or not host or host.startswith('.') or host.endswith('.') or '..' in host or port not in (None, 443):
        raise ValueError('invalid public HTTPS destination')
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not ip.is_global:
            raise ValueError('private or non-public browser destinations are not allowed')
    return parsed


def _public_address(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return next((entry for entry in addresses if ipaddress.ip_address(entry[4][0]).is_global), None)


def _copy_bytes(argv, payload):
    env = child_env()
    try:
        result = subprocess.run(argv, input=payload, capture_output=True, env=env, timeout=6, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f'{argv[0]} failed: {exc}') from None
    if result.returncode:
        raise ValueError(f'{argv[0]} exited {result.returncode}')


class _ProxyHandler(BaseHTTPRequestHandler):
    def do_CONNECT(self):
        host, sep, port = self.path.rpartition(':')
        if not sep or host.lower().rstrip('.') not in self.server.hosts or port != '443':
            self.send_error(403)
            return
        upstream = None
        established = False
        try:
            entry = _public_address(host)
            if entry is None:
                raise OSError('host did not resolve to a public address')
            family, socktype, proto, _canon, address = entry
            upstream = socket.socket(family, socktype, proto)
            upstream.settimeout(5)
            upstream.connect(address)
            self.send_response(200, 'Connection Established')
            self.end_headers()
            established = True
            self.connection.setblocking(False)
            upstream.setblocking(False)
            import select
            deadline = time.monotonic() + 12
            peers = {self.connection: upstream, upstream: self.connection}
            pending = {self.connection: bytearray(), upstream: bytearray()}
            closed_read = set()
            while time.monotonic() < deadline:
                rlist = [s for s in peers if s not in closed_read and len(pending[peers[s]]) < 262144]
                wlist = [s for s, buf in pending.items() if buf]
                if not rlist and not wlist:
                    return
                timeout = max(0.0, min(1.0, deadline - time.monotonic()))
                readable, writable, _ = select.select(rlist, wlist, [], timeout)
                for sock in writable:
                    buf = pending[sock]
                    try:
                        sent = sock.send(buf)
                    except BlockingIOError:
                        continue
                    if sent <= 0:
                        return
                    del buf[:sent]
                for sock in readable:
                    try:
                        data = sock.recv(65536)
                    except BlockingIOError:
                        continue
                    if not data:
                        closed_read.add(sock)
                        continue
                    pending[peers[sock]].extend(data)
                if len(closed_read) == len(peers) and not any(pending.values()):
                    return
        except (OSError, ValueError):
            if not established and not self.wfile.closed:
                self.send_error(502)
        finally:
            if upstream:
                upstream.close()

    def log_message(self, *_args):
        pass


def _driver_call(port, method, path, payload=None, timeout=5):
    from urllib.error import URLError
    from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

    class _NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    data = None if payload is None else json.dumps(payload).encode()
    request = Request(f'http://127.0.0.1:{port}{path}', data=data, method=method,
                      headers={'Content-Type': 'application/json'})
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            value = json.loads(response.read(1024 * 1024))
    except (OSError, URLError, json.JSONDecodeError) as exc:
        raise ValueError(f'isolated Chromium driver failed: {exc}') from None
    result = value.get('value') if isinstance(value, dict) else None
    if isinstance(result, dict) and result.get('error'):
        raise ValueError('isolated Chromium driver rejected the request')
    return result

class _BrowserCancelled(ValueError):
    pass


def _check_browser_cancelled():
    from . import lifecycle

    cancelled = lifecycle.workflow_cancelled.get()
    if cancelled is not None and cancelled():
        raise _BrowserCancelled('cancelled')


def _browser_call(port, method, path, payload=None, timeout=5):
    _check_browser_cancelled()
    result = _driver_call(port, method, path, payload, timeout)
    _check_browser_cancelled()
    return result


def _browser(executor, capability, target, params):
    _check_browser_cancelled()
    source = _https(target)
    action = {'kind': 'open'}
    hosts = {source.hostname.lower().rstrip('.')}
    if capability == 'browser.click':
        destination = params.get('destination')
        selector = params.get('selector')
        dest = _https(destination)
        if not isinstance(selector, str) or not selector.strip() or len(selector) > 512:
            raise ValueError('destination and a non-empty selector are required')
        action = {'kind': 'click', 'selector': selector, 'destination': destination}
        hosts.add(dest.hostname.lower().rstrip('.'))
    elif capability == 'browser.point':
        destination = params.get('destination')
        dest = _https(destination)
        x, y = params.get('x'), params.get('y')
        if type(x) is not int or type(y) is not int or not 0 <= x <= 1279 or not 0 <= y <= 799:
            raise ValueError('destination and 1280x800 coordinates are required')
        action = {'kind': 'point', 'x': x, 'y': y, 'destination': destination}
        hosts.add(dest.hostname.lower().rstrip('.'))
    handler = type('BoundProxyHandler', (_ProxyHandler,), {'hosts': frozenset(hosts)})
    proxy = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    proxy.hosts = frozenset(hosts)
    proxy.daemon_threads = True
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    driver = None
    profile = tempfile.TemporaryDirectory(prefix='jarvis-browser-')
    try:
        driver_bin = shutil.which('chromedriver')
        chrome_bin = shutil.which('chromium') or shutil.which('google-chrome-stable') or shutil.which('google-chrome')
        if not driver_bin or not chrome_bin:
            raise ValueError('chromium and chromedriver must be installed')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        env = child_env()
        env.update(CHROME_BIN=chrome_bin)
        _check_browser_cancelled()
        driver = subprocess.Popen([driver_bin, f'--port={port}'], env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and driver.poll() is None:
            _check_browser_cancelled()
            try:
                status = _browser_call(port, 'GET', '/status', timeout=.2)
                if status.get('ready') is True:
                    break
            except _BrowserCancelled:
                raise
            except ValueError:
                time.sleep(.05)
        else:
            raise ValueError('chromedriver did not start')
        options = {'args': ['--headless=new', '--no-first-run', '--disable-extensions',
                            '--disable-sync', '--disable-background-networking', '--disable-quic',
                            '--window-size=1280,800', '--proxy-bypass-list=<-loopback>',
                            f'--proxy-server=http://127.0.0.1:{proxy.server_port}',
                            f'--user-data-dir={profile.name}'],
                   'binary': chrome_bin}
        session = _browser_call(port, 'POST', '/session',
                                {'capabilities': {'alwaysMatch': {'browserName': 'chrome',
                                 'goog:chromeOptions': options}}}, timeout=12)
        sid = session.get('sessionId')
        if not isinstance(sid, str):
            raise TypeError('chromedriver did not create an isolated session')
        base = f'/session/{sid}'
        try:
            _browser_call(port, 'POST', base + '/timeouts', {'pageLoad': 10000, 'implicit': 0})
            _browser_call(port, 'POST', base + '/url', {'url': target}, timeout=12)
            current = _browser_call(port, 'GET', base + '/url')
            if current != target:
                raise ValueError('browser did not remain at the exact requested URL')
            if action['kind'] == 'click':
                count = _browser_call(port, 'POST', base + '/execute/sync',
                                      {'script': 'return document.querySelectorAll(arguments[0]).length', 'args': [action['selector']]})
                if count != 1:
                    raise ValueError('selector must identify exactly one element')
                found = _browser_call(port, 'POST', base + '/element', {'using': 'css selector', 'value': action['selector']})
                element = found.get('element-6066-11e4-a52e-4f735466cecf')
                if not element:
                    raise ValueError('selector did not identify an element')
                _browser_call(port, 'POST', base + f'/element/{element}/click', {})
            elif action['kind'] == 'point':
                _browser_call(port, 'POST', base + '/actions', {'actions': [{'type': 'pointer',
                    'id': 'jarvis', 'parameters': {'pointerType': 'mouse'}, 'actions': [
                    {'type': 'pointerMove', 'x': action['x'], 'y': action['y'], 'origin': 'viewport'},
                    {'type': 'pointerDown', 'button': 0}, {'type': 'pointerUp', 'button': 0}]}]})
            if action['kind'] != 'open':
                destination = action['destination']
                end = time.monotonic() + 5
                while time.monotonic() < end:
                    _check_browser_cancelled()
                    current = _browser_call(port, 'GET', base + '/url')
                    if current == destination:
                        break
                    time.sleep(.1)
                if current != destination:
                    raise ValueError('browser action did not reach its exact expected destination')
            title = _browser_call(port, 'GET', base + '/title') or ''
            return Result(True, json.dumps({'url': current, 'title': title, 'verified': True}, sort_keys=True))
        finally:
            try:
                _driver_call(port, 'DELETE', base, timeout=2)
            except ValueError:
                pass
    finally:
        if driver and driver.poll() is None:
            try:
                os.killpg(driver.pid, 15)
                driver.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(driver.pid, 9)
                    driver.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        profile.cleanup()
        proxy.shutdown()
        proxy.server_close()
        thread.join(timeout=1)


def _capture(target, name=None):
    state = Path(os.environ.get('XDG_STATE_HOME') or (Path.home() / '.local/state')) / 'jarvis' / 'screenshots'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = state.lstat()
    if not state.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('screenshot directory must be private and owned by the current user')
    path = state / (name + '.png' if name else 'clipboard.png')
    if path.is_symlink():
        raise ValueError('Refusing to write screenshot through a symlink')
    argv = ['grim']
    if target != 'local':
        if not _MONITOR.fullmatch(target):
            raise ValueError('invalid monitor name')
        argv += ['-o', target]
    argv += [str(path)]
    cap_native.run(argv, timeout=8, limit=1000)
    if not path.is_file() or path.stat().st_size < 8 or path.read_bytes()[:8] != b'\x89PNG\r\n\x1a\n':
        path.unlink(missing_ok=True)
        raise ValueError('screenshot PNG readback failed')
    return path


def _development(executor, target):
    if target not in ('build', 'test', 'debug'):
        raise ValueError('development target must be build, test, or debug')
    root = cap_files._root()
    command = ['bwrap', '--die-with-parent', '--new-session', '--unshare-all',
               '--ro-bind', '/usr', '/usr', '--symlink', 'usr/bin', '/bin',
               '--symlink', 'usr/bin', '/sbin', '--symlink', 'usr/lib', '/lib',
               '--symlink', 'usr/lib', '/lib64', '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp',
               '--bind', str(root), str(root), '--chdir', str(root), '--clearenv',
               '--setenv', 'PATH', '/usr/bin:/bin', '--setenv', 'HOME', '/tmp/home',
               '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'TMPDIR', '/tmp', '--', 'make', target]
    result = executor._shell(command, timeout=120, limit=4000)
    if not result.ok:
        raise ValueError(result.output or 'isolated development command failed')
    if not result.output.strip():
        raise ValueError('development command returned no verifiable transcript')
    return Result(True, json.dumps({'target': target, 'output': result.output, 'verified': True}))


def execute(executor, capability: str, target: str, params: dict) -> Result:
    try:
        if capability not in CAPABILITIES or not isinstance(params, dict):
            raise ValueError('unsupported capability or invalid parameters')
        if capability.startswith('browser.'):
            return _browser(executor, capability, target, params)
        if capability == 'clipboard.types':
            if target != 'local': raise ValueError('clipboard target must be local')
            value = cap_native.run(['wl-paste', '--list-types'])
            return Result(True, json.dumps({'types': value.splitlines(), 'verified': True}))
        if capability == 'clipboard.clear':
            if target != 'local': raise ValueError('clipboard target must be local')
            cap_native.run(['wl-copy', '--clear'])
            if cap_native.run(['wl-paste', '--list-types']): raise ValueError('clipboard clear was not verified')
            return Result(True, json.dumps({'cleared': True, 'verified': True}))
        if capability == 'terminal.run':
            commands = {'uname': ['uname', '-a'], 'uptime': ['uptime'], 'df': ['df', '-h', '--', '/']}
            if target not in commands: raise ValueError('terminal command is not allowlisted')
            output = cap_native.run(commands[target])
            if not output:
                raise ValueError('terminal command returned no verifiable output')
            return Result(True, output)
        if capability == 'development.run':
            return _development(executor, target)
        if capability == 'screenshot.capture':
            if target != 'local' and not _MONITOR.fullmatch(target):
                raise ValueError('invalid monitor name')
            name = params.get('name')
            if not isinstance(name, str) or not _NAME.fullmatch(name):
                raise ValueError('screenshot name and local target are required')
            path = _capture(target, name)
            return Result(True, json.dumps({'path': str(path), 'bytes': path.stat().st_size, 'verified': True}))
        if capability == 'screenshot.clipboard':
            if target != 'local': raise ValueError('screenshot clipboard target must be local')
            path = _capture(target)
            try:
                _copy_bytes(['wl-copy', '--type', 'image/png'], path.read_bytes())
                if 'image/png' not in cap_native.run(['wl-paste', '--list-types']):
                    raise ValueError('screenshot clipboard MIME readback failed')
            finally:
                path.unlink(missing_ok=True)
            return Result(True, json.dumps({'mime': 'image/png', 'verified': True}))
        raise ValueError(f'unsupported capability: {capability}')
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        return Result(False, str(exc))


