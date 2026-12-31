"""Mode-0600 UNIX domain socket control plane for Omarchy 4 Quickshell & jarvisctl."""
import asyncio
import json
import logging
import os
import socket
import stat
import struct
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

log = logging.getLogger("jarvis.ipc")
_UCRED = struct.Struct("iII")  # Linux struct ucred: pid, uid, gid


def same_user_socket(peer: socket.socket) -> bool:
    """Authenticate the connected peer, not the socket pathname."""
    try:
        credentials = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _UCRED.size)
        _, uid, _ = _UCRED.unpack(credentials)
    except (AttributeError, OSError, TypeError, struct.error):
        return False
    return uid == os.getuid()


def same_user_peer(writer: asyncio.StreamWriter) -> bool:
    try:
        return same_user_socket(writer.get_extra_info("socket"))
    except (AttributeError, OSError, TypeError):
        return False


@contextmanager
def user_socket(path: Path, timeout: float) -> Iterator[socket.socket]:
    """Only hand the caller a connected, authenticated JARVIS socket."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(timeout)
        peer.connect(str(path))
        if not same_user_socket(peer):
            raise PermissionError("Cannot verify JARVIS socket peer")
        yield peer


async def open_user_connection(path: Path, **kwargs):
    reader, writer = await asyncio.open_unix_connection(str(path), **kwargs)
    if not same_user_peer(writer):
        writer.close()
        raise PermissionError("Cannot verify JARVIS socket peer")
    return reader, writer


def unlink_owned_socket(path: Path, identity) -> None:
    try:
        node = path.lstat()
        if identity == (node.st_dev, node.st_ino):
            path.unlink()
    except FileNotFoundError:
        pass


async def start_control_server(callback, path: Path, **kwargs):
    """Bind without asyncio's implicit unlink of an existing live socket."""
    def accept(reader, writer):
        if not same_user_peer(writer):
            writer.close()
            return
        return callback(reader, writer)

    if path.exists() or path.is_symlink():
        node = path.lstat()
        if not stat.S_ISSOCK(node.st_mode) or node.st_uid != os.getuid():
            raise PermissionError('Refusing to replace an unowned or non-socket control path')
        try:
            _, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path)), 1)
        except (ConnectionRefusedError, FileNotFoundError):
            try:
                current = path.lstat()
            except FileNotFoundError:
                pass
            else:
                if (current.st_dev, current.st_ino) != (node.st_dev, node.st_ino):
                    raise RuntimeError('Control socket changed during startup')
                path.unlink()
        else:
            writer.close()
            await writer.wait_closed()
            raise RuntimeError('JARVIS control server is already running')
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.bind(str(path))
        path.chmod(0o600)
        sock.listen(socket.SOMAXCONN)
        sock.setblocking(False)
        return await asyncio.start_unix_server(accept, sock=sock, **kwargs)
    except BaseException:
        sock.close()
        raise


def default_socket_path() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime_dir) / "jarvis.sock"


