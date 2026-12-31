"""Local network, Bluetooth, camera and microphone capabilities."""

from __future__ import annotations

import ipaddress
import json
import re

from .cap_native import run
from .tools import Result

_NETWORK = {
    "network.autoconnect", "network.connect", "network.diagnose", "network.disconnect",
    "network.dns", "network.firewall", "network.firewall_rule", "network.firewall_state",
    "network.inspect", "network.interfaces", "network.ip", "network.profiles",
    "network.routes", "network.scan", "network.set_dns", "network.signal",
    "network.state", "network.usage", "network.wifi",
}
_BT = {
    "bluetooth.connect", "bluetooth.connected", "bluetooth.disconnect", "bluetooth.inspect",
    "bluetooth.list", "bluetooth.pair", "bluetooth.scan",
}
_CAMERA = {"camera.inspect", "camera.list", "camera.set"}
_AUDIO = {"audio.devices", "audio.stream_mute", "audio.stream_volume"}
_MIC = {"microphone.gain", "microphone.mute"}
CAPABILITIES = frozenset(_NETWORK | _BT | _CAMERA | _AUDIO | _MIC)
READ_ONLY = frozenset({
    "network.diagnose", "network.dns", "network.firewall", "network.inspect",
    "network.interfaces", "network.ip", "network.profiles", "network.routes",
    "network.signal", "network.state", "network.usage", "bluetooth.connected",
    "bluetooth.inspect", "bluetooth.list", "camera.inspect", "camera.list", "audio.devices",
})

DEPENDENCIES = {
    'network.interfaces': ('ip',), 'network.diagnose': ('ip', 'nmcli'),
    'network.dns': ('nmcli',), 'network.firewall': ('ufw',), 'network.firewall_state': ('ufw',),
    'network.firewall_rule': ('ufw',),
}


def _verified(condition, operation):
    if not condition:
        return Result(False, f'{operation}: the requested state could not be verified; check before retrying')
    return Result(True, json.dumps({'operation': operation, 'verified': True}))


def _call(argv: list[str]) -> str:
    return run(argv, timeout=6, limit=16000)


def _json(argv: list[str]):
    return json.loads(_call(argv))


def _profile(target):
    if target.startswith('-') or not target.strip():
        raise ValueError('Profile name or UUID required')
    rows = _call(['nmcli', '-t', '--escape', 'no', '-f', 'UUID,NAME', 'connection', 'show'])
    matches = [uuid for uuid, _, name in (line.partition(':') for line in rows.splitlines())
               if target in (uuid, name) and re.fullmatch('[a-fA-F0-9-]{36}', uuid)]
    if len(matches) != 1:
        raise ValueError('Specify one unambiguous network profile by UUID')
    return matches[0]


def _dns() -> dict:
    rows = _call(['nmcli', '--escape', 'no', '-t', '-f', 'GENERAL.DEVICE,IP4.DNS,IP6.DNS', 'device', 'show'])
    servers = []
    interface = None
    for line in rows.splitlines():
        key, _, value = line.partition(':')
        if key == 'GENERAL.DEVICE':
            interface = value.strip()
        elif key.startswith(('IP4.DNS', 'IP6.DNS')) and value.strip():
            servers.append({'interface': interface, 'server': str(ipaddress.ip_address(value.strip()))})
    return {'servers': servers}


def _firewall(executor, capability, target, params):
    from .privileged import run_privileged_action
    if executor is None:
        return Result(False, 'Requires an authorized privileged executor')
    def ufw(*args):
        result = run_privileged_action(['/usr/bin/ufw', *args], reason=f'Check or apply {capability}',
                                       destructive=args[0] not in ('status', 'show'), timeout=60)
        if not result['ok']:
            raise ValueError(result['output'])
        return result['output']
    if capability == 'network.firewall':
        return Result(True, ufw('status', 'verbose'))
    if capability == 'network.firewall_state':
        ufw('--force', 'enable' if target == 'on' else 'disable')
        expected = 'active' if target == 'on' else 'inactive'
        return _verified(f'Status: {expected}' in ufw('status').splitlines(), capability)
    rule = (params['policy'], f"{params['port']}/{target}")
    ufw(*rule)
    return _verified('ufw ' + ' '.join(rule) in ufw('show', 'added').splitlines(), capability)


