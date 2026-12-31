"""Run locally: python -m connectors.companion serve; open the printed address.
Use the owner token file as a password, never in a URL or command line.

Test a separate queue on this machine with `node --port 8766`, then run
`sync --origin http://127.0.0.1:8766 --token-file PATH` on the desktop.

Remote use requires an owner-provisioned private host with persistent storage,
verified zero additional cost, VPN-only HTTPS reverse proxy preserving Host,
a trusted certificate and no public ingress or request/header logging. Run
`node --origin https://PRIVATE_HOST` there. Securely copy only desktop.token
to the desktop (mode 0600), then use `sync --origin https://PRIVATE_HOST
--token-file PATH --watch`. This explicitly shares up to 50 ready titles,
urgency and due/expiry times. Stop sync to disconnect; delete both token
files on the stopped node and restart to revoke access and issue new tokens.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from control import guardian

from . import Ack, Conflict, Cursor, Mailbox, Update, desktop_update, private

ASSETS = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript'),
          '/style.css': ('style.css', 'text/css'), '/sw.js': ('sw.js', 'text/javascript'),
          '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
          '/icon.svg': ('icon.svg', 'image/svg+xml')}
MAX_BYTES = 192 * 1024


def token(path: Path, *, create=False) -> str:
    if create and not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(secrets.token_urlsafe(32) + '\n')
    private(path)
    value = path.read_text().strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', value):
        raise ValueError('Invalid companion credential')
    return value


def origin(value: str) -> str:
    parsed = urlsplit(value)
    labels = parsed.hostname.split('.') if parsed.hostname else []
    if (not parsed.hostname or parsed.username is not None or not value.isascii()
            or value != f'{parsed.scheme}://{parsed.netloc}' or parsed.port == 0
            or not re.fullmatch(r'[A-Za-z0-9.-]+(:[0-9]+)?', parsed.netloc)
            or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label) for label in labels)
            or not (parsed.scheme == 'https' or (parsed.scheme == 'http' and parsed.hostname == '127.0.0.1'))):
        raise ValueError('Use a private HTTPS origin or http://127.0.0.1:PORT for local testing')
    return value


class Handler(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        # Request paths, headers and payloads must never enter logs.
        pass

    def reply(self, status, data=None, mime='application/json'):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        server = self.server
        if (self.headers.get_all('Host') != [urlsplit(server.origin).netloc]
                or self.headers.get_all('Origin', [server.origin]) != [server.origin]):
            return self.reply(403)
        if self.command == 'GET' and self.path in ASSETS:
            name, mime = ASSETS[self.path]
            return self.reply(200, Path(__file__).with_name(name).read_bytes(), mime)
        if (self.command, self.path) not in {('GET', '/inbox'), ('POST', '/ack'), ('GET', '/sync'), ('POST', '/sync')}:
            return self.reply(404)
        expected = server.desktop if self.path == '/sync' else server.owner
        auth = self.headers.get('Authorization', '')
        if not expected or not auth.isascii() or not secrets.compare_digest(auth, 'Bearer ' + expected):
            return self.reply(401)
        try:
            body = b''
            if self.command == 'POST':
                length = int(self.headers.get('Content-Length', '0'))
                if (self.headers.get_content_type() != 'application/json' or 'Transfer-Encoding' in self.headers
                        or not 0 < length <= MAX_BYTES):
                    return self.reply(400)
                body = self.rfile.read(length)
                if len(body) != length:
                    return self.reply(400)
            with server.lock:
                result = server.api(self.path, body)
        except Conflict:
            return self.reply(409)
        except PermissionError:
            return self.reply(403)
        except ValueError:
            return self.reply(400)
        except (OSError, sqlite3.Error):
            return self.reply(503)
        self.reply(200, result)

    do_POST = do_GET


class Server(ThreadingHTTPServer):
    def __init__(self, root: Path, port=0, *, runtime=None, proxy=None, clock=time.time):
        if proxy and (not origin(proxy).startswith('https://') or runtime is not None):
            raise ValueError('Only an independent node accepts an HTTPS proxy')
        self.mailbox = Mailbox(root, clock=clock)
        self.owner = token(root / 'owner.token', create=True)
        self.desktop = token(root / 'desktop.token', create=True) if runtime is None else None
        if self.owner == self.desktop:
            raise ValueError('Owner and sync credentials must differ')
        self.runtime = runtime
        self.lock = Lock()
        super().__init__(('127.0.0.1', port), Handler)
        self.origin = proxy or f'http://127.0.0.1:{self.server_port}'

    def api(self, path: str, body: bytes) -> dict:
        guardian.check_action('memory_status', {})
        box = self.mailbox
        if path == '/sync':
            if not body:
                return box.cursor().model_dump()
            guardian.check_action('companion_sync', {})
            box.apply(Update.model_validate_json(body))
            return {'synced': True}
        if path == '/ack':
            ack = Ack.model_validate_json(body)
            box.queue(ack)
        if self.runtime is not None:
            box.apply(desktop_update(self.runtime, box.cursor()))
        view = box.view()
        if path == '/ack':
            return {'status': view['actions'][ack.key]}
        return view


def sync(runtime, address: str, credential: Path) -> int:
    """Only outbound, no proxies or redirects; HTTPSConnection verifies TLS by default."""
    target = urlsplit(origin(address))
    connection = http.client.HTTPSConnection if target.scheme == 'https' else http.client.HTTPConnection
    epoch = guardian.check_action('companion_sync', {'origin': address})
    headers = {'Authorization': 'Bearer ' + token(credential), 'Content-Type': 'application/json'}

    def exchange(method, data=None):
        client = connection(target.hostname, target.port, timeout=8)
        try:
            client.request(method, '/sync', body=data, headers=headers)
            response = client.getresponse()
            if response.status != 200:
                raise OSError(f'Node returned HTTP {response.status}')
            payload = response.read(MAX_BYTES + 1)
            if len(payload) > MAX_BYTES:
                raise ValueError('Oversized sync response')
            return payload
        finally:
            client.close()

    cursor = Cursor.model_validate_json(exchange('GET'))
    update = desktop_update(runtime, cursor)
    guardian.check_action('companion_sync', {'origin': address}, epoch=epoch)
    if json.loads(exchange('POST', update.model_dump_json().encode())) != {'synced': True}:
        raise ValueError('Missing receipt')
    return len(update.changed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    local = commands.add_parser('serve', help='Loopback-only desktop inbox')
    local.add_argument('--port', type=int, default=8765)
    node = commands.add_parser('node', help='Independent private queue, never opens desktop memory')
    node.add_argument('--port', type=int, default=8766)
    node.add_argument('--origin', type=origin, help='Private HTTPS reverse proxy origin; preserve Host')
    remote = commands.add_parser('sync', help='Authorize outbound inbox sync to a trusted node')
    remote.add_argument('--origin', type=origin, required=True)
    remote.add_argument('--token-file', type=Path, required=True)
    remote.add_argument('--watch', action='store_true', help='Sync every 30 seconds, back off on outages')
    args = parser.parse_args(argv)
    runtime = None
    if args.command != 'node':
        from memory.proactive import ProactiveRuntime
        runtime = ProactiveRuntime()
    if args.command == 'sync':
        delay = 5
        while True:
            try:
                count = sync(runtime, args.origin, args.token_file)
            except (OSError, http.client.HTTPException, ValueError, sqlite3.Error) as exc:
                # Parser errors can contain untrusted node payloads.
                print(f'Sync unavailable ({type(exc).__name__}); check access, TLS and node status.', file=sys.stderr)
                if not args.watch:
                    return 1
                time.sleep(delay)
                delay = min(300, delay * 2)
            else:
                if not args.watch:
                    print(f'Synced {count} new or changed summaries.')
                    return 0
                delay = 5
                time.sleep(30)
    root = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'jarvis/companion' / args.command
    with Server(root, args.port, runtime=runtime, proxy=getattr(args, 'origin', None)) as server:
        print(f'{server.origin} · owner password file: {root / "owner.token"}', flush=True)
        if server.desktop:
            print(f'Private desktop sync credential: {root / "desktop.token"}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
