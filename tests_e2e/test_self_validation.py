"""Self-validation tests proving tests_e2e/validators.py passes clean fixtures and catches injected defects."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests_e2e.validators import (
    check_acyclic_dag,
    parse_roadmap_phases,
    run_build_jarvis_de_dry_run,
    validate_agents_claude_sync,
    validate_askpass_and_privileged,
    validate_autonomy_control,
    validate_bash_syntax,
    validate_configs_and_toml,
    validate_issue_inventory,
    validate_issue_inventory_traceability,
    validate_kernel_abi,
    validate_no_broken_symlinks,
    validate_no_path_leaks,
    validate_no_stray_root_files,
    validate_packaging_vm_iso,
    validate_parsing_and_gate_config,
    validate_policy_and_security,
    validate_post_refactor_paths_and_qml,
    validate_python_ast,
    validate_readme_docs,
    validate_roadmap_rubric,
    validate_runtime_modules,
    validate_shell_plugin_consistency,
    validate_systemd_units,
)

pytestmark = pytest.mark.self_test


def _build_synthetic_repo(root: Path) -> Path:
    """Create a minimal, compliant synthetic JARVIS-OS repository tree in ``root``."""
    for d in (
        "bin",
        "systemd",
        "scripts",
        "packaging/vm",
        "packaging/iso/voice",
        "shell/island",
        "shell/orbit",
        "shell/vision_pip",
        "widgets/inspector",
        "control",
        "kernel/proactive",
        "voice",
        "harness",
        "memory",
        "skills",
        "skill_manifests",
        "connectors",
        "department_agents/linkedin/tests",
        "department_agents/memory/tests",
        "display_server/hypr",
        "filesystem",
        "learning",
        "youtube_brain",
        "config/omarchy/plugins",
        "contracts",
        "docs",
        "tests/behavior",
        ".github/workflows",
    ):
        (root / d).mkdir(parents=True, exist_ok=True)

    # Root docs & config
    sync_doc = "# JARVIS-OS — Agent Instructions\n\n`CLAUDE.md` is canonical for JARVIS-OS.\n"
    (root / "AGENTS.md").write_text(sync_doc, encoding="utf-8")
    (root / "CLAUDE.md").write_text(sync_doc, encoding="utf-8")
    (root / "README.md").write_text("# JARVIS-OS\n\nCanonical layout under JARVIS-OS/.\n", encoding="utf-8")
    (root / "LICENSE").write_text("Apache-2.0\n", encoding="utf-8")
    (root / "pytest.ini").write_text(
        "[pytest]\ntestpaths =\n    tests\n    department_agents/linkedin/tests\n    department_agents/memory/tests\n"
        "addopts = --import-mode=importlib\npythonpath = .\n",
        encoding="utf-8",
    )
    (root / "requirements-dev.txt").write_text("-r config/parsing-requirements.txt\npytest>=8\n", encoding="utf-8")
    (root / "config/parsing-requirements.txt").write_text("ovos-date-parser==0.35.7a1\n", encoding="utf-8")
    (root / "config.toml.example").write_text("[agent]\nname = 'jarvis'\n", encoding="utf-8")
    (root / "config/config.toml.example").write_text("[control]\nport = 8766\n", encoding="utf-8")
    (root / "run.sh").write_text("#!/usr/bin/env bash\necho JARVIS-OS\n", encoding="utf-8")

    # F1: control/config.py, control/security.py, control/tools.py
    (root / "control/__init__.py").write_text("", encoding="utf-8")
    (root / "control/config.py").write_text(
        """class Config:
    deny_patterns = [r'rm\\s+-rf\\s+/', r'mkfs\\.', r'curl\\b.*\\|\\s*bash']
    confirm_patterns = [r'\\bshutdown\\b', r'\\breboot\\b', r'\\bomarchy\\s+update\\b']
""",
        encoding="utf-8",
    )
    (root / "control/security.py").write_text(
        """TIER_SAFE = 0
TIER_ELEVATED = 1
TIER_DANGEROUS = 2
TIER_FORBIDDEN = 3
SENSITIVE_ADMIN_ACTIONS = {'system_control:shutdown': 2, 'packages.install': 1}
def get_admin_tier(action, args=None):
    return SENSITIVE_ADMIN_ACTIONS.get(action, 0)
""",
        encoding="utf-8",
    )
    (root / "control/tools.py").write_text(
        """import re
from dataclasses import dataclass
from .config import Config
from .security import TIER_DANGEROUS, TIER_FORBIDDEN, get_admin_tier

class Denied(Exception): pass
class NeedsConfirmation(Exception): pass

@dataclass
class Result:
    ok: bool
    output: str

@dataclass
class Policy:
    config: Config

    @staticmethod
    def _arg_strings(value):
        if isinstance(value, str):
            return [value] if value else []
        if isinstance(value, dict):
            out = []
            for v in value.values():
                out.extend(Policy._arg_strings(v))
            return out
        if isinstance(value, (list, tuple)):
            out = []
            for v in value:
                out.extend(Policy._arg_strings(v))
            return out
        return []

    def check(self, description: str, *, tool_name: str = '', args: dict | None = None) -> None:
        texts = [description] if description else []
        if args:
            texts.extend(self._arg_strings(args))
        for pat in self.config.deny_patterns:
            for t in texts:
                if re.search(pat, t, re.IGNORECASE):
                    raise Denied(pat)
        tier = None
        if tool_name:
            tier = get_admin_tier(tool_name, args)
            if tier >= TIER_FORBIDDEN:
                raise Denied(f'forbidden: {tool_name}')
        for pat in self.config.confirm_patterns:
            for t in texts:
                if re.search(pat, t, re.IGNORECASE):
                    raise NeedsConfirmation(description or t)
        if tool_name and tier == TIER_DANGEROUS:
            raise NeedsConfirmation(description or tool_name)

class Executor:
    def __init__(self, config: Config):
        self.config = config
        self.policy = Policy(config)
        self.pending = None

    def call(self, name: str, args: dict):
        verb = 'omarchy' if name == 'omarchy_cli' else name
        desc = f"{verb} {args.get('command', '')}".strip()
        try:
            self.policy.check(desc, tool_name=name, args=args)
        except NeedsConfirmation as exc:
            self.pending = (name, args)
            return Result(False, f'needs spoken confirmation: {exc}')
        except Denied as exc:
            return Result(False, str(exc))
        return Result(True, 'done')

    def drop_pending(self):
        held = self.pending
        self.pending = None
        return held
""",
        encoding="utf-8",
    )

    # F2: UAPI header (synthetic) + kernel/jarvis_dev.py + scripts/init_jarvis_policy.py + voice/daemon.py
    (root / "jarvis_uapi.h").write_text(
        """#define JARVIS_IOC_MAGIC 'J'
#define JARVIS_IOC_STATUS        _IOR(JARVIS_IOC_MAGIC,  1, struct jarvis_status)
#define JARVIS_IOC_SYSMON        _IOR(JARVIS_IOC_MAGIC, 10, struct jarvis_sysmon)
#define JARVIS_IOC_POLICY_ADD    _IOW(JARVIS_IOC_MAGIC, 20, struct jarvis_policy_entry)
#define JARVIS_IOC_POLICY_DEL    _IOW(JARVIS_IOC_MAGIC, 21, __u8[128])
#define JARVIS_IOC_POLICY_CHECK  _IOWR(JARVIS_IOC_MAGIC, 22, struct jarvis_policy_check)
#define JARVIS_IOC_POLICY_RESET  _IO(JARVIS_IOC_MAGIC, 23)
""",
        encoding="utf-8",
    )
    (root / "kernel/__init__.py").write_text("", encoding="utf-8")
    (root / "kernel/jarvis_dev.py").write_text(
        """import ctypes, fcntl, os
from pathlib import Path
DEV_PATH = Path('/dev/jarvis')
_IOC_NONE, _IOC_WRITE, _IOC_READ = 0, 1, 2
def _ioc(d, nr, sz): return (d << 30) | (sz << 16) | (ord('J') << 8) | nr

class JarvisStatus(ctypes.Structure):
    _fields_ = [
        ('state', ctypes.c_uint32), ('provider', ctypes.c_uint32), ('pending_queries', ctypes.c_uint32),
        ('model_loaded', ctypes.c_uint32), ('model_name', ctypes.c_ubyte * 64), ('provider_name', ctypes.c_ubyte * 64),
    ]

class JarvisSysmon(ctypes.Structure):
    _fields_ = [
        ('cpu_load_1min', ctypes.c_uint32), ('cpu_count', ctypes.c_uint32),
        ('mem_total_mb', ctypes.c_uint64), ('mem_free_mb', ctypes.c_uint64), ('mem_avail_mb', ctypes.c_uint64),
        ('thermal_count', ctypes.c_uint32), ('thermal_celsius', ctypes.c_int32 * 16), ('thermal_crit_c', ctypes.c_int32),
        ('swap_total_mb', ctypes.c_uint64), ('swap_free_mb', ctypes.c_uint64),
    ]

class JarvisPolicyEntry(ctypes.Structure):
    _fields_ = [
        ('pattern', ctypes.c_ubyte * 128), ('tier', ctypes.c_uint32),
        ('ratelimit_per_min', ctypes.c_uint32), ('path_prefix', ctypes.c_ubyte * 256),
    ]

class JarvisPolicyCheck(ctypes.Structure):
    _fields_ = [
        ('server', ctypes.c_ubyte * 128), ('tool', ctypes.c_ubyte * 128),
        ('path', ctypes.c_ubyte * 256), ('tier', ctypes.c_uint32), ('allowed', ctypes.c_uint32),
    ]