def _streams(kind):
    return json.loads(run(['pactl', '-f', 'json', 'list', kind], limit=1024000))


def execute(executor, capability: str, target: str, params: dict) -> Result:
    if capability not in CAPABILITIES:
        return Result(False, 'Unknown capability')
    try:
        if capability == "network.interfaces":
            data = _json(["ip", "-json", "link", "show"])
            return Result(True, json.dumps([{"name": x.get("ifname"), "state": x.get("operstate")} for x in data]))
        if capability == "network.usage":
            rows = []
            with open("/proc/net/dev", encoding="ascii") as source:
                for line in source.readlines()[2:]:
                    name, counters = line.split(":", 1)
                    values = counters.split()
                    rows.append({"interface": name.strip(), "rx_bytes": int(values[0]), "tx_bytes": int(values[8])})
            return Result(True, json.dumps(rows))
        if capability == "network.state":
            return Result(True, _call(["nmcli", "-t", "-f", "STATE,CONNECTIVITY,WIFI-HW,WIFI", "general", "status"]))
        if capability == "network.diagnose":
            return Result(True, json.dumps({"general": _call(["nmcli", "-t", "-f", "STATE,CONNECTIVITY", "general", "status"]),
                "devices": _call(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]),
                "routes": _json(["ip", "-json", "route", "show", "default"]), "dns": _dns()}))
        if capability == "network.dns":
            return Result(True, json.dumps(_dns()))
        if capability == "network.profiles":
            return Result(True, _call(["nmcli", "-t", "-f", "NAME,UUID,TYPE,AUTOCONNECT", "connection", "show"]))
        if capability in {'network.inspect', 'network.connect', 'network.disconnect',
                          'network.autoconnect', 'network.set_dns'}:
            address = str(ipaddress.IPv4Address(params['address'])) if capability == 'network.set_dns' else None
            uuid = _profile(target)
            if capability == 'network.inspect':
                return Result(True, _call(['nmcli', '-f', 'connection.id,connection.uuid,connection.type,connection.autoconnect,ipv4.method,ipv4.dns',
                                           'connection', 'show', 'uuid', uuid]))
            if capability in ('network.connect', 'network.disconnect'):
                enable = capability == 'network.connect'
                run(['nmcli', '--wait', '15', 'connection', 'up' if enable else 'down', 'uuid', uuid], timeout=18)
                active = _call(['nmcli', '-g', 'UUID', 'connection', 'show', '--active']).splitlines()
                return _verified((uuid in active) == enable, capability)
            field = 'ipv4.dns' if address else 'connection.autoconnect'
            value = address or ('yes' if params['state'] == 'on' else 'no')
            _call(['nmcli', 'connection', 'modify', 'uuid', uuid, field, value])
            return _verified(_call(['nmcli', '-g', field, 'connection', 'show', 'uuid', uuid]) == value, capability)
        if capability == "network.wifi":
            state = params["state"]
            radio = ['nmcli', '-t', '-f', 'WIFI', 'radio']
            if state == 'toggle':
                before = _call(radio)
                if before not in ('enabled', 'disabled'):
                    raise ValueError('Unknown Wi-Fi radio state')
                state = 'off' if before == 'enabled' else 'on'
            _call(['nmcli', 'radio', 'wifi', state])
            return _verified(_call(radio) == ('enabled' if state == 'on' else 'disabled'), capability)
        if capability == "network.signal":
            wifi_output = _call(['nmcli', '-t', '-f', 'IN-USE,SIGNAL', 'device', 'wifi', 'list', '--rescan', 'no'])
            return Result(True, json.dumps({'active_signal_percent': [int(x[2:]) for x in wifi_output.splitlines() if x.startswith('*:')]}))
        if capability == "network.scan":
            return Result(True, _call(["nmcli", "-t", "-f", "SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "yes"]))
        if capability == "network.ip":
            return Result(True, _call(["nmcli", "-t", "-f", "IP4.ADDRESS,IP4.GATEWAY", "device", "show"]))
        if capability == "network.routes":
            return Result(True, _call(["ip", "-json", "route", "show"]))
        if capability in {"network.firewall", "network.firewall_state", "network.firewall_rule"}:
            return _firewall(executor, capability, target, params)
        if capability in ('bluetooth.list', 'bluetooth.connected'):
            selectors = ['Connected'] if capability == 'bluetooth.connected' else []
            return Result(True, json.dumps({'devices': _call(['bluetoothctl', 'devices', *selectors]).splitlines()}))
        if capability == 'bluetooth.inspect':
            if not isinstance(target, str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', target):
                return Result(False, 'Invalid Bluetooth device address')
            info = _call(['bluetoothctl', 'info', target])
            return Result(info.startswith('Device ' + target.upper()), info)
        if capability == "bluetooth.scan":
            return Result(True, _call(["bluetoothctl", "--timeout", "5", "scan", "on"]))
        if capability in {"bluetooth.connect", "bluetooth.disconnect", "bluetooth.pair"}:
            if not isinstance(target, str) or not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', target):
                return Result(False, 'Invalid Bluetooth device address')
            action = capability.split(".")[1]
            run(['bluetoothctl', '--timeout', '15', action, target], timeout=18)
            info = _call(['bluetoothctl', 'info', target])
            expected = {'pair':'Paired: yes', 'connect':'Connected: yes', 'disconnect':'Connected: no'}[action]
            return _verified(expected in (line.strip() for line in info.splitlines()), capability)
        if capability == 'camera.list':
            from pathlib import Path
            return Result(True, json.dumps({'devices': sorted(p.name for p in Path('/sys/class/video4linux').glob('video[0-9]*'))}))
        if capability == 'camera.inspect':
            if not isinstance(target, str) or not re.fullmatch(r'video[0-9]+', target):
                return Result(False, 'Invalid camera device name')
            return Result(True, _call(["v4l2-ctl", "-d", f"/dev/{target}", "--all"]))
        if capability == "camera.set":
            if not isinstance(target, str) or not re.fullmatch(r'video[0-9]+', target):
                return Result(False, 'Invalid camera device name')
            name, value = params["control"], params["value"]
            cmd = ['v4l2-ctl', '-d', f'/dev/{target}']
            _call([*cmd, '--set-ctrl', f'{name}={value}'])
            return _verified(_call([*cmd, '--get-ctrl', name]) == f'{name}: {value}', capability)
        if capability == 'audio.devices':
            return Result(True, json.dumps({
                kind: [{'id': row['index'], 'name': row.get('name') or row.get('properties', {}).get('application.name')}
                       for row in _streams(kind)] for kind in ('sinks', 'sources', 'sink-inputs', 'source-outputs')}))
        if capability in _AUDIO:
            mute = capability == 'audio.stream_mute'
            value = ('1' if params['state'] == 'on' else '0') if mute else f"{params['percent']}%"
            _call(['pactl', 'set-sink-input-mute' if mute else 'set-sink-input-volume', target, value])
            stream = next((s for s in _streams('sink-inputs') if str(s['index']) == target), None)
            if stream is None:
                return Result(False, 'Stream disappeared before readback')
            volume = stream.get('volume', {})
            ok = (stream.get('mute') is (value == '1') if mute else
                  volume and all(v.get('value_percent') == value for v in volume.values()))
            return _verified(ok, capability)
        if capability in _MIC:
            source_name = '@DEFAULT_AUDIO_SOURCE@'
            if capability == 'microphone.mute':
                _call(['wpctl', 'set-mute', source_name, '1' if params['state'] == 'on' else '0'])
            else:
                _call(['wpctl', 'set-volume', source_name, f"{params['percent']}%"])
            match = re.fullmatch(r'Volume:\s*(\d+(?:\.\d+)?)(\s+\[MUTED\])?', _call(['wpctl', 'get-volume', source_name]))
            return _verified(match and (bool(match[2]) == (params['state'] == 'on') if 'state' in params
                                        else round(float(match[1]) * 100) == params['percent']), capability)
        return Result(False, f"unsupported capability: {capability}")
    except (OSError, ValueError, TimeoutError, json.JSONDecodeError) as exc:
        return Result(False, str(exc))
