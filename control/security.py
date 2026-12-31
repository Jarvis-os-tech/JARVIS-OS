"""Data-only parsing at the desktop execution boundary."""
import re

_TOKEN = re.compile(r'''\s*(?: (?P<string>"(?:[^"\\\r\n]|\\[^\r\n])*"|'(?:[^'\\\r\n]|\\[^\r\n])*') | (?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?) | (?P<word>[A-Za-z_][A-Za-z_0-9]*) | (?P<punct>[{}\[\],;=()]) )''', re.VERBOSE)


def dispatch_literal_error(expression):
    """Accept one dispatcher with literal arguments, never executable Lua."""
    if not isinstance(expression, str) or len(expression) > 16000:
        return 'dispatcher must be text under 16000 characters'
    match = re.match(r'^\s*hl\.dsp(?:\.[A-Za-z_][A-Za-z_0-9]*)+\s*\(', expression)
    if not match:
        return 'expression must be a single hl.dsp.* call'
    tokens = []
    pos = match.end()
    while pos < len(expression) and expression[pos:].strip():
        token = _TOKEN.match(expression, pos)
        if not token:
            return 'dispatcher arguments must be literals, not Lua expressions or comments'
        tokens.append((token.lastgroup, token.group(token.lastgroup)))
        pos = token.end()
        if len(tokens) > 2048:
            return 'too many dispatcher argument tokens'
    index = 0
    def peek(offset=0):
        return tokens[index+offset][1] if index+offset < len(tokens) else None
    def take(expected):
        nonlocal index
        if peek() != expected:
            raise ValueError
        index += 1
    def value(depth=0):
        nonlocal index
        if depth > 16 or index >= len(tokens):
            raise ValueError
        kind, text = tokens[index]
        if kind in ('string', 'number') or text in ('true', 'false', 'nil'):
            index += 1
        elif text == '{':
            index += 1
            while peek() != '}':
                if index >= len(tokens):
                    raise ValueError
                if tokens[index][0] == 'word' and peek(1) == '=':
                    index += 2
                elif peek() == '[':
                    index += 1
                    value(depth+1)
                    take(']'); take('=')
                value(depth+1)
                if peek() in (',', ';'):
                    index += 1
                elif peek() != '}':
                    raise ValueError
            take('}')
        else:
            raise ValueError
    try:
        if peek() != ')':
            value()
            while peek() == ',':
                index += 1
                value()
        take(')')
        if peek() == ';':
            index += 1
        if index != len(tokens):
            raise ValueError
    except ValueError:
        return 'dispatcher arguments must contain only strings, numbers, booleans, nil, or literal tables'
    return None


# Known credential shapes and credentials configured in this process. This is
# defense in depth; arbitrary private page text is still private log content.
_CREDENTIAL = re.compile(
    r"(?i)(?:-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
    r"|\b(?:AIza[0-9A-Za-z_-]{35}|gsk_[0-9A-Za-z_-]{20,}|nvapi-[0-9A-Za-z_-]{20,}"
    r"|xox[baprs]-[0-9A-Za-z-]{10,}|sk_live_[0-9A-Za-z]{20,}|glpat-[0-9A-Za-z_-]{20,}"
    r"|sk-(?:proj-|svcacct-)?[a-z0-9_-]{20,}|gh[pousr]_[a-z0-9]{30,}|github_pat_[a-z0-9_]{40,}"
    r"|(?:AKIA|ASIA)[A-Z0-9]{16}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
    r"|(?<=Bearer )[a-zA-Z0-9._~-]{16,})"
)

def sensitive_name(name):
    upper = name.upper()
    return upper.endswith('_KEY') or any(
        word in upper for word in ('API_KEY', 'TOKEN', 'PASSWORD', 'SECRET', 'AUTHORIZATION', 'CLIENT_ID', 'CREDENTIAL')
    )

def redact_text(text):
    import os
    for name, value in os.environ.items():
        if sensitive_name(name) and len(value) >= 8:
            text = text.replace(value, '[redacted]')
    try:
        from connectors import credentials
        for path in (credentials.PROJECT_ROOT / '.env', credentials.SECRET_DIR / 'credentials.env'):
            try:
                values = credentials.read_env(path)
            except (OSError, ValueError):
                continue
            for name, value in values.items():
                if sensitive_name(name) and len(value) >= 8:
                    text = text.replace(value, '[redacted]')
    except ImportError:
        pass
    return _CREDENTIAL.sub('[redacted]', text)