class JarvisIPCServer:
    """Mode-0600 UNIX domain socket control plane for Omarchy 4 Quickshell & jarvisctl."""

    def __init__(
        self,
        socket_path: Path | None = None,
        status_provider: Callable[[], dict[str, Any]] | None = None,
        toggle_mute_cb: Callable[[], bool] | None = None,
        interrupt_cb: Callable[[], None] | None = None,
        set_vision_mode_cb: Callable[[str], dict[str, Any]] | None = None,
        test_voice_cb: Callable[[], dict[str, Any]] | None = None,
        set_mute_cb: Callable[[bool], bool] | None = None,
    ):
        self.socket_path = Path(socket_path) if socket_path else default_socket_path()
        self.status_provider = status_provider or dict
        self.toggle_mute_cb = toggle_mute_cb or (lambda: False)
        self.interrupt_cb = interrupt_cb or (lambda: None)
        self.set_vision_mode_cb = set_vision_mode_cb or (lambda mode: {"vision_mode": mode})
        self.test_voice_cb = test_voice_cb
        self.set_mute_cb = set_mute_cb
        self._server: asyncio.AbstractServer | None = None
        self._owns_socket: tuple[int, int] | None = None
        self._subscribers: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        self._server = await start_control_server(
            self._handle_client, self.socket_path
        )
        node = self.socket_path.lstat()
        self._owns_socket = (node.st_dev, node.st_ino)
        os.chmod(self.socket_path, 0o600)
        log.info("Jarvis IPC Server listening on %s (mode 0600)", self.socket_path)

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        is_subscriber = False
        try:
            line = await reader.readline()
            if not line:
                return
            req = json.loads(line.decode("utf-8").strip())
            if not isinstance(req, dict):
                writer.write((json.dumps({"status": "error", "error": "Request must be an object"}) + "\n").encode("utf-8"))
                await writer.drain()
                return
            cmd = req.get("command")

            if cmd == "status":
                payload = {"status": "ok", **self.status_provider()}
                writer.write((json.dumps(payload) + "\n").encode("utf-8"))
                await writer.drain()
            elif cmd == "toggle_mute":
                muted = self.toggle_mute_cb()
                writer.write((json.dumps({"status": "ok", "muted": muted}) + "\n").encode("utf-8"))
                await writer.drain()
                self.broadcast_state({"muted": muted})
            elif cmd == "set_mute":
                requested = req.get("muted")
                if type(requested) is not bool:
                    payload = {"status": "error", "error": "muted must be a boolean"}
                elif self.set_mute_cb is None:
                    payload = {"status": "unavailable", "error": "Explicit mute control is unavailable"}
                else:
                    muted = self.set_mute_cb(requested)
                    payload = {"status": "ok", "muted": muted}
                    self.broadcast_state({"muted": muted})
                writer.write((json.dumps(payload) + "\n").encode("utf-8"))
                await writer.drain()
            elif cmd == "test_voice":
                payload = (self.test_voice_cb() if self.test_voice_cb is not None else
                           {'status': 'unavailable', 'error': 'Voice test is unavailable'})
                writer.write((json.dumps(payload) + '\n').encode('utf-8'))
                await writer.drain()
            elif cmd == "interrupt":
                self.interrupt_cb()
                writer.write((json.dumps({"status": "ok", "interrupted": True}) + "\n").encode("utf-8"))
                await writer.drain()
            elif cmd == "set_vision_mode":
                mode = req.get("mode", "off")
                res = self.set_vision_mode_cb(mode)
                writer.write((json.dumps({"status": "ok", **res}) + "\n").encode("utf-8"))
                await writer.drain()
                self.broadcast_state({"vision_mode": res.get("vision_mode", mode)})
            elif cmd == "get_vision_mode":
                status = self.status_provider()
                writer.write((json.dumps({"status": "ok", "vision_mode": status.get("vision_mode", "off")}) + "\n").encode("utf-8"))
                await writer.drain()
            elif cmd == "subscribe":
                is_subscriber = True
                self._subscribers.add(writer)
                init_payload = {"event": "state_change", **self.status_provider()}
                writer.write((json.dumps(init_payload) + "\n").encode("utf-8"))
                await writer.drain()
                # Hold stream open until client disconnects
                while True:
                    data = await reader.read(1024)
                    if not data:
                        break
            else:
                writer.write((json.dumps({"status": "error", "error": f"Unknown command: {cmd}"}) + "\n").encode("utf-8"))
                await writer.drain()
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            log.debug("Ignoring malformed or disconnected IPC client: %s", error)
        finally:
            if is_subscriber:
                self._subscribers.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except (OSError, RuntimeError) as error:
                log.debug("IPC client close failed: %s", error)

    def broadcast_state(self, state_payload: dict[str, Any]) -> None:
        msg = (json.dumps({"event": "state_change", **state_payload}) + "\n").encode("utf-8")
        stale = []
        for writer in list(self._subscribers):
            try:
                writer.write(msg)
            except (OSError, RuntimeError) as error:
                log.debug("IPC subscriber disconnected: %s", error)
                stale.append(writer)
        for writer in stale:
            self._subscribers.discard(writer)

    async def close(self) -> None:
        for writer in list(self._subscribers):
            try:
                writer.close()
            except (OSError, RuntimeError) as error:
                log.debug("IPC subscriber close failed: %s", error)
        self._subscribers.clear()
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if self._owns_socket:
            try:
                unlink_owned_socket(self.socket_path, self._owns_socket)
            except OSError:
                pass
            self._owns_socket = None
