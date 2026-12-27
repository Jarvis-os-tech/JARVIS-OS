"""Session-owned microphone AEC with direct, unfiltered speaker playback."""
import asyncio
import json
import logging
import subprocess
import uuid

from .playback import audio_environment, stop_process

log = logging.getLogger('voice_layer')
PIN_PROPS = {'node.dont-reconnect': True, 'node.dont-fallback': True, 'node.dont-move': True}


async def pactl(*args: str) -> str:
    process = await asyncio.create_subprocess_exec(
        'pactl', *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env=audio_environment())
    try:
        out, err = await asyncio.wait_for(process.communicate(), 5)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(f"pactl {args[0]} failed: {err.decode().strip()}")
    return out.decode().strip()


async def _pw_dump_graph() -> list[dict] | None:
    """Return PipeWire graph objects via pw-dump, or None when unavailable."""
    try:
        proc = await asyncio.create_subprocess_exec(
            'pw-dump', '-N', stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env=audio_environment())
    except OSError:
        return None
    try:
        result = await asyncio.wait_for(proc.communicate(), 2)
    except (TimeoutError, asyncio.CancelledError):
        await stop_process(proc)
        if not isinstance(getattr(proc, 'returncode', None), int):
            return None
        raise
    except OSError:
        return None
    if not isinstance(result, tuple) or len(result) != 2:
        return None
    out, _ = result
    if getattr(proc, 'returncode', None) != 0 or not isinstance(out, (bytes, bytearray)):
        return None
    try:
        data = json.loads(out.decode('utf-8'))
    except (UnicodeError, ValueError):
        return None
    return data if isinstance(data, list) else None


def _aec_links_active(graph: list[dict], source_node: str, sink_node: str, aec_name: str) -> bool | None:
    """Check whether both mic->capture and sink->reference AEC links are active.

    Returns True when verified, False when PipeWire graph exists but links are not
    active yet, or None when the graph doesn't expose those node names (e.g. aliases).
    """
    nodes_by_name: dict[str, int] = {}
    links: set[tuple[int, int]] = set()
    for obj in graph:
        if not isinstance(obj, dict):
            continue
        otype = obj.get('type')
        info = obj.get('info') or {}
        if otype == 'PipeWire:Interface:Node':
            name = (info.get('props') or {}).get('node.name')
            if isinstance(name, str):
                nodes_by_name[name] = obj['id']
        elif otype == 'PipeWire:Interface:Link' and info.get('state') in ('active', 'paused'):
            out_id = info.get('output-node-id')
            in_id = info.get('input-node-id')
            if isinstance(out_id, int) and isinstance(in_id, int):
                links.add((out_id, in_id))
    mic_id = nodes_by_name.get(source_node)
    sink_id = nodes_by_name.get(sink_node)
    cap_id = nodes_by_name.get(f'{aec_name}_capture')
    ref_id = nodes_by_name.get(f'{aec_name}_reference')
    if None in (mic_id, sink_id, cap_id, ref_id):
        return None if (mic_id is None or sink_id is None) else False
    return (mic_id, cap_id) in links and (sink_id, ref_id) in links


def monitor_properties(source: str, sink: str, name: str) -> dict:
    return {
        'monitor.mode': True,
        'audio.rate': 48000,
        'audio.channels': 1,
        'audio.position': ['MONO'],
        'aec.args': {
            'webrtc.noise_suppression': True,
            'webrtc.gain_control': False,
            'webrtc.high_pass_filter': True,
        },
        'capture.props': {**PIN_PROPS, 'target.object': source, 'node.name': f'{name}_capture'},
        'source.props': {
            'node.name': name,
            'node.description': 'JARVIS echo-cancelled microphone',
            'priority.session': 0,
        },
        'sink.props': {**PIN_PROPS, 'target.object': sink, 'node.name': f'{name}_reference'},
    }