def child_env():
    import os
    env = {name:value for name,value in os.environ.items()
           if not sensitive_name(name) and not _CREDENTIAL.fullmatch(value)}
    try:
        from kernel.desktop_session import recover_desktop_environment
        env.update(recover_desktop_environment(env))
    except (ImportError, OSError, RuntimeError, ValueError):
        pass
    return env


# Core OS package protection denylist to prevent unbootable or broken systems
CORE_PROTECTED_PACKAGES = frozenset({
    'base',
    'bash',
    'btrfs-progs',
    'coreutils',
    'cryptsetup',
    'filesystem',
    'glibc',
    'hyprland',
    'linux',
    'linux-cachyos',
    'linux-omarchy',
    'openssl',
    'pacman',
    'pam',
    'pipewire',
    'shadow',
    'sudo',
    'systemd',
    'wireplumber',
})


class ProtectedPackageError(ValueError):
    """Raised when an attempt is made to remove a protected core OS package."""


def normalize_package_name(pkg_name: str) -> str:
    """Normalize package name by stripping repo prefixes and version/constraint suffixes."""
    if not isinstance(pkg_name, str):
        return ""
    name = pkg_name.strip().lower()
    # Strip repository prefix e.g. "extra/hyprland" -> "hyprland"
    if "/" in name:
        name = name.split("/")[-1]
    # Strip version constraints e.g. "hyprland>=0.40", "hyprland=0.45", "hyprland<1.0"
    name = re.split(r'[=<>~]', name)[0].strip()
    return name


def is_protected_package(pkg_name: str) -> bool:
    """Return True if package name matches any critical protected OS package or critical variant."""
    if not isinstance(pkg_name, str):
        return False
    normalized = normalize_package_name(pkg_name)
    if not normalized:
        return False
    if normalized in CORE_PROTECTED_PACKAGES:
        return True
    # Check if package matches protected component families (e.g. linux-*, hyprland-*, pipewire-*, systemd-*)
    for prefix in ('linux-', 'systemd-', 'pipewire-', 'wireplumber-', 'hyprland-', 'sudo-'):
        if normalized.startswith(prefix):
            return True
    return False


def check_package_removal(packages: str | list[str]) -> None:
    """Validate package(s) against critical OS protection denylist.

    Raises ProtectedPackageError if any package is critical to system operation.
    """
    if isinstance(packages, str):
        pkg_list = [p.strip() for p in re.split(r'[\s,]+', packages) if p.strip()]
    else:
        pkg_list = [str(p).strip() for p in packages if str(p).strip()]

    # Reject arguments starting with '-' (flag injection defense)
    for p in pkg_list:
        if p.startswith('-'):
            raise ProtectedPackageError(f"Invalid package name argument: {p}")

    blocked = [p for p in pkg_list if is_protected_package(p)]
    if blocked:
        raise ProtectedPackageError(
            f"Blocked removal of critical OS package(s): {', '.join(blocked)}. "
            f"These packages are required for system boot and desktop operation."
        )


def validate_package_removal(packages: str | list[str]) -> str | None:
    """Return an error string if package removal should be blocked, or None if allowed."""
    try:
        check_package_removal(packages)
        return None
    except ProtectedPackageError as exc:
        return str(exc)


# Tiers: 0=SAFE, 1=ELEVATED, 2=DANGEROUS, 3=FORBIDDEN
TIER_SAFE = 0
TIER_ELEVATED = 1
TIER_DANGEROUS = 2
TIER_FORBIDDEN = 3

