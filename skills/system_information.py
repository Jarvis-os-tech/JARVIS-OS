"""Fresh, bounded, read-only Linux observations. No model-derived system facts."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path

SECTIONS = ('overview', 'cpu', 'memory', 'disks', 'battery', 'temperatures',
            'hardware', 'os', 'network', 'displays', 'audio', 'services',
            'processes', 'packages')
MAX_FILE_BYTES = 262144
MAX_COMMAND_BYTES = 1_000_000

# Legacy declarations retained for the package-management domain.
MANAGE_PACKAGES_INSTALL = {
    "name": "manage_packages_install",
    "description": "Install a package with permission prompt. Requires standing grant 'manage_packages_install'. User is asked permission before each action.",
    "parameters_json_schema": {
        "type": "object",
        "properties": {"package_name": {"type": "string", "description": "Name of the package to install"}},
        "required": ["package_name"],
        "additionalProperties": False,
    },
}

MANAGE_PACKAGES_REMOVE = {
    "name": "manage_packages_remove",
    "description": "Remove a package with permission prompt. Requires standing grant 'manage_packages_remove'. User is asked permission before each action.",
    "parameters_json_schema": {
        "type": "object",
        "properties": {"package_name": {"type": "string", "description": "Name of the package to remove"}},
        "required": ["package_name"],
        "additionalProperties": False,
    },
}


async def _command(argv: list[str]) -> str:
    """Run one fixed argv with bounded output, timeout and child cleanup."""
    process = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)

    async def read(stream):
        output = bytearray()
        while chunk := await stream.read(65536):
            output.extend(chunk)
            if len(output) > MAX_COMMAND_BYTES:
                raise RuntimeError('command output exceeded 1 MiB')
        return bytes(output)

    readers = [asyncio.create_task(read(process.stdout)), asyncio.create_task(read(process.stderr))]
    try:
        async with asyncio.timeout(4):
            stdout, _stderr = await asyncio.gather(*readers)
            await process.wait()
    except BaseException:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        for task in readers:
            if not task.done():
                task.cancel()
        await asyncio.gather(*readers, return_exceptions=True)
        # Drain paused pipes after the size limit; a descendant may still hold them.
        try:
            await asyncio.wait_for(process.communicate(), timeout=1)
        except TimeoutError:
            pass
        raise
    if process.returncode:
        raise RuntimeError(f'command exited with status {process.returncode}')
    return stdout.decode('utf-8', errors='replace').strip()


class SystemInformation:
    def __init__(self, *, proc_root=Path('/proc'), sys_root=Path('/sys'), root=Path('/'),
                 command_runner=None, sample_seconds=.15):
        self.proc = Path(proc_root)
        self.sys = Path(sys_root)
        self.root = Path(root)
        self.command_runner = command_runner or _command
        self.sample_seconds = max(.05, min(float(sample_seconds), 1))

    @staticmethod
    def _read(path: Path, maximum=MAX_FILE_BYTES) -> str:
        with path.open('rb') as handle:
            raw = handle.read(maximum + 1)
        if len(raw) > maximum:
            raise ValueError('file exceeded the read limit')
        return raw.decode('utf-8', errors='replace').strip()

    async def _run(self, *argv):
        return await self.command_runner(list(argv))

    @staticmethod
    def _result(status, data=None, source=None, error=None):
        return {
            'status': status,
            'observed_at': datetime.now(UTC).isoformat(),
            'sources': [source] if source else [],
            'data': data,
            'errors': [error] if error else [],
        }

    async def get_system_information(self, section='overview', detail=None, limit=10):
        if section not in SECTIONS:
            return self._result('error', error='Unsupported system information section')
        if type(limit) is not int or not 1 <= limit <= 50:
            return self._result('error', error='Limit must be an integer from 1 to 50')
        if detail is not None and (not isinstance(detail, str) or not detail or len(detail) > 160
                                   or detail.startswith('-')
                                   or not re.fullmatch(r'[A-Za-z0-9_.@:-]+', detail)):
            return self._result('error', error='Invalid detail selector')
        if detail is not None and section not in {'network', 'displays', 'services', 'packages'}:
            return self._result('error', error='Detail filter is not supported for this section')
        try:
            method = getattr(self, f'_get_{section}')
            data, source = await method(detail, limit) if section in {'network', 'displays', 'services', 'packages'} else await method()
            if data is None:
                return self._result('unavailable', source=source)
            return self._result('ok', data, source)
        except (OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError, json.JSONDecodeError) as error:
            return self._result('unavailable', source=section, error=str(error))

    async def _get_overview(self):
        try:
            uptime = float(self._read(self.proc / 'uptime', 128).split()[0])
        except (OSError, ValueError, IndexError):
            uptime = None
        return {'hostname': os.uname().nodename, 'uptime_seconds': uptime,
                'load_average_1_5_15_minutes': self._load_average()}, 'system overview'

    def _load_average(self):
        try:
            values = self._read(self.proc / 'loadavg', 256).split()[:3]
            return [float(value) for value in values]
        except (OSError, ValueError):
            return None

    def _meminfo(self):
        values = {}
        for line in self._read(self.proc / 'meminfo').splitlines():
            key, separator, rest = line.partition(':')
            parts = rest.split()
            if separator and parts and parts[0].isdigit():
                values[key] = int(parts[0]) * (1024 if len(parts) > 1 and parts[1] == 'kB' else 1)
        return values

    async def _get_memory(self):
        values = self._meminfo()
        total, available = values.get('MemTotal'), values.get('MemAvailable')
        if total is None or available is None or total <= 0 or available > total:
            return None, '/proc/meminfo'
        used = total - available
        swap_total, swap_free = values.get('SwapTotal'), values.get('SwapFree')
        return {
            'total_bytes': total, 'available_bytes': available, 'used_bytes': used,
            'used_percent': round(used * 100 / total),
            'swap_total_bytes': swap_total, 'swap_free_bytes': swap_free,
            'swap_used_bytes': max(0, swap_total - swap_free) if swap_total is not None and swap_free is not None else None,
        }, '/proc/meminfo'

    def _cpu_counters(self):
        with (self.proc / 'stat').open('rb') as handle:
            raw = handle.readline(4097)
        if len(raw) > 4096:
            raise ValueError('CPU counters exceeded the read limit')
        line = raw.decode('ascii', errors='replace').split()
        if not line or line[0] != 'cpu' or len(line) < 9:
            raise ValueError('CPU counters unavailable')
        return [int(value) for value in line[1:]]

    async def _get_cpu(self):
        before = self._cpu_counters()
        started = time.monotonic()
        await asyncio.sleep(self.sample_seconds)
        after = self._cpu_counters()
        elapsed = time.monotonic() - started
        before_total, after_total = sum(before[:8]), sum(after[:8])
        delta_total = after_total - before_total
        delta_idle = (after[3] - before[3]) + (after[4] - before[4] if len(after) > 4 and len(before) > 4 else 0)
        if delta_total <= 0 or delta_idle < 0:
            return None, '/proc/stat'
        return {
            'utilization_percent': round((delta_total - delta_idle) * 100 / delta_total),
            'load_average_1_5_15_minutes': self._load_average(),
            'measurement': {'sample_seconds': elapsed, 'basis': 'sampled /proc/stat counters'},
        }, '/proc/stat'

    async def _get_battery(self):
        root = self.sys / 'class/power_supply'
        batteries = []
        try:
            paths = sorted(root.iterdir())
        except OSError:
            return None, str(root)
        for path in paths:
            try:
                if self._read(path / 'type', 64) != 'Battery':
                    continue
                capacity = int(self._read(path / 'capacity', 64))
                if not 0 <= capacity <= 100:
                    continue
                status = self._read(path / 'status', 64)
                power_path = path / 'power_now'
                power_now = None
                if power_path.exists():
                    try:
                        power_now = int(self._read(power_path, 64))
                    except (OSError, ValueError):
                        power_now = None
                batteries.append({'name': path.name, 'capacity': capacity, 'status': status,
                                  'power_now': power_now})
            except (OSError, ValueError):
                continue
        return ({'batteries': batteries}, str(root)) if batteries else (None, str(root))

    async def _get_hardware(self):
        text = self._read(self.proc / 'cpuinfo')
        values = {}
        for line in text.splitlines():
            key, separator, value = line.partition(':')
            if separator and key.strip() in {'model name', 'Hardware', 'vendor_id', 'cpu cores'}:
                values.setdefault(key.strip(), value.strip())
        return ({'cpu': values}, '/proc/cpuinfo') if values else (None, '/proc/cpuinfo')

    async def _get_os(self):
        text = self._read(self.root / 'etc/os-release')
        values = {}
        for line in text.splitlines():
            key, separator, value = line.partition('=')
            if separator and key in {'NAME', 'PRETTY_NAME', 'VERSION_ID', 'ID'}:
                values[key.lower()] = value.strip().strip('"')
        return ({'os': values}, '/etc/os-release') if values else (None, '/etc/os-release')

    async def _get_disks(self):
        stats = os.statvfs(self.root)
        total = stats.f_blocks * stats.f_frsize
        free = stats.f_bavail * stats.f_frsize
        if total <= 0:
            return None, str(self.root)
        return {'path': str(self.root), 'total_bytes': total, 'available_bytes': free,
                'used_bytes': total - free, 'used_percent': round((total - free) * 100 / total)}, str(self.root)

    async def _get_temperatures(self):
        readings = []
        for path in sorted((self.sys / 'class/thermal').glob('thermal_zone*')):
            try:
                temperature = int(self._read(path / 'temp', 64))
                label = self._read(path / 'type', 128) if (path / 'type').exists() else path.name
                readings.append({'name': label, 'celsius': temperature / 1000})
            except (OSError, ValueError):
                continue
        return ({'sensors': readings}, '/sys/class/thermal') if readings else (None, '/sys/class/thermal')

    async def _get_network(self, detail=None, limit=10):
        output = await self._run('ip', '-j', 'address', 'show')
        raw = json.loads(output)
        if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
            raise TypeError('Invalid network response')
        interfaces = []
        for item in raw:
            name = item.get('ifname')
            if not isinstance(name, str) or detail and detail.casefold() not in name.casefold():
                continue
            entries = item.get('addr_info', [])
            if not isinstance(entries, list) or any(not isinstance(address, dict) for address in entries):
                raise TypeError('Invalid network address response')
            addresses = [{'family': address.get('family'), 'address': address.get('local'),
                          'prefix_length': address.get('prefixlen')}
                         for address in entries
                         if address.get('family') in {'inet', 'inet6'} and isinstance(address.get('local'), str)]
            interfaces.append({'name': name, 'state': item.get('operstate'), 'addresses': addresses})
        return {'interfaces': interfaces[:limit], 'internet_reachability_tested': False}, 'ip -j address show'

    async def _get_displays(self, detail=None, limit=10):
        output = await self._run('hyprctl', '-j', 'monitors')
        raw = json.loads(output)
        if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
            raise TypeError('Invalid display response')
        fields = ('name', 'description', 'width', 'height', 'refreshRate', 'x', 'y', 'scale', 'focused')
        displays = [{key: monitor[key] for key in fields if key in monitor} for monitor in raw]
        return {'displays': displays[:limit]}, 'hyprctl -j monitors'

    async def _get_services(self, detail=None, limit=10):
        if detail:
            output = await self._run('systemctl', '--user', 'show', detail,
                                     '--property=Id,LoadState,ActiveState,SubState,MainPID')
            properties = dict(line.split('=', 1) for line in output.splitlines() if '=' in line)
            required = {'Id', 'LoadState', 'ActiveState', 'SubState', 'MainPID'}
            if not required <= properties.keys():
                return None, 'systemctl --user show'
            return {'service': {key: properties[key] for key in sorted(required)}}, 'systemctl --user show'
        output = await self._run('systemctl', '--user', 'list-units', '--type=service', '--all', '--no-legend')
        services = []
        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                services.append({'name': parts[0], 'load': parts[1], 'active': parts[2], 'substate': parts[3]})
        return {'services': services[:limit], 'matching_count': len(services), 'truncated': len(services) > limit}, 'systemctl --user list-units'

    async def _get_processes(self):
        processes = []
        page_size = os.sysconf('SC_PAGE_SIZE')
        for path in self.proc.iterdir():
            if not path.name.isdigit():
                continue
            try:
                raw = self._read(path / 'stat', 8192)
                close = raw.rfind(')')
                name = raw[raw.find('(') + 1:close]
                fields = raw[close + 2:].split()
                if close < 0 or len(fields) < 22:
                    continue
                processes.append({'pid': int(path.name), 'name': name,
                                  'cpu_ticks': int(fields[11]) + int(fields[12]),
                                  'resident_bytes': max(0, int(fields[21])) * page_size})
            except (OSError, ValueError, IndexError):
                continue
        processes.sort(key=lambda process: process['resident_bytes'], reverse=True)
        return {'processes': processes[:10], 'cpu_measurement': {'lifetime': True}}, '/proc/[pid]/stat'

    async def _get_packages(self, detail=None, limit=10):
        output = await self._run('pacman', '-Q')
        items = []
        for line in output.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and (not detail or detail.casefold() in parts[0].casefold()):
                items.append({'name': parts[0], 'version': parts[1]})
        return {'packages': items[:limit], 'matching_count': len(items), 'truncated': len(items) > limit}, 'pacman -Q'

    async def _get_audio(self):
        sink = await self._run('pactl', 'get-default-sink')
        vol_out = await self._run('pactl', 'get-sink-volume', '@DEFAULT_SINK@')
        mute_out = await self._run('pactl', 'get-sink-mute', '@DEFAULT_SINK@')
        source_name = None
        source_muted = None
        try:
            source_name = await self._run('pactl', 'get-default-source')
            src_mute_out = await self._run('pactl', 'get-source-mute', '@DEFAULT_SOURCE@')
            source_muted = 'yes' in src_mute_out.lower()
        except RuntimeError:
            pass
        pcts = [int(v) for v in re.findall(r'(\d+)\s*%', vol_out)]
        if not pcts:
            return None, 'pactl'
        return {
            'default_sink': sink,
            'volume_percent': max(pcts),
            'muted': 'yes' in mute_out.lower(),
            'default_source': source_name,
            'source_muted': source_muted,
        }, 'pactl'


async def get_system_information(section='overview', detail=None, limit=10):
    return await SystemInformation().get_system_information(section, detail, limit)


async def manage_packages_install(package_name: str):
    """Install a package via standing-grant gated control.package_mgr."""
    from control.package_mgr import install_package
    return await asyncio.to_thread(install_package, package_name)


async def manage_packages_remove(package_name: str):
    """Remove a package via standing-grant and protected-package gated control.package_mgr."""
    from control.package_mgr import remove_package
    return await asyncio.to_thread(remove_package, package_name)


async def manage_appimage_extract(
    appimage_path: str,
    target_dir: str | None = None,
    create_desktop_entry: bool = True,
):
    """Extract an AppImage non-interactively and optionally create a .desktop entry."""
    from control.appimage import appimage_extract
    return await asyncio.to_thread(appimage_extract, appimage_path, target_dir, create_desktop_entry)


async def manage_appimage_info(appimage_path: str):
    """Inspect embedded metadata of an AppImage."""
    from control.appimage import appimage_info
    return await asyncio.to_thread(appimage_info, appimage_path)