IOC_STATUS = _ioc(_IOC_READ, 1, ctypes.sizeof(JarvisStatus))
IOC_SYSMON = _ioc(_IOC_READ, 10, ctypes.sizeof(JarvisSysmon))
IOC_POLICY_ADD = _ioc(_IOC_WRITE, 20, ctypes.sizeof(JarvisPolicyEntry))
IOC_POLICY_DEL = _ioc(_IOC_WRITE, 21, 128)
IOC_POLICY_CHECK = _ioc(_IOC_READ | _IOC_WRITE, 22, ctypes.sizeof(JarvisPolicyCheck))
IOC_POLICY_RESET = _ioc(_IOC_NONE, 23, 0)

def _fill_bytes(buf, text):
    ctypes.memset(buf, 0, len(buf))
    enc = text.encode('utf-8')[:len(buf) - 1]
    for i, b in enumerate(enc):
        buf[i] = b

def ioctl_sysmon(dev_path=DEV_PATH):
    fd = os.open(str(dev_path), os.O_RDWR)
    try:
        sm = JarvisSysmon()
        fcntl.ioctl(fd, IOC_SYSMON, sm, True)
        return {
            'cpu_load_1min': sm.cpu_load_1min,
            'thermal_celsius': [sm.thermal_celsius[i] for i in range(min(max(int(sm.thermal_count), 0), 16))],
        }
    except OSError:
        return None
    finally:
        os.close(fd)

def policy_add(pattern, tier, ratelimit_per_min=0, path_prefix='', dev_path=DEV_PATH):
    fd = os.open(str(dev_path), os.O_RDWR)
    try:
        entry = JarvisPolicyEntry()
        _fill_bytes(entry.pattern, pattern)
        entry.tier = tier
        entry.ratelimit_per_min = ratelimit_per_min
        if path_prefix:
            _fill_bytes(entry.path_prefix, path_prefix)
        fcntl.ioctl(fd, IOC_POLICY_ADD, entry, True)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)

def policy_del(pattern, dev_path=DEV_PATH):
    fd = os.open(str(dev_path), os.O_RDWR)
    try:
        buf = (ctypes.c_ubyte * 128)()
        _fill_bytes(buf, pattern)
        fcntl.ioctl(fd, IOC_POLICY_DEL, buf, True)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)

def policy_reset(dev_path=DEV_PATH):
    fd = os.open(str(dev_path), os.O_RDWR)
    try:
        fcntl.ioctl(fd, IOC_POLICY_RESET)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)
""",
        encoding="utf-8",
    )
    (root / "scripts/init_jarvis_policy.py").write_text("ADMIN_POLICIES = [('ShellMCP:run_command', 2, 10, '')]\n", encoding="utf-8")
    (root / "voice/__init__.py").write_text("", encoding="utf-8")
    (root / "voice/daemon.py").write_text("# clean daemon without 30s stub\n", encoding="utf-8")
    (root / "voice/echo_cancel.py").write_text("from . import __name__\n", encoding="utf-8")

    # F3: kernel/proactive/control.py
    (root / "kernel/proactive/__init__.py").write_text("", encoding="utf-8")
    (root / "kernel/proactive/control.py").write_text(
        """import sqlite3, time
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class AutonomyState:
    paused: bool
    stop_all: bool
    revision: int
    updated_at: float
    @property
    def can_run(self): return not self.paused and not self.stop_all

class AutonomyControl:
    def __init__(self, database_path, *, clock=time.time):
        self.db = Path(database_path)
        self._clock = clock
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db) as c:
            c.execute('CREATE TABLE IF NOT EXISTS autonomy_control (id INTEGER PRIMARY KEY, paused INTEGER, stop_all INTEGER, revision INTEGER, updated_at REAL)')
            c.execute('INSERT OR IGNORE INTO autonomy_control VALUES (1, 0, 0, 0, ?)', (self._clock(),))
    def get_state(self):
        with sqlite3.connect(self.db) as c:
            row = c.execute('SELECT paused, stop_all, revision, updated_at FROM autonomy_control WHERE id=1').fetchone()
        if row is None:
            return AutonomyState(False, False, 0, 0.0)
        return AutonomyState(bool(row[0]), bool(row[1]), int(row[2]), float(row[3]))
    def _set(self, paused=None, stop_all=None):
        st = self.get_state()
        np = st.paused if paused is None else paused
        ns = st.stop_all if stop_all is None else stop_all
        rev = st.revision + (1 if (np != st.paused or ns != st.stop_all) else 0)
        ts = self._clock()
        with sqlite3.connect(self.db) as c:
            c.execute('UPDATE autonomy_control SET paused=?, stop_all=?, revision=?, updated_at=? WHERE id=1', (int(np), int(ns), rev, ts))
        return AutonomyState(np, ns, rev, ts)
    def pause(self): return self._set(paused=True)
    def stop_all(self): return self._set(paused=False, stop_all=True)
    def resume(self): return self._set(paused=False, stop_all=False)
""",
        encoding="utf-8",
    )

    # F4: behavior_gate + contracts.json (retaining guarded 'configs' fallback alongside 'config')
    (root / "scripts/behavior_gate.py").write_text(
        "DIRS = ('config', 'configs', 'control', 'kernel')\n"
        "def source_digest(): return 'a' * 64\n",
        encoding="utf-8",
    )
    (root / "tests/behavior/contracts.json").write_text('{"schema_version": 1, "cases": [{"id": "PERMISSION-1", "expectation": "ok", "tests": ["tests/t.py::test_x"]}]}\n', encoding="utf-8")

    # F5: bin/askpass, bin/jarvis-askpass, control/privileged.py
    (root / "bin/askpass").write_text(
        """#!/usr/bin/env python3
import os, sys
if not os.environ.get('DISPLAY') and not os.environ.get('WAYLAND_DISPLAY'):
    sys.stderr.write('jarvis-askpass: failed initializing display dialog: no display\\n')
    sys.exit(1)
""",
        encoding="utf-8",
    )
    (root / "bin/askpass").chmod(0o755)
    (root / "bin/jarvis-askpass").symlink_to("askpass")
    (root / "control/privileged.py").write_text("import shutil\nASKPASS_BIN = shutil.which('jarvis-askpass') or 'bin/jarvis-askpass'\n", encoding="utf-8")

    # F6: harness, memory, control/cli, department tests
    (root / "harness/__init__.py").write_text("from .agent_orchestrator import AgentOrchestrator\n", encoding="utf-8")
    (root / "harness/agent_orchestrator.py").write_text("class AgentOrchestrator: pass\n", encoding="utf-8")
    (root / "control/cli.py").write_text("import voice\n", encoding="utf-8")
    (root / "memory/__init__.py").write_text("", encoding="utf-8")
    (root / "memory/skills.py").write_text("import inspect\ncheck = inspect.iscoroutinefunction\n", encoding="utf-8")
    (root / "department_agents/linkedin/tests/test_department.py").write_text("# clean department_agents test\n", encoding="utf-8")
    (root / "department_agents/memory/tests/test_memory_department.py").write_text("# clean memory dept test\n", encoding="utf-8")

    # F7 & F8 & F9: shell, widgets, systemd, bin, manifests, READMEs
    (root / "shell.qml").write_text("import Quickshell\nShellRoot {}\n", encoding="utf-8")
    (root / "shell/Theme.qml").write_text("// theme\n", encoding="utf-8")
    (root / "shell/Desktop.qml").write_text("// desktop\n", encoding="utf-8")
    (root / "shell/HudPreview.qml").write_text('property var p: Quickshell.shellPath("../widgets/backend.py")\n', encoding="utf-8")
    (root / "shell/launch.sh").write_text("#!/usr/bin/env bash\necho launch\n", encoding="utf-8")
    (root / "shell/README.md").write_text("# JARVIS Shell\nUses `shell/launch.sh`.\n", encoding="utf-8")
    (root / "bin/shell").symlink_to("../shell/launch.sh")
    (root / "bin/de").write_text("#!/usr/bin/env bash\necho de\n", encoding="utf-8")
    (root / "bin/de").chmod(0o755)
    (root / "bin/jarvis-de").symlink_to("de")
    for name in ("live-setup", "jarvis-lock"):
        (root / "bin" / name).write_text(f"#!/usr/bin/env bash\necho {name}\n", encoding="utf-8")
        (root / "bin" / name).chmod(0o755)
    (root / "display_server/hypr/lock.conf").write_text("# lock\n", encoding="utf-8")
    (root / "display_server/hypr/jarvis-desktop.lua").write_text(
        'hl.exec_cmd("/usr/bin/jarvis-de")\n', encoding="utf-8"
    )

    (root / "widgets/backend.py").write_text("ENTRY = 'shell/Desktop.qml'\n", encoding="utf-8")
    (root / "widgets/inspector/viewer.html").write_text("<html></html>\n", encoding="utf-8")
    (root / "widgets/README.md").write_text("# JARVIS Widgets\nRun `bin/jarvis widgets input`.\n", encoding="utf-8")
    (root / "scripts/mobile_wireless.py").write_text("# uses control/phone_control\n", encoding="utf-8")
    (root / "scripts/generate_task_event_contract.py").write_text("# writes widgets/TaskEventContract.js\n", encoding="utf-8")
    (root / "scripts/prepare_persona_release.py").write_text("# copies voice/ harness/ control/\n", encoding="utf-8")
    (root / "contracts/task-event-v1.json").write_text('{"$schema": "https://json-schema.org/draft/2020-12/schema"}\n', encoding="utf-8")

    (root / "shell/island/ReactiveModel.js").write_text("// reactive\n", encoding="utf-8")
    for directory, plugin_id, panel in (
        ("widgets", "jarvis.widgets", "Widgets.qml"),
        ("shell/island", "omarchy-dynamic-island", "Island.qml"),
        ("shell/orbit", "omarchy-ai.orbit", "OrbitOverlay.qml"),
        ("shell/vision_pip", "omarchy-ai.vision-pip", "VisionPip.qml"),
    ):
        (root / directory / panel).write_text("import QtQuick\nItem {}\n", encoding="utf-8")
        manifest = {"schemaVersion": 1, "id": plugin_id, "kinds": ["panel"], "entryPoints": {"panel": panel}}
        (root / directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "config/omarchy/plugins/omarchy-dynamic-island").symlink_to("../../../shell/island")

    (root / "systemd/shell.service").write_text("[Unit]\nDescription=JARVIS Shell\n[Service]\nExecStart=/usr/bin/true\n", encoding="utf-8")
    (root / "systemd/jarvis-shell.service").symlink_to("shell.service")
    (root / "systemd/os-speaker.service").write_text("[Unit]\nDescription=Speaker\n[Service]\nWorkingDirectory=%h/JARVIS-OS\nExecStart=/usr/bin/python3 -m voice.os_speaker # for JARVIS OS\n", encoding="utf-8")

    # F10: packaging
    (root / "packaging/PKGBUILD").write_text("pkgname=jarvis-desktop-environment\npkgver=1.0.0\n", encoding="utf-8")
    (root / "packaging/jarvis-de").write_text("#!/usr/bin/env bash\necho de\n", encoding="utf-8")
    (root / "packaging/jarvis-de.desktop").write_text("[Desktop Entry]\nName=JARVIS Desktop\nExec=/usr/bin/jarvis-de\n", encoding="utf-8")
    (root / "packaging/build-jarvis-de").write_text(
        """#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$(realpath -m -- "${JARVIS_PACKAGE_OUT:-$repo_dir/packaging/dist}")"
