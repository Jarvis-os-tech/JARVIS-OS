"""Bounded host, account, process, storage and system capabilities."""
from __future__ import annotations

import json
import os
import pwd
import re
import shutil
import signal
from pathlib import Path

from .cap_native import run
from .tools import Result

CAPABILITIES = frozenset({
    "account.create", "account.current", "account.delete", "account.groups", "account.logins", "account.membership", "account.users",
    "boot.kernel", "device.state", "hardware.motherboard", "hardware.state", "kernel.module", "kernel.modules", "kernel.parameter",
    "power.cancel_shutdown", "power.hibernate", "power.profile", "power.profiles", "power.schedule_reboot", "power.schedule_shutdown", "power.suspend",
    "process.anomalies", "process.background", "process.inspect", "process.list", "process.resources", "process.signal",
    "security.login_history", "skills.state", "storage.list", "storage.power_off", "system.errors", "system.failed", "system.health", "system.maintenance", "system.state", "system.time_info", "usb.authorize", "usb.list",
})
READ_ONLY = frozenset({
    "account.current", "account.groups", "account.logins", "account.users", "device.state", "hardware.motherboard", "hardware.state", "kernel.modules", "power.profiles", "process.anomalies", "process.background", "process.inspect", "process.list", "process.resources", "security.login_history", "skills.state", "storage.list", "system.errors", "system.failed", "system.health", "system.state", "system.time_info", "usb.list",
})


def _proc(pid: int) -> dict:
    base = Path('/proc') / str(pid)
    status = dict(line.split(':', 1) for line in (base / 'status').read_text().splitlines() if ':' in line)
    statline = (base / 'stat').read_text()
    tail = statline[statline.rfind(')') + 2:].split()
    return {'pid': pid, 'uid': int(status['Uid'].split()[0]), 'name': status['Name'].strip(),
            'state': tail[0], 'ppid': int(tail[1]), 'start_ticks': tail[19], 'tty': int(tail[4]),
            'cpu_seconds': (int(tail[11]) + int(tail[12])) / os.sysconf('SC_CLK_TCK'),
            'threads': int(status.get('Threads', '1')), 'memory_kb': int(status.get('VmRSS', '0 kB').split()[0])}


def _processes():
    rows = []
    uid = os.getuid()
    for entry in Path('/proc').iterdir():
        if entry.name.isdigit():
            try:
                row = _proc(int(entry.name))
                if row['uid'] == uid:
                    rows.append(row)
            except (OSError, ValueError, IndexError, KeyError):
                continue
    return sorted(rows, key=lambda row: row['pid'])


def _hardware():
    mem = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key, _, value = line.partition(':')
        if key in {'MemTotal', 'MemAvailable', 'SwapTotal', 'SwapFree'}:
            mem[key] = value.strip()
    loads = Path('/proc/loadavg').read_text().split()[:3]
    cpus = sum(1 for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('processor'))
    disks = []
    for p in Path('/sys/class/thermal').glob('thermal_zone*/temp'):
        try: disks.append({'sensor': p.parent.name, 'millidegrees_c': int(p.read_text().strip())})
        except (OSError, ValueError): pass
    usage = shutil.disk_usage('/')
    battery = []
    for supply in Path('/sys/class/power_supply').glob('BAT*'):
        for unit in ('energy', 'charge'):
            try:
                full = int((supply / f'{unit}_full').read_text())
                design = int((supply / f'{unit}_full_design').read_text())
            except (OSError, ValueError):
                continue
            if design > 0:
                battery.append({'device': supply.name, 'health_percent': round(100 * full / design, 1)})
                break
    return {'cpu_count': cpus, 'load_average': loads, 'memory': mem, 'thermal': disks,
            'root_disk': {'total_bytes': usage.total, 'free_bytes': usage.free}, 'batteries': battery}