class MonitorEchoCancellation:
    """Own a native PipeWire WebRTC AEC module without modifying system defaults."""

    def __init__(self):
        self.name = f'jarvis_aec_{uuid.uuid4().hex[:8]}'
        self.source = self.name
        self.sink = ''
        self.microphone = ''
        self._follow_default_source = False
        self._follow_default_sink = False
        self._physical_muted = None
        self.process: asyncio.subprocess.Process | None = None
        self.active = False
        self.links_verified = False

    async def start(self, microphone: str | None = None, speaker: str | None = None) -> bool:
        try:
            self._follow_default_source = not microphone
            self._follow_default_sink = not speaker
            source = str(microphone) if microphone else await pactl('get-default-source')
            sink = str(speaker) if speaker else await pactl('get-default-sink')
            self.sink = sink
            self.microphone = source
            if source.endswith('.monitor'):
                raise RuntimeError('Echo cancellation requires a microphone, not a monitor source')

            self.process = await asyncio.create_subprocess_exec(
                'pw-cli', stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL, env=audio_environment())

            stdin = self.process.stdin
            assert stdin is not None
            command = 'load-module libpipewire-module-echo-cancel ' + json.dumps(
                monitor_properties(source, sink, self.source)) + '\n'
            stdin.write(command.encode())
            await stdin.drain()

            source_ready = False
            for _ in range(40):  # Wait up to 2 seconds
                if self.process.returncode is not None:
                    raise RuntimeError(f'PipeWire echo cancel exited with code {self.process.returncode}')
                if not source_ready:
                    available = await pactl('list', 'short', 'sources')
                    source_ready = any(line.split()[1:2] == [self.source] for line in available.splitlines())
                if source_ready:
                    graph = await _pw_dump_graph()
                    link_state = _aec_links_active(graph, source, sink, self.source) if graph else None
                    if link_state is False:
                        await asyncio.sleep(0.05)
                        continue
                    self.links_verified = bool(link_state)
                    # A new private AEC node can inherit an unrelated restored
                    # mute. Initialize it from its actual physical microphone
                    # initially; later physical mute transitions are mirrored.
                    sources = json.loads(await pactl('--format=json', 'list', 'sources'))
                    physical = next((item for item in sources if item.get('name') == source), None)
                    if physical is not None and type(physical.get('mute')) is bool:
                        await pactl('set-source-mute', self.source, '1' if physical['mute'] else '0')
                        self._physical_muted = physical['mute']
                    self.active = True
                    try:
                        await pactl('set-source-volume', self.source, '100%')
                    except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as error:
                        log.debug('Could not set AEC source volume: %s', error)
                    log.info('PipeWire Monitor AEC active: mic=%s target=%s speaker=%s (links_verified=%s)',
                             source, self.source, self.sink, self.links_verified)
                    return True
                await asyncio.sleep(0.05)
            log.warning('Timed out waiting for PipeWire AEC virtual source/links')
            await self.close()
            return False
        except (OSError, RuntimeError, TimeoutError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            log.warning('Unable to start PipeWire AEC: %s (falling back to direct microphone)', exc)
            await self.close()
            return False

    async def check_health(self) -> bool:
        """Return False if the AEC module died or default audio devices changed."""
        if not self.active:
            return True
        if self.process is None or self.process.returncode is not None:
            return False
        try:
            if self._follow_default_source:
                current_src = await pactl('get-default-source')
                if current_src and current_src != self.microphone and not current_src.endswith('.monitor'):
                    log.info('Default microphone changed (%s -> %s); restarting AEC', self.microphone, current_src)
                    return False
            if self._follow_default_sink:
                current_sink = await pactl('get-default-sink')
                if current_sink and current_sink != self.sink:
                    log.info('Default speaker changed (%s -> %s); restarting AEC', self.sink, current_sink)
                    return False
        except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError):
            return False
        return True

    async def sync_microphone_mute(self):
        """Mirror physical mute transitions, leaving independent AEC mutes intact."""
        if not self.active or not self.microphone:
            return
        try:
            sources = json.loads(await pactl('--format=json', 'list', 'sources'))
            if not isinstance(sources, list) or any(not isinstance(item, dict) for item in sources):
                return
            physical = [item for item in sources if item.get('name') == self.microphone]
            owned = [item for item in sources if item.get('name') == self.source]
            if len(physical) != 1 or len(owned) != 1 or type(physical[0].get('mute')) is not bool:
                return
            muted = physical[0]['mute']
            if muted is self._physical_muted:
                return
            if self._physical_muted is not None:
                await pactl('set-source-mute', self.source, '1' if muted else '0')
            self._physical_muted = muted
        except (OSError, RuntimeError, ValueError, TypeError, TimeoutError):
            log.warning('Could not synchronize the private microphone mute', exc_info=True)

    async def close(self):
        self.active = False
        self.links_verified = False
        self.microphone = ''
        self._physical_muted = None
        process, self.process = self.process, None
        if process is not None:
            await stop_process(process)


EchoCancellation = MonitorEchoCancellation
