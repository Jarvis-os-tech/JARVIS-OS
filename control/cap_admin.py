"""Bounded package and systemd capability execution."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import cap_native, package_mgr
from .security import is_protected_package
from .tools import Result

CAPABILITIES = frozenset({
    "package.add", "package.cache_clean", "package.dependencies", "package.download",
    "package.history", "package.install", "package.integrity", "package.orphans",
    "package.remove", "package.remove_orphan", "package.security", "package.sources",
    "package.state", "package.uninstall", "package.update", "package.updates",
    "service.create", "service.diagnose", "service.disable", "service.enable",
    "service.inspect", "service.list", "service.recover", "service.reload",
    "service.restart", "service.set", "service.state", "system.update", "system.updates",
    "system_service.diagnose", "system_service.disable", "system_service.enable",
    "system_service.inspect", "system_service.restart", "system_service.start",
    "system_service.stop", "system_timer.disable", "system_timer.enable",
    "system_timer.inspect", "system_timer.restart", "system_timer.start", "system_timer.stop",
    "timer.disable", "timer.enable", "timer.inspect", "timer.restart", "timer.start", "timer.stop",
})
READ_ONLY = frozenset({
    "package.dependencies", "package.history", "package.integrity", "package.orphans",
    "package.security", "package.sources", "package.state", "package.updates",
    "service.diagnose", "service.inspect", "service.list", "service.state",
    "system.updates", "system_service.diagnose", "system_service.inspect",
    "system_timer.inspect", "timer.inspect",
})
DEPENDENCIES = {"package.security": ("arch-audit",)}

_PKG = re.compile(r"^[a-z0-9][a-z0-9+_.-]{0,127}$")
_FLATPAK = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z][A-Za-z0-9_-]*){2,}$")
_UNIT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,126}\.(service|timer)$")


def _result(value):
    return Result(True, json.dumps(value, ensure_ascii=False))


def _run(argv):
    return cap_native.run(argv)


def _service(capability, target, params):
    from .privileged import CRITICAL_SYSTEM_SERVICES, execute_manage_system_service
    domain, action = capability.split('.')
    system = domain.startswith('system_')
    ctl = ['systemctl', '--no-pager', *([] if system else ['--user'])]
    if action == 'list':
        units = cap_native.run([*ctl, 'list-units', '--type=service', '--all', '--plain', '--no-legend'],
                               limit=512000)
        return _result({'services': [line.split()[0] for line in units.splitlines() if line.strip()]})
    if not _UNIT.fullmatch(target) or target.endswith('.timer') != domain.endswith('timer'):
        return Result(False, 'Invalid exact service or timer unit')

    if action == 'create':
        # A unit file does not authorize arbitrary commands or enable the service.
        executable = Path(params['executable'])
        if (executable.parent != Path('/usr/bin') or executable.is_symlink()
                or not executable.is_file() or not os.access(executable, os.X_OK)
                or executable.stat().st_uid != 0 or executable.stat().st_mode & 0o022
                or target in CRITICAL_SYSTEM_SERVICES or target.startswith('jarvis-')):
            return Result(False, 'Require a trusted system executable and a new, unprotected service')
        directory = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config') / 'systemd/user'
        if directory.is_symlink() or directory.parent.is_symlink():
            return Result(False, 'Unit already exists or unit directory is linked')
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if cap_native.run([*ctl, 'list-unit-files', target, '--no-legend'], empty_codes=(1,)):
            return Result(False, 'Unit already exists or unit directory is linked')
        unit = directory / target
        with unit.open('x') as stream:
            stream.write(f'[Unit]\nDescription=JARVIS {target}\n[Service]\nExecStart={executable}\n'
                         'NoNewPrivileges=yes\nProtectSystem=strict\nPrivateTmp=yes\n[Install]\nWantedBy=default.target\n')
        try:
            _run(['systemd-analyze', '--user', 'verify', str(unit)])
            _run([*ctl, 'daemon-reload'])
        except (OSError, ValueError):
            unit.unlink(missing_ok=True)
            raise
    fields = 'Id,LoadState,ActiveState,SubState,UnitFileState,Result,MainPID,InvocationID,NextElapseUSecRealtime,Triggers'
    if action == 'diagnose':
        fields += ',Requires,Wants,After,ExecMainStatus,NRestarts,ConditionResult,AssertResult'

    def inspect():
        raw = _run([*ctl, 'show', target, '--property=' + fields])
        row = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
        if row.get('Id') != target or row.get('LoadState') in (None, 'not-found', 'error'):
            raise ValueError('Unit does not exist or is an alias; use its canonical name')
        return row

    before = inspect()
    if action in ('inspect', 'state', 'diagnose', 'create'):
        return _result({'unit': target, 'properties': before, 'verified': True})
    if action == 'set':
        action = 'start' if params['state'] == 'active' else 'stop'
    if action == 'recover':
        if before.get('ActiveState') == 'active':
            return _result({'unit': target, 'state': 'active', 'verified': True})
        if before.get('ActiveState') == 'failed':
            _run([*ctl, 'reset-failed', target])
        action = 'start'
    if action == 'reload':
        _run(['systemd-analyze', '--user', 'verify', target])
        _run([*ctl, 'daemon-reload'])
        return _result({'unit': target, 'properties': inspect(), 'status': 'dispatched', 'verified': False})
    if action not in ('start', 'stop', 'restart', 'enable', 'disable'):
        raise ValueError('Invalid unit action')
    result = execute_manage_system_service(target, action, 'system' if system else 'user')
    if not result['ok']:
        return Result(False, result['output'])
    after = inspect()
    if action in ('enable', 'disable'):
        verified = after.get('UnitFileState') == ('enabled' if action == 'enable' else 'disabled')
    else:
        verified = after.get('ActiveState') == ('inactive' if action == 'stop' else 'active')
        if action == 'restart':
            verified = verified and bool(after.get('InvocationID')) and before.get('InvocationID') != after['InvocationID']
    return _result({'unit':target, 'action':action, 'properties':after, 'verified':verified})


def execute(executor, capability: str, target: str, params: dict) -> Result:
    if capability not in CAPABILITIES:
        return Result(False, f"Unsupported capability: {capability}")
    try:
        if capability == "system.update":
            if not package_mgr.has_install_grant():
                return Result(False, 'System update requires the installation standing grant')
            cap_native.run(['omarchy', 'update'], timeout=900, limit=512000)
            return _result({'status': 'dispatched', 'verified': False})
        if capability in ('package.updates', 'system.updates', 'package.download'):
            download = capability == 'package.download'
            if download and not package_mgr.has_install_grant():
                return Result(False, 'Package download requires the installation standing grant')
            updates = cap_native.run(['checkupdates', *(['-d'] if download else [])],
                                     timeout=90, limit=512000, empty_codes=(2,))
            return _result({'updates': updates.splitlines(), 'verified': not download})
        if capability.startswith("package."):
            if capability == "package.security":
                return _result({"advisories": _run(["arch-audit"]), "verified": True})
            if capability == "package.sources":
                return _result({"repositories": _run(["pacman-conf", "--repo-list"]), "verified": True})
            if capability == "package.orphans":
                return _result({"orphans": cap_native.run(["pacman", "-Qdtq"], empty_codes=(1,)).splitlines()})
            if capability == "package.history":
                log = cap_native.run(['tail', '-n', '500', '/var/log/pacman.log'], limit=512000)
                events = [line for line in log.splitlines() if re.search(r'\[ALPM\] (installed|removed|upgraded|downgraded|transaction failed)', line)]
                return _result({"history": events[-50:]})
            if capability == "package.state":
                if not _PKG.fullmatch(target):
                    return Result(False, "Invalid package name")
                return _result({"package": target, "details": _run(["pacman", "-Qi", target]), "verified": True})
            if capability == "package.dependencies":
                if not _PKG.fullmatch(target):
                    return Result(False, "Invalid package name")
                return _result({"package": target, "dependencies": _run(["pactree", target]), "verified": True})
            if capability == "package.integrity":
                if not _PKG.fullmatch(target):
                    return Result(False, "Invalid package name")
                return _result({"package": target, "integrity": _run(["pacman", "-Qk", target]), "verified": True})
            if capability == "package.add":
                result = package_mgr.install_package(target, reason=f"I need administrator access to install {target}.")
                if not result['ok']:
                    return Result(False, result['message'])
                return _result({'package': target, 'installed': _run(['pacman', '-Q', target]), 'verified': True})
            if capability in ("package.remove", "package.remove_orphan"):
                if is_protected_package(target):
                    return Result(False, f"Refusing to remove protected package: {target}")
                if capability == 'package.remove_orphan' and target not in _run(['pacman', '-Qdtq']).splitlines():
                    return Result(False, 'Target is not an orphan')
                result = package_mgr.remove_package(target, reason=f"I need administrator access to remove {target}.")
                if not result['ok']:
                    return Result(False, result['message'])
                installed = cap_native.run(['pacman', '-Qq'], limit=1024000).splitlines()
                return _result({'package': target, 'verified': bool(installed) and target not in installed})
            if capability in ("package.install", "package.uninstall", "package.update"):
                if not _FLATPAK.fullmatch(target):
                    return Result(False, "Invalid Flatpak application ID")
                removing = capability == 'package.uninstall'
                if not (package_mgr.has_remove_grant() if removing else package_mgr.has_install_grant()):
                    return Result(False, 'Flatpak changes require the corresponding package standing grant')
                action = {'package.install': ['install', 'flathub', target], 'package.uninstall': ['uninstall', target],
                          'package.update': ['update', target]}[capability]
                cap_native.run(['flatpak', '--user', '--noninteractive', *action], timeout=300, limit=128000)
                installed = _run(['flatpak', '--user', 'list', '--app', '--columns=application']).splitlines()
                return _result({'application': target, 'verified': (target in installed) != removing and capability != 'package.update'})
            if capability == "package.cache_clean":
                if not package_mgr.has_remove_grant():
                    return Result(False, 'Cache removal requires the package removal standing grant')
                from .privileged import run_privileged_action
                result = run_privileged_action(["paccache", "-r", "-k", "3"], reason="I need administrator access to clean the package cache.", destructive=True)
                if not result['ok']:
                    return Result(False, result['output'])
                return _result({'status': 'dispatched', 'verified': False})
            return Result(False, f"{capability} is not available through this safe executor")

        return _service(capability, target, params)
    except (ValueError, OSError, RuntimeError) as exc:
        return Result(False, str(exc))