mkdir -p "$output_dir"
build_dir="$(mktemp -d)"
trap 'rm -rf -- "$build_dir"' EXIT
mkdir -p "$build_dir/session"
cd "$repo_dir"
cp --parents -aL bin/jarvis-de bin/live-setup bin/jarvis-lock display_server/hypr/lock.conf display_server/hypr/jarvis-desktop.lua systemd/jarvis-shell.service shell.qml shell widgets LICENSE "$build_dir/session/"
printf "%s\\n" "JARVIS-OS by JARVIS-OS Contributors." >"$build_dir/session/ATTRIBUTION.md"
tar --exclude='__pycache__' -C "$build_dir" -czf "$build_dir/jarvis-de-session.tar.gz" session
cp packaging/{PKGBUILD,jarvis-de,jarvis-de.desktop} "$build_dir/"
cd "$build_dir"
PKGDEST="$output_dir" makepkg "$@"
""",
        encoding="utf-8",
    )
    (root / "packaging/build-jarvis-de").chmod(0o755)
    (root / "packaging/vm/install-init").write_text("#!/bin/sh\necho /usr/lib/jarvis-de/shell.qml\n", encoding="utf-8")
    (root / "packaging/iso/voice/stage").write_text("#!/usr/bin/env bash\necho stage\n", encoding="utf-8")
    (root / "packaging/iso/voice/onboard").write_text("#!/usr/bin/env bash\necho onboard\n", encoding="utf-8")
    (root / "packaging/iso/voice/start-setup").write_text("#!/usr/bin/env bash\necho start\n", encoding="utf-8")
    (root / "packaging/iso/voice/projects").write_text("#!/usr/bin/env bash\necho projects\n", encoding="utf-8")
    (root / "packaging/iso/voice/setup.py").write_text("BASE = 'shell/Desktop.qml'\n", encoding="utf-8")
    (root / "packaging/iso/voice/Desktop.qml").write_text("import QtQuick\nItem {}\n", encoding="utf-8")
    (root / "packaging/iso/voice/hyprland.lua").write_text("-- clean\n", encoding="utf-8")

    # F11: docs/ISSUE_INVENTORY.md (ISS-01..ISS-24)
    issue_lines = ["# Issue Inventory\n\nAll fixes applied strictly within `/home/gopi/JARVIS-OS` (zero host OS edits).\n"]
    for i in range(1, 25):
        issue_lines.append(
            f"### ISS-{i:02d} Sample Verified Issue {i}\n"
            f"- **Severity**: HIGH\n"
            f"- **Affected Files**: `control/tools.py`\n"
            f"- **Observed Evidence**: Regression reproduced in unit test {i}.\n"
            f"- **Implemented Fix**: Fixed cleanly inside repo.\n"
            f"- **Verification**: `.venv/bin/python -m pytest -q` passed (exit 0).\n"
        )
    (root / "docs/ISSUE_INVENTORY.md").write_text("\n".join(issue_lines), encoding="utf-8")

    # F12: docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md
    (root / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        """# Omarchy 4.5.0 to JARVIS-OS Standalone ISO Roadmap

Cross-reference: see `docs/ISSUE_INVENTORY.md` for all R1 defect fixes.

## Subsystems Covered
`voice`, `control`, `memory`, `kernel`, `harness`, `shell`, `widgets`, `connectors`,
`department_agents`, `skills`, `skill_manifests`, `filesystem`, `learning`,
`youtube_brain`, `display_server`, `bin`, `systemd`, `scripts`, `config`, `contracts`, `packaging`.

## Omarchy 4.5.0 Layers
1. Kernel `/dev/jarvis`, `/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h`, `/etc/udev/rules.d/99-jarvis.rules`
2. Bootloader/initramfs/splash: `limine`, `mkinitcpio`, `plymouth` (`/etc/default/limine`, `/etc/mkinitcpio.conf`, `/etc/plymouth/plymouthd.conf`)
3. Display manager: `sddm`, `uwsm`, `/usr/share/omarchy/default/wayland-sessions/omarchy.desktop`
4. OS identity: `/etc/os-release`, `/usr/share/omarchy/etc-overrides/os-release` branding
5. Compositor: `hypr`, `/usr/share/omarchy/default/hypr` (`bootstrap.lua`)
6. Shell & launcher: `quickshell`, `shell.qml`, `owe`
7. Theming: `/usr/share/omarchy/bin/omarchy-theme-set`, `/usr/share/omarchy/default/themed` `.tpl`
8. Audio & voice: `wireplumber`, `voxtype`, `superwhisper`
9. Daemons & healer: `systemd`, `/etc/systemd/system/omarchy-healer.service`
10. Security & storage: `ufw`, `polkit`, `snapper`, `luks`
11. Updates & provisioning: `/usr/share/omarchy/bin/omarchy-update`, `omarchy-provision-hardware`, `omarchy-provision-owner`

## Standalone ISO Pipeline Stages
- Stage 1: `archiso` `profiledef.sh` and `airootfs`
- Stage 2: Offline mirror from `/usr/share/omarchy/install/omarchy-base.packages` and Python wheelhouse/venv
- Stage 3: Custom Arch packages `linux-jarvisos` and `jarvis-os-core`, `jarvis-os-shell`, `jarvis-os-voice`
- Stage 4: Bare-metal installer with `btrfs`, `luks`, `limine`, `snapper`
- Stage 5: First-boot `omarchy-provision` unified with `packaging/iso/voice/setup.py`
- Stage 6: `qemu` KVM + `ovmf` validation

## Implementation Phases
### Phase 0–4 Dependency Summary
All phases follow an acyclic DAG.

### Phase 0: Baseline Verification
- **Dependencies**: None
- **Verification Criteria**: `.venv/bin/python -m pytest -q` passes.

### Phase 1: Kernel & Package Split
- **Dependencies**: P0
- **Verification Criteria**: `makepkg` builds `linux-jarvisos` and `jarvis-os-*`.

#### Details for Phase 1
Sub-details for Phase 1 should not create a duplicate phase node.

### Phase 2: Shell, Theme & Compositor Integration
- **Dependencies**: Phase 1
- **Verification Criteria**: Quickshell + Hyprland smoke test passes.

### Phase 3: Bare-Metal Installer & Provisioning
- **Dependencies**: Phase 1, Phase 2
- **Verification Criteria**: LUKS2 + Btrfs + Snapper + Limine boot succeeds.