def _power(capability, target, params):
    if capability == 'power.profiles':
        text = run(['powerprofilesctl', 'list'], timeout=6)
        return Result(True, text)
    if capability == 'power.profile':
        if target not in {'power-saver', 'balanced', 'performance'}: return Result(False, 'unsupported power profile')
        out = run(['powerprofilesctl', 'set', target], timeout=6)
        actual = run(['powerprofilesctl', 'get'], timeout=6)
        return Result(actual == target, json.dumps({'profile': actual, 'verified': actual == target, 'output': out}))
    if capability in {'power.schedule_shutdown', 'power.schedule_reboot'}:
        mins = params['minutes']; verb = 'reboot' if capability.endswith('reboot') else 'poweroff'
        return _priv(['shutdown', '-r' if verb == 'reboot' else '-P', f'+{mins}'], f'Schedule {verb} in {mins} minutes')
    if capability == 'power.cancel_shutdown': return _priv(['shutdown', '-c'], 'Cancel scheduled shutdown')
    if capability == 'power.hibernate': return _priv(['systemctl', 'hibernate'], 'Hibernate this system')
    if capability == 'power.suspend': return _priv(['systemctl', 'suspend'], 'Suspend this system')
    return None


def _priv(argv, reason):
    from .privileged import run_privileged_action
    result = run_privileged_action(argv, reason=reason, destructive=True)
    if not result.get('ok'):
        return Result(False, result.get('output', 'privileged action failed'))
    return Result(True, json.dumps({'status': 'dispatched', 'verified': False}))


def _usb_devices():
    for path in Path('/sys/bus/usb/devices').glob('[0-9]*-*'):
        if ':' in path.name:
            continue
        try:
            yield {'path': path.name, 'vendor': (path / 'idVendor').read_text().strip(),
                   'product': (path / 'idProduct').read_text().strip(),
                   'authorized': (path / 'authorized').read_text().strip() == '1'}
        except FileNotFoundError:
            continue