SENSITIVE_ADMIN_ACTIONS: dict[str, int] = {
    # System lifecycle - DANGEROUS (voice confirm required)
    "system_control:shutdown": 2,
    "system_control:reboot": 2,
    "system_power:shutdown": 2,
    "system_power:restart": 2,
    "system_power:reboot": 2,
    "system_power:poweroff": 2,
    "shutdown_system": 2,
    "restart_system": 2,
    "power.reboot": 2,
    "power.poweroff": 2,
    "power.suspend": 1,  # ELEVATED - notify after
    "power.hibernate": 1,
    "power.lock": 0,  # SAFE
    
    # Package management
    "packages.install": 1,
    "packages.install_aur": 1,
    "packages.remove": 2,
    "packages.upgrade": 1,
    "packages.upgrade_aur": 2,
    "packages.clean_cache": 1,
    "manage_packages": 1,
    "manage_packages:remove": 2,
    "manage_packages:update_system": 2,
    
    # Filesystem
    "files.delete": 2,
    "files.delete_directory": 2,
    "files.trash_empty": 2,
    "files.mount": 2,
    "files.unmount": 2,
    "file_operation:delete": 2,
    "file_operation:move": 1,

    # External web chat messages (spoken confirmation before sending)
    "web_chat:send": 2,
    "web_chat:ask": 2,
    
    # System config
    "modify_system_config": 2,
    "execute_system_command": 2,
    "run_shell": 2,
    
    # Services
    "manage_system_service:start": 1,
    "manage_system_service:stop": 2,
    "manage_system_service:restart": 1,
    "manage_system_service:disable": 2,
    "manage_system_service:enable": 1,
    
    # Network
    "network.wifi_connect": 1,
    "network.wifi_disconnect": 0,
    "network.vpn_connect": 2,
    "network.vpn_disconnect": 1,
    "network.networking_toggle": 1,
    "network.wifi_toggle": 1,
    
    # Bluetooth
    "bluetooth.pair": 1,
    "bluetooth.unpair": 1,
    "bluetooth.connect": 1,
    "bluetooth.disconnect": 0,
    "bluetooth.trust": 1,
    
    # External Google Workspace irreversible / send actions
    "gmail_send_draft": 2,
    "google.gmail_send_draft": 2,
    "calendar_delete_event": 2,
    "google.calendar_delete_event": 2,
    "calendar_delete_calendar": 2,
    "google.calendar_delete_calendar": 2,

    # System control extension
    "system_control_extension:bluetooth_power": 1,
    "system_control_extension:bluetooth_pair": 1,
    "system_control_extension:wifi_connect": 1,
    "system_control_extension:wifi_disconnect": 0,
    "system_control_extension:vpn_connect": 2,
    "system_control_extension:vpn_disconnect": 1,
    "system_control_extension:bt_pair": 1,
    "system_control_extension:bt_connect": 1,
    "system_control_extension:bt_disconnect": 0,
    "system_control_extension:bt_audio_route": 1,
    "system_control_extension:service_start": 1,
    "system_control_extension:service_stop": 2,
    "system_control_extension:service_restart": 1,
    "system_control_extension:package_install": 1,
    "system_control_extension:package_remove": 2,
    "system_control_extension:package_upgrade": 1,
    "system_control_extension:mount": 2,
    "system_control_extension:unmount": 2,
    "system_control_extension:reboot": 2,
    "system_control_extension:shutdown": 2,
}


def domain_call(args):
    """Decode exactly one argument representation before policy or dispatch."""
    import json
    if not isinstance(args, dict):
        return None
    name = args.get('tool_name')
    if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_.-]*', name) or name == 'execute_domain_tool':
        return None
    wrappers = args.keys() & {'arguments_json', 'arguments', 'args'}
    if len(wrappers) > 1:
        return None
    payload = args[next(iter(wrappers))] if wrappers else {}
    if 'arguments_json' in wrappers:
        if not isinstance(payload, str) or len(payload.encode('utf-8')) > 65536:
            return None
        try:
            payload = json.loads(payload)
        except (ValueError, RecursionError):
            return None
    return (name, payload) if isinstance(payload, dict) else None


_KNOWN_ACTIONS_CACHE: frozenset[str] | None = None


def _known_actions() -> frozenset[str]:
    global _KNOWN_ACTIONS_CACHE
    if _KNOWN_ACTIONS_CACHE is None:
        import json
        from pathlib import Path
        names: set[str] = set()
        try:
            from .tools import FRAMEWORK_TOOL_SCHEMAS, TOOL_SCHEMAS
            for schema in (*TOOL_SCHEMAS, *FRAMEWORK_TOOL_SCHEMAS):
                if isinstance(schema, dict):
                    name = schema.get('name')
                    if isinstance(name, str):
                        names.add(name)
        except (ImportError, OSError, ValueError):
            pass
        manifests = Path(__file__).resolve().parent.parent / 'skill_manifests'
        if manifests.is_dir():
            for path in manifests.glob('*.json'):
                try:
                    data = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                items = data if isinstance(data, list) else data.get('skills', data.get('tools', []))
                for item in items:
                    if isinstance(item, dict) and isinstance(item.get('name'), str):
                        names.add(item['name'])
        try:
            from .framework_bridge import CAPABILITY_TIER
            for name, tier in CAPABILITY_TIER.items():
                if isinstance(name, str) and tier < TIER_FORBIDDEN:
                    names.add(name)
        except (ImportError, OSError, ValueError):
            pass
        _KNOWN_ACTIONS_CACHE = frozenset(names)
    return _KNOWN_ACTIONS_CACHE


_LEGACY_EXT_ACTIONS = {
    'audio_output': frozenset({'list', 'status', 'set_default'}),
    'audio_input': frozenset({'list', 'status', 'set_default'}),
    'user_service': frozenset({'list', 'status', 'start', 'stop', 'restart'}),
    'media': frozenset({'list', 'status', 'play', 'pause', 'play_pause', 'stop', 'next', 'previous'}),
}