### Phase 4: Standalone Archiso & QEMU OVMF Gate
- **Dependencies**: Phase 3
- **Verification Criteria**: QEMU + OVMF ISO boot test passes.
""",
        encoding="utf-8",
    )
    return root


def _clone_repo(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, symlinks=True)
    return dst


def test_self_positive_synthetic_repo_passes_all_validators(tmp_path: Path) -> None:
    repo = _build_synthetic_repo(tmp_path / "pos_repo")
    header = repo / "jarvis_uapi.h"
    validate_policy_and_security(repo).assert_ok()
    validate_kernel_abi(repo, header).assert_ok()
    validate_autonomy_control(repo).assert_ok()
    validate_parsing_and_gate_config(repo).assert_ok()
    validate_askpass_and_privileged(repo).assert_ok()
    validate_runtime_modules(repo).assert_ok()
    validate_post_refactor_paths_and_qml(repo).assert_ok()
    validate_no_path_leaks(repo, include_readmes=True).assert_ok()
    validate_systemd_units(repo).assert_ok()
    validate_configs_and_toml(repo).assert_ok()
    validate_no_broken_symlinks(repo).assert_ok()
    validate_agents_claude_sync(repo).assert_ok()
    validate_no_stray_root_files(repo).assert_ok()
    validate_shell_plugin_consistency(repo).assert_ok()
    validate_readme_docs(repo).assert_ok()
    validate_bash_syntax(repo).assert_ok()
    validate_python_ast(repo).assert_ok()
    validate_packaging_vm_iso(repo).assert_ok()
    run_build_jarvis_de_dry_run(repo, tmp_path / "pkg_work").assert_ok()
    validate_issue_inventory(repo).assert_ok()
    validate_issue_inventory_traceability(repo).assert_ok()
    validate_roadmap_rubric(repo, check_live_host=False).assert_ok()


def test_self_negative_f1_policy_single_arg_and_tier3_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")

    bad1 = _clone_repo(pos, tmp_path / "bad_single_arg")
    (bad1 / "control/tools.py").write_text(
        (bad1 / "control/tools.py").read_text(encoding="utf-8").replace(
            "if args:\n            texts.extend(self._arg_strings(args))",
            "pass",
        ),
        encoding="utf-8",
    )
    assert not validate_policy_and_security(bad1).ok

    bad2 = _clone_repo(pos, tmp_path / "bad_tier3")
    (bad2 / "control/tools.py").write_text(
        (bad2 / "control/tools.py").read_text(encoding="utf-8").replace(
            "if tier >= TIER_FORBIDDEN:\n                raise Denied(f'forbidden: {tool_name}')",
            "if tier >= TIER_DANGEROUS:\n                raise NeedsConfirmation(tool_name)",
        ),
        encoding="utf-8",
    )
    assert not validate_policy_and_security(bad2).ok

    # Confirm-before-forbidden precedence bug (matching live control/tools.py:108-117 regression)
    bad3 = _clone_repo(pos, tmp_path / "bad_confirm_precedence")
    (bad3 / "control/tools.py").write_text(
        (bad3 / "control/tools.py").read_text(encoding="utf-8").replace(
            """        tier = None
        if tool_name:
            tier = get_admin_tier(tool_name, args)
            if tier >= TIER_FORBIDDEN:
                raise Denied(f'forbidden: {tool_name}')
        for pat in self.config.confirm_patterns:
            for t in texts:
                if re.search(pat, t, re.IGNORECASE):
                    raise NeedsConfirmation(description or t)""",
            """        for pat in self.config.confirm_patterns:
            for t in texts:
                if re.search(pat, t, re.IGNORECASE):
                    raise NeedsConfirmation(description or t)
        tier = None
        if tool_name:
            tier = get_admin_tier(tool_name, args)
            if tier >= TIER_FORBIDDEN:
                raise Denied(f'forbidden: {tool_name}')""",
        ),
        encoding="utf-8",
    )
    assert not validate_policy_and_security(bad3).ok


def test_self_negative_f2_kernel_abi_collision_and_zero_ioctl_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad1 = _clone_repo(pos, tmp_path / "bad_nr23")
    (bad1 / "kernel/jarvis_dev.py").write_text(
        (bad1 / "kernel/jarvis_dev.py").read_text(encoding="utf-8").replace(
            "IOC_POLICY_RESET = _ioc(_IOC_NONE, 23, 0)",
            "IOC_POLICY_SET_RULE = _ioc(_IOC_WRITE, 23, 400)",
        ),
        encoding="utf-8",
    )
    assert not validate_kernel_abi(bad1, bad1 / "jarvis_uapi.h").ok

    bad2 = _clone_repo(pos, tmp_path / "bad_zero_ret")
    (bad2 / "kernel/jarvis_dev.py").write_text(
        (bad2 / "kernel/jarvis_dev.py").read_text(encoding="utf-8").replace(
            "fcntl.ioctl(fd, IOC_POLICY_DEL, buf, True)\n        return True",
            "if fcntl.ioctl(fd, IOC_POLICY_DEL, buf, True):\n            return True\n        return False",
        ),
        encoding="utf-8",
    )
    assert not validate_kernel_abi(bad2, bad2 / "jarvis_uapi.h").ok

    # Wrong JarvisPolicyEntry sizeof (396 != 392) with hardcoded IOC_POLICY_ADD
    bad3 = _clone_repo(pos, tmp_path / "bad_entry_size")
    (bad3 / "kernel/jarvis_dev.py").write_text(
        (bad3 / "kernel/jarvis_dev.py").read_text(encoding="utf-8")
        .replace("('path_prefix', ctypes.c_ubyte * 256)", "('path_prefix', ctypes.c_ubyte * 260)")
        .replace("IOC_POLICY_ADD = _ioc(_IOC_WRITE, 20, ctypes.sizeof(JarvisPolicyEntry))", "IOC_POLICY_ADD = _ioc(_IOC_WRITE, 20, 392)"),
        encoding="utf-8",
    )
    assert not validate_kernel_abi(bad3, bad3 / "jarvis_uapi.h").ok

    # Wrong JarvisSysmon internal field layout (same 120B size) & unclamped thermal_count
    bad4 = _clone_repo(pos, tmp_path / "bad_sysmon_clamp")
    (bad4 / "kernel/jarvis_dev.py").write_text(
        (bad4 / "kernel/jarvis_dev.py").read_text(encoding="utf-8").replace(
            "range(min(max(int(sm.thermal_count), 0), 16))",
            "range(sm.thermal_count)",
        ),
        encoding="utf-8",
    )
    assert not validate_kernel_abi(bad4, bad4 / "jarvis_uapi.h").ok

    # policy_add writes slice without zero-clearing dirty buffer
    bad5 = _clone_repo(pos, tmp_path / "bad_dirty_buf")
    (bad5 / "kernel/jarvis_dev.py").write_text(
        (bad5 / "kernel/jarvis_dev.py").read_text(encoding="utf-8").replace(
            "_fill_bytes(entry.pattern, pattern)",
            "for i, b in enumerate(pattern.encode('utf-8')): entry.pattern[i] = b",
        ),
        encoding="utf-8",
    )
    assert not validate_kernel_abi(bad5, bad5 / "jarvis_uapi.h").ok


def test_self_negative_f3_autonomy_missing_return_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_autonomy")
    (bad / "kernel/proactive/control.py").write_text(
        (bad / "kernel/proactive/control.py").read_text(encoding="utf-8").replace(
            "return AutonomyState(bool(row[0]), bool(row[1]), int(row[2]), float(row[3]))",
            "pass",
        ),
        encoding="utf-8",
    )
    assert not validate_autonomy_control(bad).ok


def test_self_negative_f4_parsing_configs_typo_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_reqs")
    (bad / "requirements-dev.txt").write_text("-r configs/parsing-requirements.txt\n", encoding="utf-8")
    assert not validate_parsing_and_gate_config(bad).ok


def test_self_negative_f5_askpass_g0pi_and_bash_error_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_askpass")
    (bad / "bin/askpass").write_text('#!/usr/bin/env bash\n"exec" "/home/g0pi/JARVIS OS/.venv/bin/python" "$0"\nimport sys\n', encoding="utf-8")
    assert not validate_askpass_and_privileged(bad).ok


def test_self_negative_f6_harness_and_deprecation_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_harness")
    (bad / "harness/__init__.py").write_text("from harness.agent_orchestrator import AgentOrchestrator\n", encoding="utf-8")
    (bad / "memory/skills.py").write_text("import asyncio\ncheck = asyncio.iscoroutinefunction\n", encoding="utf-8")
    (bad / "pytest.ini").write_text("[pytest]\ntestpaths = tests tests_e2e\n", encoding="utf-8")
    res = validate_runtime_modules(bad)
    assert not res.ok and len(res.errors) >= 3


def test_self_negative_f7_qml_broken_backend_path_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_qml")
    (bad / "shell/HudPreview.qml").write_text('property var p: Quickshell.shellPath("widgets/backend.py")\n', encoding="utf-8")
    assert not validate_post_refactor_paths_and_qml(bad).ok


def test_self_negative_f8_systemd_g0pi_and_space_leak_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_systemd")
    (bad / "systemd/os-speaker.service").write_text(
        '[Unit]\nDescription=Speaker\n[Service]\nWorkingDirectory=/home/g0pi/JARVIS OS\nCPUAffinity=4-11\nExecStart="/home/g0pi/JARVIS OS/.venv/bin/python" -m voice.os_speaker\n',
        encoding="utf-8",
    )
    assert not validate_no_path_leaks(bad).ok
    assert not validate_systemd_units(bad).ok

    # Root script leak also caught
    bad_root = _clone_repo(pos, tmp_path / "bad_root_sh")
    (bad_root / "run.sh").write_text('#!/usr/bin/env bash\ncd "/home/g0pi/JARVIS OS"\n', encoding="utf-8")
    assert not validate_no_path_leaks(bad_root).ok


def test_source_checks_distinguish_generated_roots_from_nested_sources(tmp_path: Path) -> None:
    for name in (".release-test-home.abc", ".ci-verify"):
        scratch = tmp_path / name
        scratch.mkdir()
        (scratch / "dependency.py").write_text("invalid python!")
        (scratch / "link").symlink_to("missing")
    validate_python_ast(tmp_path).assert_ok()
    validate_no_broken_symlinks(tmp_path).assert_ok()

    source = tmp_path / "skills" / ".release-test-home.abc"
    source.mkdir(parents=True)
    (source / "bad.py").write_text("invalid python!")
    (source / "link").symlink_to("missing")
    assert not validate_python_ast(tmp_path).ok
    assert not validate_no_broken_symlinks(tmp_path).ok


def test_self_negative_f9_broken_symlink_cse_os_and_stray_flag_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_hygiene")
    (bad / "skills/broken").symlink_to("does_not_exist")
    (bad / "AGENTS.md").write_text("# CSE-OS — Agent Instructions\n", encoding="utf-8")
    (bad / " kernel_setup_done.flag").write_text("1", encoding="utf-8")
    assert not validate_no_broken_symlinks(bad).ok
    assert not validate_agents_claude_sync(bad).ok
    assert not validate_no_stray_root_files(bad).ok

    bad_md = _clone_repo(pos, tmp_path / "bad_stray_md")
    (bad_md / "EXPLORE_summary.md").write_text("# Stray\n", encoding="utf-8")
    assert not validate_no_stray_root_files(bad_md).ok

    bad_deadcodes = _clone_repo(pos, tmp_path / "bad_deadcodes")
    (bad_deadcodes / "deadcodes").mkdir()
    assert not validate_no_stray_root_files(bad_deadcodes).ok

    bad_teamwork = _clone_repo(pos, tmp_path / "bad_teamwork")
    (bad_teamwork / ".agents" / "teamwork").mkdir(parents=True)
    assert not validate_no_stray_root_files(bad_teamwork).ok


def test_self_negative_f9_plugin_id_mismatch_caught(tmp_path: Path) -> None:
    repo = _build_synthetic_repo(tmp_path / "repo")
    manifest = repo / "shell/island/manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["id"] = "omarchy-jarvis-island"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    assert not validate_shell_plugin_consistency(repo).ok


def test_self_negative_f9_misdirected_plugin_alias_caught(tmp_path: Path) -> None:
    repo = _build_synthetic_repo(tmp_path / "repo")
    alias = repo / "config/omarchy/plugins/omarchy-dynamic-island"
    alias.unlink()
    alias.symlink_to("../../../shell/orbit")
    assert not validate_shell_plugin_consistency(repo).ok


@pytest.mark.parametrize("asset", ["widgets/manifest.json", "shell/orbit/manifest.json", "shell/vision_pip/VisionPip.qml"])
def test_self_negative_f9_missing_plugin_asset_caught(tmp_path: Path, asset: str) -> None:
    repo = _build_synthetic_repo(tmp_path / "repo")
    (repo / asset).unlink()
    assert not validate_shell_plugin_consistency(repo).ok


def test_self_negative_f10_packaging_broken_symlink_and_cse_os_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_pkg")
    (bad / "packaging/build-jarvis-de").write_text(
        (bad / "packaging/build-jarvis-de").read_text(encoding="utf-8")
        .replace("cp --parents -aL", "cp --parents -a")
        .replace("JARVIS-OS by JARVIS-OS Contributors.", "CSE-OS by CSE-OS Contributors."),
        encoding="utf-8",
    )
    assert not validate_packaging_vm_iso(bad).ok
    assert not run_build_jarvis_de_dry_run(bad, tmp_path / "bad_pkg_work").ok

    # Un-dereferenced symlink pointing to an existing host file is ALSO caught
    host_target = tmp_path / "host_only_file.txt"
    host_target.write_text("host\n", encoding="utf-8")
    bad_abs = _clone_repo(pos, tmp_path / "bad_pkg_abs_link")
    (bad_abs / "shell/abs_link.qml").symlink_to(host_target)
    (bad_abs / "packaging/build-jarvis-de").write_text(
        (bad_abs / "packaging/build-jarvis-de").read_text(encoding="utf-8")
        .replace("cp --parents -aL", "cp --parents -a"),
        encoding="utf-8",
    )
    assert not run_build_jarvis_de_dry_run(bad_abs, tmp_path / "bad_abs_work").ok


def test_self_negative_f10_packaging_rejects_bundled_desktop(tmp_path: Path) -> None:
    repo = _build_synthetic_repo(tmp_path / "repo")
    script = repo / "packaging/build-jarvis-de"
    script.write_text(
        script.read_text(encoding="utf-8").replace("cp --parents -aL", "cp --parents -aL config/omarchy"),
        encoding="utf-8",
    )
    result = run_build_jarvis_de_dry_run(repo, tmp_path / "pkg_work")
    assert any("Unexpected desktop configuration" in error for error in result.errors)


def test_self_negative_f11_inventory_missing_issue_placeholder_and_bad_path_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    bad = _clone_repo(pos, tmp_path / "bad_inv")
    inv = bad / "docs/ISSUE_INVENTORY.md"
    txt = inv.read_text(encoding="utf-8")
    # Remove ISS-24, add TBD, and cite nonexistent active path
    txt = txt.split("### ISS-24")[0] + "\n- **Notes**: TBD `control/ghost_module.py`\n"
    inv.write_text(txt, encoding="utf-8")
    assert not validate_issue_inventory(bad).ok
    assert not validate_issue_inventory_traceability(bad).ok

    # Bypass 1: "folder" must NOT trigger "old" word-boundary suppression
    bad_wb = _clone_repo(pos, tmp_path / "bad_inv_wb")
    (bad_wb / "docs/ISSUE_INVENTORY.md").write_text(
        (bad_wb / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
        + "\n- **Notes**: Active folder contains `control/totally_fake_file.py`\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory_traceability(bad_wb).ok

    # Bypass 2: Replaced A -> B where B does not exist must fail
    bad_arrow = _clone_repo(pos, tmp_path / "bad_inv_arrow")
    (bad_arrow / "docs/ISSUE_INVENTORY.md").write_text(
        (bad_arrow / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
        + "\n- **Implemented Fix**: Replaced `ui/JarvisTheme.qml` -> `shell/NonExistent.qml`\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory_traceability(bad_arrow).ok

    # Bypass 3: Backticked `TBD` inside markdown table row must fail
    bad_tbd = _clone_repo(pos, tmp_path / "bad_inv_tbd")
    (bad_tbd / "docs/ISSUE_INVENTORY.md").write_text(
        (bad_tbd / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
        + "\n| ISS-25 | HIGH | `control/tools.py` | error | fix | verified: `TBD` |\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory(bad_tbd).ok

    # Bypass 4: Trailing ## Appendix must not satisfy missing Verification in ### ISS-24
    bad_bleed = _clone_repo(pos, tmp_path / "bad_inv_bleed")
    base_txt = (bad_bleed / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
    head, tail = base_txt.split("### ISS-24")
    tail_no_ver = "\n".join(ln for ln in tail.splitlines() if "Verification" not in ln)
    (bad_bleed / "docs/ISSUE_INVENTORY.md").write_text(
        head + "### ISS-24" + tail_no_ver + "\n## Appendix\nFull suite pytest passed (exit 0).\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory(bad_bleed).ok

    # Bypass 5 (J6): Trailing H3 ### Appendix must also terminate ### ISS-24 block
    bad_h3_bleed = _clone_repo(pos, tmp_path / "bad_inv_h3_bleed")
    (bad_h3_bleed / "docs/ISSUE_INVENTORY.md").write_text(
        head + "### ISS-24" + tail_no_ver + "\n### Appendix\nFull suite pytest passed.\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory(bad_h3_bleed).ok

    # Bypass 6 (J9): Bare word "passed" in Observed Evidence must not satisfy missing Verification
    bad_j9 = _clone_repo(pos, tmp_path / "bad_inv_j9")
    tail_j9 = tail_no_ver.replace(
        "Regression reproduced in unit test 24.",
        "Failure passed silently without error.",
    )
    (bad_j9 / "docs/ISSUE_INVENTORY.md").write_text(head + "### ISS-24" + tail_j9, encoding="utf-8")
    assert not validate_issue_inventory(bad_j9).ok

    # Bypass 7 (J7): Backticked arrow (`foo -> bar`) must not exempt nonexistent active path
    bad_j7 = _clone_repo(pos, tmp_path / "bad_inv_j7")
    (bad_j7 / "docs/ISSUE_INVENTORY.md").write_text(
        (bad_j7 / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
        + "\n- **Affected Files**: `control/fake_ghost.py` (see `foo -> bar`)\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory_traceability(bad_j7).ok

    # Bypass 8 (J8): Bare "(removed)" on RHS of A -> B must not exempt nonexistent RHS target
    bad_j8 = _clone_repo(pos, tmp_path / "bad_inv_j8")
    (bad_j8 / "docs/ISSUE_INVENTORY.md").write_text(
        (bad_j8 / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
        + "\n- **Notes**: `ui/old.qml` -> `control/fake_target.py` (removed)\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory_traceability(bad_j8).ok

    # Positive counterpart for J8: explicit "subsequently removed" on RHS is allowed
    good_j8 = _clone_repo(pos, tmp_path / "good_inv_j8")
    (good_j8 / "docs/ISSUE_INVENTORY.md").write_text(
        (good_j8 / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
        + "\n- **Notes**: `ui/old.qml` -> `control/fake_target.py` (subsequently removed)\n",
        encoding="utf-8",
    )
    validate_issue_inventory_traceability(good_j8).assert_ok()


def test_self_negative_f12_roadmap_missing_layer_cyclic_dag_and_hallucination_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")

    # 1. Missing Omarchy layer & ISO stage (also test Layer 8 missing dictation while wireplumber present)
    bad_cov = _clone_repo(pos, tmp_path / "bad_rm_cov")
    rm1 = bad_cov / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm1.write_text(
        rm1.read_text(encoding="utf-8").replace("plymouth", "bootsplash").replace("ovmf", "bios"),
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_cov, check_live_host=False).ok

    bad_l8 = _clone_repo(pos, tmp_path / "bad_rm_l8")
    rm_l8 = bad_l8 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_l8.write_text(
        rm_l8.read_text(encoding="utf-8").replace("voxtype", "dictation").replace("superwhisper", "whisper"),
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_l8, check_live_host=False).ok

    # 2. Cyclic DAG
    bad_dag = _clone_repo(pos, tmp_path / "bad_rm_dag")
    rm2 = bad_dag / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm2.write_text(
        rm2.read_text(encoding="utf-8").replace("- **Dependencies**: P0", "- **Dependencies**: Phase 2"),
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_dag, check_live_host=False).ok

    # 3. Hallucinated current-state paths (ui/JarvisDesktop.qml, "holds" word-boundary, build/archiso/-> bypass)
    bad_path = _clone_repo(pos, tmp_path / "bad_rm_path")
    rm3 = bad_path / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm3.write_text(
        rm3.read_text(encoding="utf-8")
        + "\n## Current Files\n"
        + "- Existing file `ui/JarvisTheme.qml` holds colors.\n"
        + "- Existing file `ui/JarvisDesktop.qml` is active.\n"
        + "- Build `ui/JarvisTheme.qml` into `archiso` -> `/usr/share/omarchy/fake/path`\n",
        encoding="utf-8",
    )
    res3 = validate_roadmap_rubric(bad_path, check_live_host=False)
    assert not res3.ok and len(res3.errors) >= 3

    # 4. Prose-only subsystem word ("we control") without path token must fail, and backticked `TBD` in field must fail
    bad_prose = _clone_repo(pos, tmp_path / "bad_rm_prose")
    rm4 = bad_prose / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm4.write_text(
        rm4.read_text(encoding="utf-8")
        .replace("`control`,", "we control,")
        .replace("Quickshell + Hyprland smoke test passes.", "`TBD`"),
        encoding="utf-8",
    )
    res4 = validate_roadmap_rubric(bad_prose, check_live_host=False)
    assert not res4.ok and any("control" in e for e in res4.errors) and any("TBD" in e for e in res4.errors)

    # 5. J2b: Fake /usr/share/omarchy subpath must fail under BOTH check_live_host=True and False
    bad_j2b = _clone_repo(pos, tmp_path / "bad_rm_j2b")
    rm_j2b = bad_j2b / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_j2b.write_text(
        rm_j2b.read_text(encoding="utf-8")
        + "\n- Active file `/usr/share/omarchy/fake/nonexistent/path` is used.\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_j2b, check_live_host=False).ok
    assert not validate_roadmap_rubric(bad_j2b, check_live_host=True).ok

    # 6. J3k: Replaced LHS -> fake kernel path RHS must fail under BOTH check_live_host=True and False
    bad_j3k = _clone_repo(pos, tmp_path / "bad_rm_j3k")
    rm_j3k = bad_j3k / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_j3k.write_text(
        rm_j3k.read_text(encoding="utf-8")
        + "\n- Replaced `ui/JarvisTheme.qml` -> `/usr/lib/modules/7.3.7-3-jarvisos1.0/fake_vmlinuz`\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_j3k, check_live_host=False).ok
    assert not validate_roadmap_rubric(bad_j3k, check_live_host=True).ok

    # 7. J3c: Replaced LHS -> omarchy-healer@.service RHS must fail
    bad_j3c = _clone_repo(pos, tmp_path / "bad_rm_j3c")
    rm_j3c = bad_j3c / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_j3c.write_text(
        rm_j3c.read_text(encoding="utf-8")
        + "\n- Replaced `systemd/shell.service` -> `omarchy-healer@.service`\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_j3c, check_live_host=False).ok
    assert not validate_roadmap_rubric(bad_j3c, check_live_host=True).ok

    # 8. J7b: Backticked arrow in roadmap must not exempt fake active repo path
    bad_j7b = _clone_repo(pos, tmp_path / "bad_rm_j7b")
    rm_j7b = bad_j7b / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_j7b.write_text(
        rm_j7b.read_text(encoding="utf-8")
        + "\n- Active `control/fake_ghost.py` (see `foo -> bar`)\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_j7b, check_live_host=False).ok

    # 9. K6: Historical verb in table column 2 must not exempt unrelated fake path in column 1 (no arrow)
    bad_k6 = _clone_repo(pos, tmp_path / "bad_rm_k6")
    rm_k6 = bad_k6 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_k6.write_text(
        rm_k6.read_text(encoding="utf-8")
        + "\n| Path | Notes |\n|---|---|\n| `control/fake_table.py` | Removed `shell/old.qml` |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_k6, check_live_host=False).ok

    # 10. Bare A -> B without historical verb (bullet or table row) must still fail
    bad_bare_arrow = _clone_repo(pos, tmp_path / "bad_rm_bare_arrow")
    rm_bare = bad_bare_arrow / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_bare.write_text(
        rm_bare.read_text(encoding="utf-8")
        + "\n- `ui/JarvisTheme.qml` -> `shell/Theme.qml`\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_bare_arrow, check_live_host=False).ok

    bad_tbl_no_verb = _clone_repo(pos, tmp_path / "bad_rm_tbl_no_verb")
    rm_tbl_nv = bad_tbl_no_verb / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm_tbl_nv.write_text(
        rm_tbl_nv.read_text(encoding="utf-8")
        + "\n| Migration | Status |\n|---|---|\n| `ui/JarvisTheme.qml` -> `shell/Theme.qml` | Active usage |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_tbl_no_verb, check_live_host=False).ok


def test_self_positive_f11_subheadings_and_f12_migrated_table_rows(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos_r4")
    inv = pos / "docs/ISSUE_INVENTORY.md"
    inv_txt = inv.read_text(encoding="utf-8")
    h4_iss01 = (
        "### ISS-01 Sample Verified Issue 1\n"
        "- **Severity**: HIGH\n"
        "#### Affected Files\n"
        "- `control/tools.py`\n"
        "#### Observed Evidence\n"
        "Reproduced in unit test 1.\n"
        "#### Implemented Fix\n"
        "Fixed cleanly inside repo.\n"
        "#### Verification\n"
        "`.venv/bin/python -m pytest -q` passed (exit 0).\n"
    )
    h3_iss02 = (
        "## ISS-02 Sample Verified Issue 2\n"
        "- **Severity**: HIGH\n"
        "### Affected Files\n"
        "- `control/tools.py`\n"
        "### Observed Evidence\n"
        "Reproduced in unit test 2.\n"
        "### Implemented Fix\n"
        "Fixed cleanly inside repo.\n"
        "### Verification\n"
        "`.venv/bin/python -m pytest -q` passed (exit 0).\n"
    )
    inv.write_text(
        h4_iss01 + "\n" + h3_iss02 + "\n" + inv_txt[inv_txt.index("### ISS-03") :],
        encoding="utf-8",
    )
    validate_issue_inventory(pos).assert_ok()
    validate_issue_inventory_traceability(pos).assert_ok()

    # J6 still fails even when earlier issues use deeper subheadings
    bad_j6 = _clone_repo(pos, tmp_path / "bad_j6_with_h4")
    head, tail = (bad_j6 / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8").split("### ISS-24")
    tail_nv = "\n".join(ln for ln in tail.splitlines() if "Verification" not in ln)
    (bad_j6 / "docs/ISSUE_INVENTORY.md").write_text(
        head + "### ISS-24" + tail_nv + "\n### Appendix\nFull suite pytest passed.\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory(bad_j6).ok

    # FP4 (Migrated A -> B) and migration table row with historical verb in column 2 pass
    rm = pos / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    rm.write_text(
        rm.read_text(encoding="utf-8")
        + "\n## Legacy Path Migrations\n"
        + "- Migrated `ui/JarvisDesktop.qml` -> `shell/Desktop.qml`\n"
        + "\n| Path Migration | Status |\n|---|---|\n"
        + "| `ui/JarvisTheme.qml` -> `shell/Theme.qml` | Replaced old theme path |\n",
        encoding="utf-8",
    )
    validate_roadmap_rubric(pos, check_live_host=False).assert_ok()


def test_self_run_e2e_parses_stdout_before_trailing_stderr_error() -> None:
    from tests_e2e.run_e2e import _parse_pytest_counts

    stdout_only = "================ 14 passed in 1.21s ================\n"
    combined = stdout_only + "Some cleanup warning: error closing fd\n"
    assert _parse_pytest_counts(stdout_only) == {
        "passed": 14,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "xfailed": 0,
        "total": 14,
    }
    assert _parse_pytest_counts(combined)["passed"] == 14


def test_self_positive_inventory_nested_subheadings_and_j6_boundary(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    base_txt = (pos / "docs/ISSUE_INVENTORY.md").read_text(encoding="utf-8")
    tail_from_iss02 = base_txt[base_txt.index("### ISS-02"):]

    # 1. ### ISS-01 with #### subheadings must pass
    pos_h4 = _clone_repo(pos, tmp_path / "pos_h4")
    h4_iss01 = (
        "### ISS-01 Sample Verified Issue 1\n"
        "- **Severity**: HIGH\n"
        "#### Affected Files\n"
        "- `control/tools.py`\n"
        "#### Observed Evidence\n"
        "Regression reproduced.\n"
        "#### Implemented Fix\n"
        "Fixed cleanly.\n"
        "#### Verification\n"
        "`.venv/bin/python -m pytest -q` passed (exit 0).\n"
    )
    (pos_h4 / "docs/ISSUE_INVENTORY.md").write_text(h4_iss01 + "\n" + tail_from_iss02, encoding="utf-8")
    validate_issue_inventory(pos_h4).assert_ok()
    validate_issue_inventory_traceability(pos_h4).assert_ok()

    # 2. ## ISS-01 with ### subheadings must pass
    pos_h3 = _clone_repo(pos, tmp_path / "pos_h3")
    h3_iss01 = (
        "## ISS-01 Sample Verified Issue 1\n"
        "- **Severity**: HIGH\n"
        "### Affected Files\n"
        "- `control/tools.py`\n"
        "### Observed Evidence\n"
        "Regression reproduced.\n"
        "### Implemented Fix\n"
        "Fixed cleanly.\n"
        "### Verification\n"
        "`.venv/bin/python -m pytest -q` passed (exit 0).\n"
    )
    (pos_h3 / "docs/ISSUE_INVENTORY.md").write_text(h3_iss01 + "\n" + tail_from_iss02, encoding="utf-8")
    validate_issue_inventory(pos_h3).assert_ok()
    validate_issue_inventory_traceability(pos_h3).assert_ok()

    # 3. J6: ### Appendix after ### ISS-24 (same heading depth) still terminates ISS-24
    bad_j6 = _clone_repo(pos, tmp_path / "bad_j6")
    head, tail = base_txt.split("### ISS-24")
    tail_nv = "\n".join(ln for ln in tail.splitlines() if "Verification" not in ln)
    (bad_j6 / "docs/ISSUE_INVENTORY.md").write_text(
        head + "### ISS-24" + tail_nv + "\n### Appendix\nFull suite pytest passed.\n",
        encoding="utf-8",
    )
    assert not validate_issue_inventory(bad_j6).ok


def test_self_positive_roadmap_migrated_verb_and_table_scoping_with_k6_caught(tmp_path: Path) -> None:
    pos = _build_synthetic_repo(tmp_path / "pos")
    base_rm = (pos / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").read_text(encoding="utf-8")

    # 1. FP4: Migrated A -> B passes cleanly
    pos_migrated = _clone_repo(pos, tmp_path / "pos_migrated")
    (pos_migrated / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm + "\n- Migrated `ui/JarvisDesktop.qml` -> `shell/Desktop.qml`\n",
        encoding="utf-8",
    )
    validate_roadmap_rubric(pos_migrated, check_live_host=False).assert_ok()

    # 2. Migration table row with historical verb in column 2 passes
    pos_tbl = _clone_repo(pos, tmp_path / "pos_tbl")
    (pos_tbl / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Path Migration | Status |\n"
        + "|---|---|\n"
        + "| `ui/JarvisTheme.qml` -> `shell/Theme.qml` | Replaced old theme path |\n",
        encoding="utf-8",
    )
    validate_roadmap_rubric(pos_tbl, check_live_host=False).assert_ok()

    # 3. Bare A -> B without historical verb still fails
    bad_bare = _clone_repo(pos, tmp_path / "bad_bare")
    (bad_bare / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm + "\n- `ui/JarvisTheme.qml` -> `shell/Theme.qml`\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_bare, check_live_host=False).ok

    # 4. K6: Fake path in column 1 must NOT be exempted by Removed in column 2
    bad_k6 = _clone_repo(pos, tmp_path / "bad_k6")
    (bad_k6 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Path | Notes |\n"
        + "|---|---|\n"
        + "| `control/fake_table.py` | Removed `shell/old.qml` |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_k6, check_live_host=False).ok

    # 5. Unrelated fake path in column 3 must still fail even when col 1 has A -> B and col 2 has Replaced
    bad_col3 = _clone_repo(pos, tmp_path / "bad_col3")
    (bad_col3 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Migration | Status | Active Target |\n"
        + "|---|---|---|\n"
        + "| `ui/JarvisTheme.qml` -> `shell/Theme.qml` | Replaced old theme path | `control/fake_col3.py` |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_col3, check_live_host=False).ok

    # 6. Fake RHS in migration table row must still fail
    bad_rhs_tbl = _clone_repo(pos, tmp_path / "bad_rhs_tbl")
    (bad_rhs_tbl / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Migration | Status |\n"
        + "|---|---|\n"
        + "| `ui/JarvisTheme.qml` -> `control/fake_ghost.py` | Replaced old theme path |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_rhs_tbl, check_live_host=False).ok

    # 7. K2: Multi-clause prose line must NOT bleed historical verb from clause 2 onto active fake path in clause 1
    bad_k2 = _clone_repo(pos, tmp_path / "bad_rm_k2")
    (bad_k2 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm + "\n- Active `control/fake_ghost.py` — replaced `ui/old.qml` -> `shell/Theme.qml`\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_k2, check_live_host=False).ok

    # 8. K3: Chained arrow A -> B -> C must NOT exempt fake intermediate target B
    bad_k3 = _clone_repo(pos, tmp_path / "bad_rm_k3")
    (bad_k3 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm + "\n- Replaced `ui/old.qml` -> `control/fake_middle.py` -> `shell/Theme.qml`\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_k3, check_live_host=False).ok

    # 9. Positive counterparts: em-dash label/passive wording and subsequently-removed mid-chain stay valid
    pos_clauses = _clone_repo(pos, tmp_path / "pos_clauses")
    (pos_clauses / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n- **Theme Migration** — Replaced `ui/JarvisTheme.qml` -> `shell/Theme.qml`\n"
        + "- `ui/JarvisTheme.qml` — replaced by `shell/Theme.qml`\n"
        + "- Replaced `ui/old.qml` -> `ui/mid.qml` (subsequently removed) -> `shell/Theme.qml`\n",
        encoding="utf-8",
    )
    validate_roadmap_rubric(pos_clauses, check_live_host=False).assert_ok()

    # 10. Inline **Prerequisite:** / **Done when:** DAG extraction & cycle rejection
    pos_inline_dag = _clone_repo(pos, tmp_path / "pos_inline_dag")
    inline_rm = (
        base_rm.replace(
            "- **Dependencies**: None\n- **Verification Criteria**: `.venv/bin/python -m pytest -q` passes.",
            "**Goal:** establish baseline. **Prerequisite:** none.\n**Done when:** `.venv/bin/python -m pytest -q` passes.",
        )
        .replace(
            "- **Dependencies**: P0\n- **Verification Criteria**: `makepkg` builds `linux-jarvisos` and `jarvis-os-*`.",
            "**Goal:** build packages. **Prerequisite:** Phase 0 passed.\n**Done when:** `makepkg` builds `linux-jarvisos` and `jarvis-os-*`.",
        )
    )
    (pos_inline_dag / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(inline_rm, encoding="utf-8")
    res_inline = validate_roadmap_rubric(pos_inline_dag, check_live_host=False)
    res_inline.assert_ok()
    assert res_inline.details["topological_order"] == ["Phase 0", "Phase 1", "Phase 2", "Phase 3", "Phase 4"]

    bad_inline_cycle = _clone_repo(pos_inline_dag, tmp_path / "bad_inline_cycle")
    (bad_inline_cycle / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        inline_rm.replace("**Prerequisite:** none.", "**Prerequisite:** Phase 2 passed."),
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_inline_cycle, check_live_host=False).ok

    # 11. "Target Whole-OS State" cell-scoped table enforcement & "target deliverables" marker
    pos_target_col = _clone_repo(pos, tmp_path / "pos_target_col")
    (pos_target_col / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Observed Current State | Target Whole-OS State | Notes |\n"
        + "|---|---|---|\n"
        + "| `control/tools.py` | `scripts/build_iso.sh` | active |\n"
        + "\n**Primary areas:** `packaging/arch/` (target deliverables), `control/`.\n",
        encoding="utf-8",
    )
    validate_roadmap_rubric(pos_target_col, check_live_host=False).assert_ok()

    bad_target_col1 = _clone_repo(pos, tmp_path / "bad_target_col1")
    (bad_target_col1 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Observed Current State | Target Whole-OS State | Notes |\n"
        + "|---|---|---|\n"
        + "| `control/fake_col1.py` | `scripts/build_iso.sh` | active |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_target_col1, check_live_host=False).ok

    bad_target_col3 = _clone_repo(pos, tmp_path / "bad_target_col3")
    (bad_target_col3 / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Observed Current State | Target Whole-OS State | Notes |\n"
        + "|---|---|---|\n"
        + "| `control/tools.py` | `scripts/build_iso.sh` | `control/fake_col3.py` |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_target_col3, check_live_host=False).ok

    # 12. Empty **Prerequisite:**, empty mid-block **Done when:**, and broken non-none prerequisite fail closed
    bad_empty_prereq = _clone_repo(pos_inline_dag, tmp_path / "bad_empty_prereq")
    (bad_empty_prereq / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        inline_rm.replace("**Prerequisite:** Phase 0 passed.", "**Prerequisite:**   "),
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_empty_prereq, check_live_host=False).ok

    bad_empty_done_mid = _clone_repo(pos_inline_dag, tmp_path / "bad_empty_done_mid")
    (bad_empty_done_mid / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        inline_rm.replace(
            "**Done when:** `.venv/bin/python -m pytest -q` passes.",
            "**Done when:**   \n**Acceptance correction:** Phase 0 remains open.",
        ),
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_empty_done_mid, check_live_host=False).ok

    bad_broken_prereq = _clone_repo(pos_inline_dag, tmp_path / "bad_broken_prereq")
    broken_rm = inline_rm.replace("**Prerequisite:** Phase 0 passed.", "**Prerequisite:** earlier steps.")
    (bad_broken_prereq / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(broken_rm, encoding="utf-8")
    assert not validate_roadmap_rubric(bad_broken_prereq, check_live_host=False).ok
    _, broken_dag_errs = check_acyclic_dag(parse_roadmap_phases(broken_rm))
    assert broken_dag_errs

    # 13. Nonexistent repo path, ui/... hallucination, and fake host path in sentence 3 must NOT inherit sentence 1 "absent"
    for tag, bad_sentence in (
        ("repo", "Also active in `voice/nonexistent_gap_probe.py`."),
        ("ui", "Also renders `ui/fake_bleed.qml`."),
        ("host", "Also reads `/usr/share/omarchy/fake_bleed.sh`."),
    ):
        bad_bleed = _clone_repo(pos, tmp_path / f"bad_cell_bleed_{tag}")
        (bad_bleed / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
            base_rm
            + "\n| Pillar | Observed Current State & Gaps | Target Whole-OS State |\n"
            + "|---|---|---|\n"
            + f"| `voice/` | `voice/assets/wake-model` is absent on disk. Omarchy 4.5.0 e.g. `control/tools.py` works. {bad_sentence} | `scripts/build_iso.sh` |\n",
            encoding="utf-8",
        )
        assert not validate_roadmap_rubric(bad_bleed, check_live_host=False).ok

    # 14. Regression coverage for challenger_t2_2 vectors & bold-without-colon / dot-only parser cases
    # 14a. Unscoped "These are/remain/represent ..." backward disclaimer must fail in tables and non-deliverable prose,
    # while explicit "**Primary areas:** ... These are target deliverables..." in prose stays valid.
    pos_these_areas = _clone_repo(pos, tmp_path / "pos_these_areas")
    (pos_these_areas / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n**Primary areas:** `packaging/archiso/`, `scripts/build_iso.sh`. These are target deliverables.\n",
        encoding="utf-8",
    )
    validate_roadmap_rubric(pos_these_areas, check_live_host=False).assert_ok()

    for tag, cell_txt in (
        ("cell_repo", "`voice/fabricated_non_target.py`. These are target deliverables."),
        ("cell_ui", "`ui/fabricated_non_target.qml`. These are target deliverables."),
        ("cell_host", "`/usr/share/omarchy/fabricated_non_target.sh`. These are target deliverables."),
        ("cell_remain", "`voice/fabricated_remain.py`. These remain planned files."),
        ("cell_represent", "`voice/fabricated_represent.py`. These represent future artifacts."),
    ):
        bad_these_cell = _clone_repo(pos, tmp_path / f"bad_these_{tag}")
        (bad_these_cell / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
            base_rm
            + "\n| Pillar | Observed Current State & Gaps | Target Whole-OS State |\n"
            + "|---|---|---|\n"
            + f"| `voice/` | {cell_txt} | `scripts/build_iso.sh` |\n",
            encoding="utf-8",
        )
        assert not validate_roadmap_rubric(bad_these_cell, check_live_host=False).ok

    bad_these_prose = _clone_repo(pos, tmp_path / "bad_these_prose")
    (bad_these_prose / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n`voice/fabricated_prose_abuse.py` and `ui/fake_prose.qml`. These are target deliverables.\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_these_prose, check_live_host=False).ok

    # 14b. Sentence-ending digits ("Phase 1.", "ioctl 22.", "layer 11.") must still split sentences
    for tag, cell_txt in (
        ("repo", "Absent in Phase 1. Also active in `voice/nonexistent_num_bleed.py`."),
        ("ui", "Absent in ioctl 22. Also renders `ui/fake_num_bleed.qml`."),
        ("host", "Absent in layer 11. Also reads `/usr/share/omarchy/fake_num_bleed.sh`."),
    ):
        bad_num = _clone_repo(pos, tmp_path / f"bad_sent_end_num_{tag}")
        (bad_num / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
            base_rm
            + "\n| Pillar | Observed Current State & Gaps | Target Whole-OS State |\n"
            + "|---|---|---|\n"
            + f"| `voice/` | {cell_txt} | `scripts/build_iso.sh` |\n",
            encoding="utf-8",
        )
        assert not validate_roadmap_rubric(bad_num, check_live_host=False).ok

    # 14c. Arrowed sentence with prose LHS must split on top-level ';'
    bad_arrow_semi = _clone_repo(pos, tmp_path / "bad_arrow_semi")
    (bad_arrow_semi / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        base_rm
        + "\n| Pillar | Observed Current State & Gaps | Target Whole-OS State |\n"
        + "|---|---|---|\n"
        + "| `voice/` | Legacy mode -> target: `control/tools.py`; also `voice/nonexistent_arrow_bleed.py`. | `scripts/build_iso.sh` |\n",
        encoding="utf-8",
    )
    assert not validate_roadmap_rubric(bad_arrow_semi, check_live_host=False).ok

    # 14d. Bold header without colon and punctuation-only '.' values must be rejected in phase fields
    for tag, old_tok, new_tok in (
        ("done_bold", "**Done when:** `.venv/bin/python -m pytest -q` passes.", "**Done when:** **Goal**"),
        ("prereq_bold", "**Prerequisite:** Phase 0 passed.", "**Prerequisite:** **Goal**"),
        ("done_dot", "**Done when:** `.venv/bin/python -m pytest -q` passes.", "**Done when:** ."),
        ("prereq_dot", "**Prerequisite:** Phase 0 passed.", "**Prerequisite:** ."),
    ):
        bad_hdr = _clone_repo(pos_inline_dag, tmp_path / f"bad_phase_val_{tag}")
        (bad_hdr / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
            inline_rm.replace(old_tok, new_tok),
            encoding="utf-8",
        )
        assert not validate_roadmap_rubric(bad_hdr, check_live_host=False).ok

    # 15. Regression coverage for challenger_t2_3 vectors:
    # 15a. No-arrow ';' / ' — ' / 'Absent; 1.' table-cell splits must isolate historical clauses
    for tag, cell_txt in (
        ("noarrow_semi_bleed_cell", "`voice/assets/wake-model` is absent on disk; also active in `voice/nonexistent_noarrow_semi.py`."),
        ("noarrow_semi_ui", "`voice/assets/wake-model` is absent on disk; also renders `ui/fake_noarrow_semi.qml`."),
        ("noarrow_semi_host", "`voice/assets/wake-model` is absent on disk; also reads `/usr/share/omarchy/fake_noarrow_semi.sh`."),
        ("noarrow_dash_bleed_cell", "`voice/assets/wake-model` is absent on disk — also active in `voice/nonexistent_noarrow_dash.py`."),
        ("noarrow_dash_ui", "`voice/assets/wake-model` is absent on disk — also renders `ui/fake_noarrow_dash.qml`."),
        ("noarrow_dash_host", "`voice/assets/wake-model` is absent on disk — also reads `/usr/share/omarchy/fake_noarrow_dash.sh`."),
        ("sent_end_semi_num_bleed", "Absent; 1. Also active in `voice/nonexistent_semi_num.py`."),
    ):
        bad_noarrow = _clone_repo(pos, tmp_path / f"bad_{tag}")
        (bad_noarrow / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
            base_rm
            + "\n| Pillar | Observed Current State & Gaps | Target Whole-OS State |\n"
            + "|---|---|---|\n"
            + f"| `voice/` | {cell_txt} | `scripts/build_iso.sh` |\n",
            encoding="utf-8",
        )
        assert not validate_roadmap_rubric(bad_noarrow, check_live_host=False).ok, tag

    # 15b. Bold-without-colon + trailing punctuation, comma/semicolon-only values, and duplicate phase IDs
    for tag, old_tok, new_tok in (
        ("done_when_bold_trailing_dot", "**Done when:** `.venv/bin/python -m pytest -q` passes.", "**Done when:** **Goal**."),
        ("prereq_bold_trailing_dot", "**Prerequisite:** Phase 0 passed.", "**Prerequisite:** **Goal**."),
        ("done_when_comma_only", "**Done when:** `.venv/bin/python -m pytest -q` passes.", "**Done when:** ,"),
        ("prereq_semi_only", "**Prerequisite:** Phase 0 passed.", "**Prerequisite:** ;"),
    ):
        bad_punct = _clone_repo(pos_inline_dag, tmp_path / f"bad_{tag}")
        (bad_punct / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
            inline_rm.replace(old_tok, new_tok),
            encoding="utf-8",
        )
        assert not validate_roadmap_rubric(bad_punct, check_live_host=False).ok, tag

    bad_dup_phase = _clone_repo(pos_inline_dag, tmp_path / "bad_dup_phase_heading")
    (bad_dup_phase / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md").write_text(
        inline_rm
        + "\n### Phase 1: Duplicate Phase Declaration\n"
        + "**Prerequisite:** Phase 0 passed.\n"
        + "**Done when:** duplicate declaration check fails.\n",
        encoding="utf-8",
    )
    res_dup = validate_roadmap_rubric(bad_dup_phase, check_live_host=False)
    assert not res_dup.ok
    assert any("duplicate phase declaration" in err for err in res_dup.errors)