def execute(executor, capability: str, target: str, params: dict) -> Result:
    del executor
    try:
        if capability not in CAPABILITIES: return Result(False, 'unsupported capability')
        if capability == 'account.current': return Result(True, pwd.getpwuid(os.getuid()).pw_name)
        if capability in ('account.users', 'account.groups'):
            database = 'passwd' if capability == 'account.users' else 'group'
            return Result(True, json.dumps([line.partition(':')[0] for line in run(['getent', '-s', 'files', database]).splitlines()]))
        if capability in {'account.create', 'account.delete', 'account.membership'}:
            if target in {'root', 'nobody', 'daemon', 'bin', 'sys', 'sync', 'shutdown', 'halt', 'messagebus', 'systemd-network', 'systemd-resolve'}: return Result(False, 'protected system account')
            if capability == 'account.create':
                return _priv(['useradd', '--create-home', '--password', '!', '--', target], f'Create locked account {target}')
            import grp
            try:
                uid = pwd.getpwnam(target).pw_uid
            except KeyError:
                return Result(False, 'Unknown local account')
            if not 1000 <= uid < 60000:
                return Result(False, 'Protected account')
            if capability == 'account.delete':
                if target == pwd.getpwuid(os.getuid()).pw_name: return Result(False, 'cannot delete the current account')
                sessions = json.loads(run(['loginctl', 'list-sessions', '--json=short']))
                if any(row.get('user') == target or str(row.get('uid')) == str(uid) for row in sessions):
                    return Result(False, 'Account has active sessions')
                return _priv(['userdel', '--', target], f'Delete inactive account {target}')
            group = params['group']; state = params['state']
            if group in {'wheel', 'sudo', 'root', 'adm', 'systemd-journal', 'disk', 'docker', 'libvirt', 'video', 'input'}: return Result(False, 'privileged or device-access group changes are refused')
            try:
                if not 1000 <= grp.getgrnam(group).gr_gid < 60000:
                    return Result(False, 'Only ordinary local groups can be changed')
            except KeyError:
                return Result(False, 'Unknown local group')
            return _priv(['gpasswd', '-a' if state == 'on' else '-d', target, group], f'Change {target} membership in {group}')
        if capability == 'account.logins' or capability == 'security.login_history':
            return Result(True, run(['last', '-n', '20', '-R', '-w']))
        if capability == 'hardware.motherboard':
            return Result(True, json.dumps({k: Path('/sys/class/dmi/id/' + f).read_text().strip() for k, f in [('vendor','board_vendor'),('name','board_name')] if Path('/sys/class/dmi/id/' + f).is_file()}))
        if capability in {'hardware.state', 'system.health'}: return Result(True, json.dumps(_hardware()))
        if capability == 'system.state':
            release = dict(line.split('=',1) for line in Path('/etc/os-release').read_text().splitlines() if '=' in line)
            boot = float(Path('/proc/uptime').read_text().split()[0])
            packages = run(['pacman', '-Qq'], limit=1024000).splitlines()
            return Result(True, json.dumps({'os': release.get('PRETTY_NAME', release.get('NAME', '')).strip('"'), 'kernel': os.uname().release, 'uptime_seconds': int(boot), 'installed_package_count': len(packages)}))
        if capability == 'system.time_info':
            return Result(True, run(['timedatectl', 'status']))
        if capability == 'system.errors':
            return Result(True, run(['journalctl', '-b', '-p', 'err', '--no-pager', '-n', '20', '--output-fields=PRIORITY,SYSLOG_IDENTIFIER,MESSAGE_ID', '-o', 'json']))
        if capability == 'system.failed': return Result(True, run(['systemctl', '--failed', '--no-pager', '--plain']))
        if capability == 'system.maintenance': return Result(True, run(['journalctl', '--verify']))
        if capability == 'storage.list': return Result(True, run(['lsblk', '--json', '--bytes', '--output', 'NAME,PATH,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINTS,RM,RO']))
        if capability == 'storage.power_off':
            info = json.loads(run(['lsblk', '--json', '--tree', '--output', 'PATH,TYPE,RM,MOUNTPOINTS', target]))['blockdevices']
            if len(info) != 1 or info[0].get('path') != target or info[0].get('type') != 'disk' or info[0].get('rm') is not True:
                return Result(False, 'Only removable disks can be powered off')
            for device in (info[0], *info[0].get('children', [])):
                if 'mountpoints' not in device or any(device['mountpoints'] or []) or device.get('type') not in ('disk', 'part') or (device is not info[0] and device.get('children')):
                    return Result(False, 'Disk has mounted, in-use or unknown partitions')
            run(['udisksctl', 'power-off', '--block-device', target])
            return Result(True, json.dumps({'verified': not Path(target).exists()}))
        if capability == 'usb.list':
            return Result(True, json.dumps(list(_usb_devices())))
        if capability == 'usb.authorize':
            if not re.fullmatch(r'[0-9]+-[0-9]+(?:\.[0-9]+)*', target):
                return Result(False, 'Invalid USB device path')
            usb_root = Path('/sys/bus/usb/devices').resolve()
            p = Path('/sys/bus/usb/devices') / target
            if (p.is_symlink() or not p.is_dir() or p.resolve().parent != usb_root
                    or (p / 'authorized').is_symlink()):
                return Result(False, 'Refusing unsafe or linked USB device path')
            if (p/'idVendor').read_text().strip() != params['vendor'] or (p/'idProduct').read_text().strip() != params['product']: return Result(False, 'USB identity does not match target')
            if any((p / child).exists() for child in ('driver/hub', 'power/wakeup_active')) or (p / 'bDeviceClass').read_text().strip() == '09':
                return Result(False, 'Refusing USB hub authorization changes')
            for interface in p.glob('*:*/bInterfaceClass'):
                if interface.read_text().strip() in {'03', '08', '09'}:
                    return Result(False, 'Refusing input, storage or hub authorization changes')
            from .privileged import run_privileged_action
            desired = '1' if params['state'] == 'on' else '0'
            result = run_privileged_action(['/usr/bin/tee', str(p/'authorized')], reason=f'Change authorization for USB {target}',
                                           input_text=desired + '\n')
            if not result['ok']:
                return Result(False, result['output'])
            return Result(True, json.dumps({'verified': (p/'authorized').read_text().strip() == desired}))
        if capability == 'device.state':
            return Result(True, json.dumps({'usb':list(_usb_devices()), 'input': sorted(p.name for p in Path('/dev/input').glob('event*')), 'bluetooth':run(['bluetoothctl','devices','Connected'])}))
        if capability == 'kernel.modules': return Result(True, Path('/proc/modules').read_text())
        if capability == 'kernel.module':
            if target in {'usbcore','xhci_hcd','xhci_pci','i915','amdgpu','nouveau','nvidia','ext4','btrfs','vfat','nvme','snd','snd_hda_intel','hid','usbhid'}: return Result(False, 'critical module changes are refused')
            if target not in {'loop', 'dummy', 'v4l2loopback', 'snd_aloop', 'uinput', 'zram'}:
                return Result(False, 'Only approved optional modules can be changed')
            if params['state'] == 'off' and int((Path('/sys/module') / target / 'refcnt').read_text()) != 0:
                return Result(False, 'Module is currently in use')
            result = _priv(['modprobe', target] if params['state'] == 'on' else ['modprobe', '-r', target], f'Change kernel module {target}')
            if not result.ok:
                return result
            return Result(True, json.dumps({'verified': (Path('/sys/module') / target).exists() == (params['state'] == 'on')}))
        if capability == 'kernel.parameter':
            if target == 'net.ipv4.ip_forward': return Result(False, 'network forwarding changes are refused')
            bounds = {'vm.swappiness':(0,200),'vm.dirty_ratio':(0,100),'vm.dirty_background_ratio':(0,100),'vm.vfs_cache_pressure':(0,1000),'fs.inotify.max_user_watches':(1,16777216),'fs.inotify.max_user_instances':(1,65536)}
            lo, hi = bounds[target]
            if not lo <= params['value'] <= hi: return Result(False, 'parameter value out of safe range')
            result = _priv(['sysctl', '-w', f'{target}={params["value"]}'], f'Set supported kernel parameter {target}')
            if not result.ok:
                return result
            return Result(True, json.dumps({'verified': run(['sysctl', '-n', target]) == str(params['value'])}))
        if capability.startswith('process.'):
            if capability not in ('process.inspect', 'process.signal'):
                rows = _processes()
            if capability in {'process.list','process.resources','process.background'}:
                if capability == 'process.background':
                    rows = [r for r in rows if not r['tty']]
                return Result(True, json.dumps(rows))
            if capability == 'process.inspect':
                r = _proc(int(target))
                if r['uid'] != os.getuid():
                    return Result(False, 'Process is not owned by current user')
                return Result(True, json.dumps(r))
            if capability == 'process.anomalies':
                findings=[]
                for r in rows:
                    try:
                        link=os.readlink(f"/proc/{r['pid']}/exe")
                        if link.endswith(' (deleted)') or link.startswith(('/tmp/','/dev/shm/')): findings.append({'pid':r['pid'],'exe':link})
                    except OSError: pass
                return Result(True, json.dumps(findings))
            pid=int(target)
            if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'): return Result(False, 'identity-pinned process signaling is unavailable')
            if pid in (1, os.getpid(), os.getppid()):
                return Result(False, 'Refusing to signal the controller or its parent')
            pidfd = os.pidfd_open(pid)
            try:
                current=_proc(pid)
                if current['uid'] != os.getuid() or current['start_ticks'] != params['start_ticks']: return Result(False, 'process identity changed or is not owned by current user')
                if current.get('name') in {'systemd', 'Hyprland', 'quickshell', 'pipewire', 'wireplumber', 'dbus-broker'}:
                    return Result(False, 'Refusing to signal a critical desktop process')
                sig={'pause':signal.SIGSTOP,'resume':signal.SIGCONT,'terminate':signal.SIGTERM}[params['action']]
                signal.pidfd_send_signal(pidfd, sig)
            finally:
                os.close(pidfd)
            return Result(True, json.dumps({'pid':pid,'signal':sig,'verified':False,'status':'dispatched'}))
        if capability == 'power.profile' or capability.startswith('power.'): return _power(capability,target,params) or Result(False,'unsupported power action')
        if capability == 'boot.kernel':
            if target not in run(['omarchy', 'kernel', 'list']).splitlines():
                return Result(False, 'Select a currently installed kernel package')
            run(['omarchy', 'kernel', 'set', target], timeout=90)
            return Result(True, json.dumps({'verified': run(['omarchy', 'kernel', 'get']) == target}))
        if capability == 'skills.state':
            from .capability_registry import ALL_CAPABILITIES
            return Result(True, json.dumps({k: spec.to_dict()['status'] for k, spec in ALL_CAPABILITIES.items()}))
        return Result(False, 'unsupported capability')
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        return Result(False, str(exc))
