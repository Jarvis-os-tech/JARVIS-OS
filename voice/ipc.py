"""Protected Unix domain socket for status queries and control commands."""
import asyncio
import json
import logging
import os
import re
import stat
import tempfile
import time
from collections.abc import Callable
from inspect import isawaitable
from pathlib import Path
from typing import Any

from kernel.ipc import start_control_server, unlink_owned_socket

from .config import SOCKET_PATH

log = logging.getLogger('jarvis.ipc')

SPEAK_SOCKET_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "jarvis-voice-speak.sock"


def read_voice_state(path: Path) -> dict | None:
    """Only a missing file permits first-start microphone policy."""
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(state, dict):
        return {}
    for key in ('muted', 'standby', 'local_wake'):
        if key in state and not isinstance(state[key], bool):
            return {}
    for key in ('mode', 'voice_mode', 'mute_provenance'):
        if key in state and not isinstance(state[key], str):
            return {}
    return state


async def _call(callback, *args):
    result = callback(*args)
    return await result if isawaitable(result) else result


class ControlServer:
    def __init__(
        self,
        socket_path: Path | None = None,
        status_provider: Callable[[], dict[str, Any]] = dict,
        toggle_mute_cb: Callable | None = None,
        set_mute_cb: Callable | None = None,
        interrupt_cb: Callable | None = None,
        standby_cb: Callable | None = None,
        standby_toggle_cb: Callable | None = None,
        confirm_cb: Callable | None = None,
        cancel_cb: Callable | None = None,
        send_text_cb: Callable | None = None,
        wake_cb: Callable | None = None,
        get_vision_mode_cb: Callable | None = None,
        set_vision_mode_cb: Callable | None = None,
        tools_provider: Callable | None = None,
        tool_call_cb: Callable | None = None,
        speak_cb: Callable | None = None,
        approval_cb: Callable | None = None,
        send_input_cb: Callable | None = None,
        dictation_cb: Callable | None = None,
        guest_mode_cb: Callable | None = None,
        emergency_stop_cb: Callable | None = None,
        set_control_mode_cb: Callable | None = None,
        voice_mode_cb: Callable | None = None,
    ):
        self.socket_path = Path(socket_path) if socket_path else SOCKET_PATH
        self.status_provider = status_provider
        self.toggle_mute_cb = toggle_mute_cb
        self.set_mute_cb = set_mute_cb
        self.interrupt_cb = interrupt_cb
        self.standby_cb = standby_cb
        self.standby_toggle_cb = standby_toggle_cb
        self.confirm_cb = confirm_cb
        self.approval_cb = approval_cb
        self.cancel_cb = cancel_cb
        self.send_text_cb = send_text_cb
        self.send_input_cb = send_input_cb
        self.wake_cb = wake_cb
        self.get_vision_mode_cb = get_vision_mode_cb
        self.set_vision_mode_cb = set_vision_mode_cb
        self.tools_provider = tools_provider
        self.emergency_stop_cb = emergency_stop_cb
        self.set_control_mode_cb = set_control_mode_cb
        self.voice_mode_cb = voice_mode_cb
        self.tool_call_cb = tool_call_cb
        self.speak_cb = speak_cb
        self.dictation_cb = dictation_cb
        self.guest_mode_cb = guest_mode_cb
        self._server = None
        self._speak_server = None
        self._owns_speak_socket = False
        self._owns_socket = False
        self._legacy_symlink: Path | None = None
        self._legacy_identity = None
        self._subscribers: set[asyncio.StreamWriter] = set()
        self._closing = False

    async def start(self):
        self.socket_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        parent = self.socket_path.parent.lstat()
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o077:
            raise PermissionError('Voice runtime directory must be private and owned by this user')
        self._server = await start_control_server(
            self._handle_client, self.socket_path, limit=262144)
        self._closing = False
        node = self.socket_path.lstat()
        self._owns_socket = (node.st_dev, node.st_ino)
        self.socket_path.chmod(0o600)
        log.info('IPC listening on %s', self.socket_path)

        # Dedicated speak socket for OS alerts and external daemons
        try:
            self._speak_server = await start_control_server(
                self._handle_client, SPEAK_SOCKET_PATH, limit=262144
            )
            node = SPEAK_SOCKET_PATH.lstat()
            self._owns_speak_socket = (node.st_dev, node.st_ino)
            SPEAK_SOCKET_PATH.chmod(0o600)
            log.info('Speak socket listening on %s', SPEAK_SOCKET_PATH)
        except (OSError, RuntimeError, ValueError) as err:
            log.warning('Could not start speak server on %s: %s', SPEAK_SOCKET_PATH, err)

        legacy_sock = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "jarvis.sock"
        if self.socket_path == SOCKET_PATH and legacy_sock != self.socket_path:
            try:
                if not legacy_sock.exists() and not legacy_sock.is_symlink():
                    legacy_sock.symlink_to(self.socket_path)
                    self._legacy_symlink = legacy_sock
                    node = legacy_sock.lstat()
                    self._legacy_identity = (node.st_dev, node.st_ino)
                log.debug("Linked legacy socket %s -> %s", legacy_sock, self.socket_path)
            except OSError as err:
                log.debug("Could not create legacy jarvis.sock symlink: %s", err)

    async def close(self):
        self._closing = True
        for writer in tuple(self._subscribers):
            writer.transport.abort()
        self._subscribers.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if self._speak_server is not None:
            self._speak_server.close()
            await self._speak_server.wait_closed()
            self._speak_server = None
        if self._owns_speak_socket:
            try:
                unlink_owned_socket(SPEAK_SOCKET_PATH, self._owns_speak_socket)
            except OSError as error:
                log.debug('Could not remove owned speak socket: %s', error)
            self._owns_speak_socket = False
        if self._owns_socket:
            unlink_owned_socket(self.socket_path, self._owns_socket)
            self._owns_socket = False
        if getattr(self, '_legacy_symlink', None) and self._legacy_symlink.is_symlink():
            try:
                unlink_owned_socket(self._legacy_symlink, self._legacy_identity)
            except OSError as error:
                log.debug('Could not remove legacy socket symlink: %s', error)

    def broadcast_state(self, status: dict):
        """Persist redacted stable state and notify connected subscribers."""
        from .config import STATE_FILE
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        persisted_fields = ('state', 'muted', 'standby', 'local_wake', 'mode', 'voice_mode', 'mute_provenance')
        previous = read_voice_state(STATE_FILE) or {}
        stable = {key: previous[key] for key in persisted_fields if key in previous}
        stable.update({key: status[key] for key in persisted_fields if key in status})
        fd, temporary = tempfile.mkstemp(dir=STATE_FILE.parent)
        try:
            with os.fdopen(fd, 'w') as temp:
                os.fchmod(temp.fileno(), 0o600)
                json.dump({**stable, 'status_written_at': time.time()}, temp)
            os.replace(temporary, STATE_FILE)
        finally:
            Path(temporary).unlink(missing_ok=True)
        if not self._subscribers:
            return
        message = (json.dumps({'event': 'state_change', **status}) + '\n').encode()
        for writer in tuple(self._subscribers):
            try:
                # Disconnect slow readers rather than buffering without a bound.
                if writer.is_closing() or writer.transport.get_write_buffer_size() > 262144:
                    writer.transport.abort()
                    self._subscribers.discard(writer)
                    continue
                writer.write(message)
            except (OSError, RuntimeError):
                self._subscribers.discard(writer)
                writer.transport.abort()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            line = await asyncio.wait_for(reader.readline(), 5)
            if not line:
                return
            command = line.decode().strip()
            req = None
            if command.startswith('{'):
                try:
                    req = json.loads(command)
                except json.JSONDecodeError:
                    pass  # Let the normal dispatcher return its JSON error.
            if isinstance(req, dict) and (req.get('command') or req.get('action')) == 'subscribe':
                if self._closing:
                    return
                if self.status_provider is None:
                    writer.write(b'{"error": "Status unavailable"}\n')
                    await writer.drain()
                    return
                self._subscribers.add(writer)
                initial = {'event': 'state_change', **self.status_provider()}
                writer.write((json.dumps(initial) + '\n').encode())
                await writer.drain()
                while await reader.read(1024):
                    pass
                return
            response = self._dispatch(command)
            if asyncio.iscoroutine(response):
                response = await response
            writer.write(response.encode() if isinstance(response, str) else response)
            await writer.drain()
        except (OSError, TimeoutError, UnicodeError, ValueError, TypeError, AttributeError, RuntimeError) as e:
            log.warning('IPC client error: %s', e)
        finally:
            if writer in self._subscribers:
                writer.transport.abort()
            self._subscribers.discard(writer)
            writer.close()

    async def _control_result(self, callback) -> str:
        result = await _call(callback)
        return json.dumps({'result': result}) + '\n'

    async def _handle_json_command(self, req: dict) -> str:
        cmd = req.get('command') or req.get('action')
        if cmd == 'resolve_approval':
            request_id = req.get('id')
            approve = req.get('approve')
            if (not isinstance(request_id, str) or not re.fullmatch(r'[0-9a-f]{32}', request_id)
                    or type(approve) is not bool):
                return json.dumps({'ok': False, 'message': 'Invalid approval request'}) + '\n'
            if not self.approval_cb:
                return json.dumps({'ok': False, 'message': 'Approval unavailable'}) + '\n'
            return json.dumps(await self.approval_cb(request_id, approve)) + '\n'
        if cmd == 'tools':
            return json.dumps({'device': 'pc', 'tools': self.tools_provider() if self.tools_provider else []}) + '\n'
        if cmd == 'tool_call':
            if not self.tool_call_cb:
                return json.dumps({'error': 'Shared execution unavailable'}) + '\n'
            # Normalize client field names (tool/arguments) to executor expectations (name/args)
            normalized_req = dict(req)
            if 'tool' in normalized_req and 'name' not in normalized_req:
                normalized_req['name'] = normalized_req.pop('tool')
            if 'arguments' in normalized_req and 'args' not in normalized_req:
                normalized_req['args'] = normalized_req.pop('arguments')
            return json.dumps(await self.tool_call_cb(normalized_req)) + '\n'
        if cmd == 'get_vision_mode':
            if self.get_vision_mode_cb:
                mode = self.get_vision_mode_cb()
                if asyncio.iscoroutine(mode):
                    mode = await mode
            else:
                mode = self.status_provider().get('vision_mode', 'off')
            return json.dumps({'status': 'ok', 'vision_mode': mode}) + '\n'
        if cmd == 'set_vision_mode':
            mode = str(req.get('mode', 'off')).strip().lower()
            res = {}
            if self.set_vision_mode_cb:
                try:
                    res = self.set_vision_mode_cb(mode)
                    if asyncio.iscoroutine(res):
                        res = await res
                except (RuntimeError, ValueError) as error:
                    current = (self.get_vision_mode_cb() if self.get_vision_mode_cb
                               else self.status_provider().get('vision_mode', 'off'))
                    if asyncio.iscoroutine(current):
                        current = await current
                    return json.dumps({'status': 'error', 'message': str(error),
                                       'vision_mode': current}) + '\n'
            if not isinstance(res, dict):
                res = {'vision_mode': mode}
            self.broadcast_state({'vision_mode': res.get('vision_mode', mode)})
            return json.dumps({'status': 'ok', **res}) + '\n'
        if cmd == 'voice_mode':
            if not self.voice_mode_cb:
                return json.dumps({'status': 'error', 'message': 'voice mode control unavailable'}) + '\n'
            action = str(req.get('mode', 'status')).strip().lower()
            if action == 'status':
                return json.dumps({'status': 'ok', 'voice_mode': self.status_provider().get('voice_mode', 'normal')}) + '\n'
            try:
                result = await _call(self.voice_mode_cb, action)
            except (RuntimeError, ValueError) as error:
                return json.dumps({'status': 'error', 'message': str(error)}) + '\n'
            return json.dumps({'status': 'ok', **(result if isinstance(result, dict) else {'voice_mode': action})}) + '\n'
        if cmd == 'status':
            return json.dumps(self.status_provider()) + '\n'
        if cmd in ('toggle_mute', 'set_mute'):
            if cmd == 'toggle_mute':
                if not self.toggle_mute_cb:
                    return json.dumps({'error': 'toggle not available'}) + '\n'
                muted = await _call(self.toggle_mute_cb)
            else:
                requested = req.get('muted', True)
                if type(requested) is not bool:
                    return json.dumps({'error': 'muted must be a boolean'}) + '\n'
                if not self.set_mute_cb:
                    return json.dumps({'error': 'mute not available'}) + '\n'
                muted = await _call(self.set_mute_cb, requested)
            return json.dumps({'status': 'ok', 'muted': muted}) + '\n'
        if cmd == 'interrupt':
            if self.interrupt_cb:
                self.interrupt_cb()
            return json.dumps({'status': 'ok', 'interrupted': True}) + '\n'
        if cmd in ('standby', 'standby_toggle'):
            if cmd == 'standby_toggle' and self.status_provider().get('muted'):
                return await self._handle_json_command({'command': 'wake'})
            callback = self.standby_cb if cmd == 'standby' else self.standby_toggle_cb
            if not callback:
                return json.dumps({'error': 'standby not available'}) + '\n'
            try:
                result = await _call(callback)
            except (OSError, RuntimeError, ValueError) as error:
                return json.dumps({'status': 'error', 'error': str(error)}) + '\n'
            if isinstance(result, dict) and (
                    result.get('error') or result.get('status') == 'error' or result.get('ok') is False):
                return json.dumps(result) + '\n'
            if result is False:
                return json.dumps({'error': 'standby request rejected'}) + '\n'
            reply = {'status': 'standby_requested', 'standby': True}
            if isinstance(result, dict):
                reply.update(result)
            if not reply['standby'] and self.set_mute_cb:
                await _call(self.set_mute_cb, False)
            return json.dumps(reply) + '\n'
        if cmd in (
            'dictation', 'dictate', 'set_dictation_mode',
            'dictation_start', 'dictation_stop', 'dictation_toggle',
            'dictation_cancel', 'dictation_status',
        ):
            if cmd == 'set_dictation_mode':
                action = 'start' if req.get('enabled', True) else 'stop'
            elif cmd.startswith('dictation_'):
                action = cmd.split('_', 1)[1]
            else:
                action = str(req.get('action', 'toggle')).strip().lower() or 'toggle'
            action = {'on': 'start', 'off': 'stop'}.get(action, action)
            if action not in ('start', 'stop', 'toggle', 'cancel', 'status'):
                return json.dumps({'status': 'error', 'error': f'invalid dictation action: {action}'}) + '\n'
            if action == 'status' and not self.dictation_cb:
                info = self.status_provider().get('dictation', {'active': False})
                return json.dumps({'status': 'ok', **info}) + '\n'
            if not self.dictation_cb:
                return json.dumps({'error': 'dictation not available'}) + '\n'
            res = self.dictation_cb(action)
            if asyncio.iscoroutine(res):
                res = await res
            if not isinstance(res, dict):
                res = {'active': bool(res)}
            return json.dumps({'status': 'ok', **res}) + '\n'
        if cmd in ('control_mode', 'set_control_mode'):
            if 'mode' not in req:
                return json.dumps({'status': 'ok', 'control_mode': self.status_provider().get('control_mode', 'background')}) + '\n'
            from control.execution_policy import normalize_control_mode
            resolved = normalize_control_mode(req.get('mode'))
            if resolved is None:
                return json.dumps({'error': f"invalid control_mode: {req.get('mode')!r}"}) + '\n'
            if not self.set_control_mode_cb:
                return json.dumps({'error': 'control mode not available'}) + '\n'
            res = await _call(self.set_control_mode_cb, resolved)
            return json.dumps({'status': 'ok', **(res if isinstance(res, dict) else {'control_mode': resolved})}) + '\n'
        if cmd in ('emergency_stop', 'stop_now'):
            from control.execution_policy import OBSERVATION_STATE, STOP_CONTROLLER
            reason = str(req.get('reason') or 'socket_stop').strip()[:120] or 'socket_stop'
            epoch = STOP_CONTROLLER.trigger_stop(reason)
            OBSERVATION_STATE.invalidate()
            if self.interrupt_cb:
                await _call(self.interrupt_cb)
            if self.cancel_cb:
                await _call(self.cancel_cb)
            if self.emergency_stop_cb:
                await _call(self.emergency_stop_cb, reason)
            return json.dumps({'status': 'stopped', 'stopped': True, 'epoch': epoch, 'reason': reason}) + '\n'
        if cmd in ('guest_mode', 'speaker_focus'):
            if not self.guest_mode_cb:
                return json.dumps({'error': 'guest mode not available'}) + '\n'
            if 'enabled' in req:
                if type(req['enabled']) is not bool:
                    return json.dumps({'error': 'enabled must be a boolean'}) + '\n'
                res = await _call(self.guest_mode_cb, req['enabled'], bool(req.get('re_enroll', False)))
            else:
                action = str(req.get('action', 'toggle')).strip().lower()
                if action == 'status':
                    info = self.status_provider().get('speaker_focus', {'guest_mode': False})
                    return json.dumps({'status': 'ok', **info}) + '\n'
                enabled = None if action == 'toggle' else (True if action in ('on', 'enable', 'include') else False if action in ('off', 'disable', 'private') else None)
                if action not in ('toggle', 'on', 'off', 'enable', 'disable', 'include', 'private'):
                    return json.dumps({'error': f'invalid guest_mode action: {action}'}) + '\n'
                res = await _call(self.guest_mode_cb, enabled, bool(req.get('re_enroll', False)))
            return json.dumps({'status': 'ok', **(res if isinstance(res, dict) else {'guest_mode': bool(res)})}) + '\n'
        if cmd == 'wake':
            if not self.wake_cb:
                return json.dumps({'error': 'wake not available'}) + '\n'
            await _call(self.wake_cb)
            if self.set_mute_cb:
                await _call(self.set_mute_cb, False)
            return json.dumps({'status': 'awake', 'standby': False, 'muted': False}) + '\n'
        if cmd in ('send_input', 'submit_input', 'attach', 'send_file'):
            text = str(req.get('text', '')).strip()
            name = str(req.get('name', '')).strip()
            mime = str(req.get('mime', '')).strip()
            file_path = req.get('file_path') or req.get('path')
            raw_data = req.get('data') or req.get('file')

            file_bytes = b''
            import base64
            if isinstance(raw_data, str) and raw_data:
                try:
                    file_bytes = base64.b64decode(raw_data, validate=True)
                except ValueError:
                    file_bytes = raw_data.encode('utf-8')
            elif isinstance(raw_data, bytes):
                file_bytes = raw_data

            if not file_bytes and file_path:
                p = Path(file_path).expanduser().resolve()
                if p.exists():
                    name = name or p.name
                    if p.is_file() and p.stat().st_size <= 40 * 1024 * 1024:
                        try:
                            file_bytes = p.read_bytes()
                        except OSError as error:
                            log.debug('Could not read attached input file: %s', error)
                    elif p.is_dir() or not file_bytes:
                        name = str(p)

            if not text and not file_bytes and not name:
                return json.dumps({'error': 'empty input: text, file, or name is required'}) + '\n'

            if not self.send_input_cb and (file_bytes or name or not self.send_text_cb):
                err = 'multimodal input not available' if (file_bytes or name) else 'text input not available'
                return json.dumps({'status': 'error', 'error': err, 'queued': False}) + '\n'

            if self.wake_cb:
                self.wake_cb()

            item = {
                'text': text,
                'data': file_bytes,
                'mime': mime,
                'name': name
            }

            if self.send_input_cb:
                res = self.send_input_cb(item)
                if asyncio.iscoroutine(res):
                    asyncio.create_task(res)
            elif self.send_text_cb:
                res = self.send_text_cb(text)
                if asyncio.iscoroutine(res):
                    asyncio.create_task(res)

            return json.dumps({'status': 'ok', 'queued': True, 'text': text, 'name': name, 'bytes': len(file_bytes)}) + '\n'
        if cmd == 'speak' or ('text' in req and 'command' not in req):
            if not self.speak_cb:
                return json.dumps({'error': 'Speech announcement unavailable'}) + '\n'
            res = self.speak_cb(req)
            if asyncio.iscoroutine(res):
                res = await res
            if not isinstance(res, dict):
                res = {'status': 'ok', 'queued': True}
            return json.dumps(res) + '\n'
        return json.dumps({'error': f'unknown json command: {cmd}'}) + '\n'

    def _dispatch(self, command: str):
        if command.startswith('{'):
            try:
                req = json.loads(command)
            except json.JSONDecodeError as e:
                return json.dumps({'error': f'invalid json: {e}'}) + '\n'
            if not isinstance(req, dict):
                return json.dumps({'error': 'invalid json: request must be an object'}) + '\n'
            return self._handle_json_command(req)
        if command.startswith('mode '):
            _, _, action = command.partition(' ')
            return self._handle_json_command({'command': 'voice_mode', 'mode': action.strip() or 'status'})
        if command == 'mode':
            return self._handle_json_command({'command': 'voice_mode', 'mode': 'status'})
        if command in ('vision status', 'vision get'):
            mode = (self.get_vision_mode_cb() if self.get_vision_mode_cb
                    else self.status_provider().get('vision_mode', 'off'))
            return f'jarvis-vision: {mode}\n'
        if command.startswith('vision '):
            _, _, mode = command.partition(' ')
            clean = mode.strip().lower()
            if self.set_vision_mode_cb:
                res = self.set_vision_mode_cb(clean)
                if asyncio.iscoroutine(res):
                    return self._control_result(lambda: res)
                return json.dumps({'status': 'ok', 'vision_mode': clean}) + '\n'
            return json.dumps({'error': 'vision control not available'}) + '\n'
        if command == 'status --json':
            return json.dumps(self.status_provider()) + '\n'
        if command == 'status':
            status: dict[str, Any] = self.status_provider()
            state = status.get('state') or ('listening' if status.get('listening') else 'idle')
            model = status.get('model', 'unknown')
            mode = status.get('mode')
            voice_mode = status.get('voice_mode', 'normal')
            mode_tag = f', mode={mode}' if mode and mode != 'conversation' else ''
            issue = status.get('microphone', {}).get('issue')
            detail = f' — {issue}' if issue else ''
            return f'jarvis-voice: {state} (model={model}{mode_tag}, voice_mode={voice_mode}){detail}\n'
        if command in ('dictation', 'dictate', 'listen dictation', 'listen dictate') or command.startswith((
            'listen dictation ', 'listen dictate ', 'dictation ', 'dictate ',
        )):
            if command.startswith('listen '):
                _, _, rest = command.partition(' ')
            else:
                rest = command
            _, _, sub = rest.partition(' ')
            action = sub.strip().lower() or 'toggle'
            return self._handle_json_command({'command': 'dictation', 'action': action})
        if command in ('guest_mode', 'speaker_focus') or command.startswith(('guest_mode ', 'speaker_focus ')):
            _, _, arg = command.partition(' ')
            return self._handle_json_command({'command': 'guest_mode', 'action': arg.strip().lower() or 'toggle'})
        if command == 'standby toggle':
            return self._handle_json_command({'command': 'standby_toggle'})
        if command in ('standby', 'standby on', 'standby enter', 'listen standby'):
            return self._handle_json_command({'command': 'standby'})
        if command in ('wake', 'standby off', 'resume'):
            return self._handle_json_command({'command': 'wake'})
        if command == 'listen toggle':
            action = 'wake' if self.status_provider().get('standby') else 'toggle_mute'
            return self._handle_json_command({'command': action})
        if command in ('listen start', 'listen stop'):
            if command == 'listen start' and self.wake_cb:
                return self._handle_json_command({'command': 'wake'})
            return self._handle_json_command({'command': 'set_mute', 'muted': command == 'listen stop'})
        if command in ('control_mode', 'control-mode') or command.startswith(('control_mode ', 'control-mode ')):
            _, _, mode = command.partition(' ')
            req = {'command': 'control_mode'} if not mode.strip() else {'command': 'control_mode', 'mode': mode.strip()}
            return self._handle_json_command(req)
        if command in ('emergency_stop', 'emergency-stop', 'stop_now') or command.startswith(('emergency_stop ', 'emergency-stop ')):
            _, _, reason = command.partition(' ')
            return self._handle_json_command({'command': 'emergency_stop', 'reason': reason.strip() or 'socket_stop'})
        if command == 'listen cancel':
            if self.interrupt_cb:
                self.interrupt_cb()
                if self.cancel_cb:
                    return self._control_result(self.cancel_cb)
                return json.dumps({'cancelled': True}) + '\n'
            return json.dumps({'error': 'not available'}) + '\n'
        if command == 'listen confirm':
            if self.confirm_cb:
                return self._control_result(self.confirm_cb)
            return json.dumps({'error': 'confirmation not available'}) + '\n'
        if command.startswith(('speak ', 'announce ')):
            _, _, text = command.partition(' ')
            clean_text = text.strip()
            if not clean_text:
                return json.dumps({'error': 'empty text'}) + '\n'
            if self.speak_cb:
                res = self.speak_cb({'text': clean_text, 'priority': 'normal', 'source': 'ipc'})
                if asyncio.iscoroutine(res):
                    return self._control_result(lambda: res)
                return json.dumps(res if isinstance(res, dict) else {'status': 'ok'}) + '\n'
            return json.dumps({'error': 'speech unavailable'}) + '\n'
        if command.startswith(('send ', 'tell ', 'prompt ', 'say ')):
            _, _, text = command.partition(' ')
            text = text.strip()
            if not text:
                return json.dumps({'error': 'empty text'}) + '\n'
            if self.wake_cb:
                self.wake_cb()

            file_arg = None
            clean_text = text
            if '--file' in text or '-f' in text:
                import shlex
                try:
                    tokens = shlex.split(text)
                    remaining = []
                    idx = 0
                    while idx < len(tokens):
                        if tokens[idx] in ('--file', '-f') and idx + 1 < len(tokens):
                            file_arg = tokens[idx + 1]
                            idx += 2
                        else:
                            remaining.append(tokens[idx])
                            idx += 1
                    clean_text = ' '.join(remaining).strip()
                except ValueError as error:
                    log.debug('Could not parse file arguments: %s', error)

            if file_arg:
                if not self.send_input_cb:
                    return json.dumps({'error': 'multimodal input not available'}) + '\n'
                p = Path(file_arg).expanduser().resolve()
                p_bytes = b''
                p_name = p.name if p.exists() else file_arg
                if p.is_file() and p.stat().st_size <= 40 * 1024 * 1024:
                    try:
                        p_bytes = p.read_bytes()
                    except OSError as error:
                        log.debug('Could not read attached input path: %s', error)
                res = self.send_input_cb({'text': clean_text, 'data': p_bytes, 'mime': '', 'name': p_name})
                if asyncio.iscoroutine(res):
                    asyncio.create_task(res)
                return json.dumps({'status': 'sent', 'text': clean_text, 'file': file_arg}) + '\n'

            if self.send_text_cb:
                res = self.send_text_cb(clean_text)
                if asyncio.iscoroutine(res):
                    asyncio.create_task(res)
                return json.dumps({'status': 'sent', 'text': clean_text}) + '\n'
            return json.dumps({'error': 'text input not available'}) + '\n'
        return json.dumps({'error': f'unknown command: {command}'}) + '\n'