def get_admin_tier(action: str, args: dict | None = None, *, known_actions=None) -> int:
    """Get the policy tier for an admin action (0=SAFE, 1=ELEVATED, 2=DANGEROUS, 3=FORBIDDEN)."""
    if not isinstance(action, str) or not action.strip() or (args is not None and not isinstance(args, dict)):
        return TIER_FORBIDDEN
    action = action.strip()
    if action == 'capability_run':
        from .capability_registry import ALL_CAPABILITIES, needs_review
        name = (args or {}).get('capability')
        spec = ALL_CAPABILITIES.get(name) if isinstance(name, str) else None
        if spec is None or spec.hard_deny:
            return TIER_FORBIDDEN
        return TIER_DANGEROUS if needs_review(name) else TIER_SAFE
    sub = (args or {}).get('action', '')
    sub = sub.strip() if isinstance(sub, str) else ''
    if action == 'manage_packages' and sub not in ('install', 'remove', 'search', 'list_installed', 'update_system'):
        return TIER_FORBIDDEN
    if sub:
        qualified = f"{action}:{sub}"
        if qualified in SENSITIVE_ADMIN_ACTIONS:
            return SENSITIVE_ADMIN_ACTIONS[qualified]
    if action == "execute_system_command" and isinstance(args, dict) and args.get("requires_sudo"):
        return TIER_FORBIDDEN
    if action in SENSITIVE_ADMIN_ACTIONS:
        return SENSITIVE_ADMIN_ACTIONS[action]
    if action == "manage_system_service" and sub:
        if sub in ("stop", "disable", "mask"):
            return TIER_DANGEROUS
        if sub in ("start", "restart", "enable"):
            return TIER_ELEVATED
    if action == "system_control_extension" and sub in (
        "stop", "disable", "remove", "reboot", "shutdown",
        "process_kill", "wifi_forget", "bt_remove",
    ):
        return TIER_DANGEROUS
    if action == 'execute_domain_tool':
        call = domain_call(args)
        return get_admin_tier(*call) if call else TIER_FORBIDDEN
    if action.startswith('framework:'):
        inner = action.removeprefix('framework:').strip()
        if ':' in inner or inner == 'execute_domain_tool':
            return TIER_FORBIDDEN
        return get_admin_tier(inner, args)
    if action == 'manage_system_service':
        return TIER_SAFE if sub in ('status', 'logs') else TIER_FORBIDDEN
    if action == 'system_control_extension':
        category = (args or {}).get('category', '')
        if category in _LEGACY_EXT_ACTIONS:
            # Legacy skills namespace: category-scoped actions, not EXTENSION_ACTIONS.
            if sub not in _LEGACY_EXT_ACTIONS[category]:
                return TIER_FORBIDDEN
            if category == 'user_service':
                if sub == 'stop':
                    return TIER_DANGEROUS
                if sub in ('start', 'restart'):
                    return TIER_ELEVATED
            return TIER_SAFE
        from .system_control_extension import EXTENSION_ACTIONS
        if sub not in EXTENSION_ACTIONS:
            return TIER_FORBIDDEN
        return TIER_SAFE
    if action == 'system_control':
        from .system_control import ACTIONS
        return TIER_SAFE if sub in ACTIONS else TIER_FORBIDDEN
    if action == 'system_power':
        return TIER_SAFE if sub in ('lock', 'lock_screen', 'cancel', 'suspend', 'hibernate', 'logout') else TIER_FORBIDDEN
    if action.startswith(('admin.', 'admin:', 'root.', 'root:', 'sudo:', 'power.', 'packages.', 'manage_system_')):
        return TIER_FORBIDDEN
    if known_actions is not None and action in known_actions:
        return TIER_SAFE
    return TIER_SAFE if action in _known_actions() else TIER_FORBIDDEN


def is_forbidden_admin_action(action: str, args: dict | None = None) -> bool:
    """Check if action is FORBIDDEN (never allowed)."""
    return get_admin_tier(action, args) >= TIER_FORBIDDEN


def is_dangerous_admin_action(action: str, args: dict | None = None) -> bool:
    """Check if action requires voice confirmation (DANGEROUS tier)."""
    return get_admin_tier(action, args) == TIER_DANGEROUS


def is_elevated_admin_action(action: str, args: dict | None = None) -> bool:
    """Check if action is ELEVATED (execute + audit)."""
    return get_admin_tier(action, args) == TIER_ELEVATED

