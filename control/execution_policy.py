"""Use the same deadline for direct, voice and domain-routed tool calls."""
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

CONTROL_MODE_GUIDE = 'guide'
CONTROL_MODE_DRY_RUN = 'dry_run'
CONTROL_MODE_BACKGROUND = 'background'
CONTROL_MODE_DRIVE = 'drive'
CONTROL_MODES = frozenset({
    CONTROL_MODE_GUIDE,
    CONTROL_MODE_DRY_RUN,
    CONTROL_MODE_BACKGROUND,
    CONTROL_MODE_DRIVE,
})
DEFAULT_CONTROL_MODE = CONTROL_MODE_BACKGROUND
POINTER_ACTIONS = frozenset({
    'window.click', 'window.click_text', 'window.drag', 'window.scroll', 'window.pointer',
})
DOUBLE_TAP_ESC_WINDOW_S = 0.45


@dataclass(frozen=True)
class ControlDecision:
    allowed: bool
    mode: str
    effect: str
    reason: str


def normalize_control_mode(mode: str | None) -> str | None:
    if mode is None:
        return DEFAULT_CONTROL_MODE
    if not isinstance(mode, str):
        return None
    normalized = mode.strip().lower().replace('-', '_').replace(' ', '_')
    return normalized if normalized in CONTROL_MODES else None


def evaluate_control_mode(
    mode: str | None,
    capability: str,
    *,
    pointer_moved: bool = False,
) -> ControlDecision:
    """Apply Phase 1 control-mode safety rules (Guide / Dry run / Background / Drive)."""
    resolved = normalize_control_mode(mode)
    if resolved is None:
        return ControlDecision(False, str(mode), 'invalid_mode', 'Unknown control mode; action blocked')
    cap = capability.strip() if isinstance(capability, str) else ''
    if resolved == CONTROL_MODE_GUIDE:
        return ControlDecision(False, resolved, 'point_only', 'Guide mode only points and draws; it never clicks or mutates')
    if resolved == CONTROL_MODE_DRY_RUN:
        return ControlDecision(False, resolved, 'preview_only', 'Dry run mode previews targets without dispatching input')
    if resolved == CONTROL_MODE_BACKGROUND:
        if cap in POINTER_ACTIONS:
            return ControlDecision(False, resolved, 'pointer_blocked', 'Background mode leaves the user pointer untouched')
        return ControlDecision(True, resolved, 'execute', 'Allowed in background mode')
    if pointer_moved:
        return ControlDecision(False, resolved, 'paused_user_moved_pointer', 'Drive mode paused because the user moved the pointer')
    return ControlDecision(True, resolved, 'execute', 'Allowed in drive mode')


class StopController:
    """Local-only Stop gate that cancels active actions and invalidates pending approvals."""

    def __init__(self, double_tap_window_s: float = DOUBLE_TAP_ESC_WINDOW_S):
        self._lock = threading.Lock()
        self._epoch = 0
        self._stopped = False
        self._reason = ''
        self._last_esc_ts: float | None = None
        self._double_tap_window_s = double_tap_window_s
        self._callbacks: list[Callable[[str], object]] = []

    @property
    def epoch(self) -> int:
        with self._lock:
            return self._epoch

    @property
    def stopped(self) -> bool:
        with self._lock:
            return self._stopped

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    def issue_approval_token(self) -> int:
        with self._lock:
            return self._epoch

    def is_approval_valid(self, token: int) -> bool:
        with self._lock:
            return not self._stopped and type(token) is int and token == self._epoch

    def register_cancel_callback(self, callback: Callable[[str], object]) -> None:
        with self._lock:
            if callback not in self._callbacks:
                self._callbacks.append(callback)

    def unregister_cancel_callback(self, callback: Callable[[str], object]) -> None:
        with self._lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

    def trigger_stop(self, reason: str = 'user_stop') -> int:
        with self._lock:
            self._epoch += 1
            self._stopped = True
            self._reason = str(reason or 'user_stop')
            self._last_esc_ts = None
            epoch = self._epoch
            callbacks = tuple(self._callbacks)
        for callback in callbacks:
            try:
                callback(self._reason)
            except (OSError, RuntimeError, TypeError, ValueError):
                logging.getLogger(__name__).warning('Execution-stop callback failed', exc_info=True)
        return epoch

    def clear_stop(self) -> int:
        with self._lock:
            self._stopped = False
            self._reason = ''
            self._last_esc_ts = None
            return self._epoch

    def record_escape_tap(self, timestamp: float | None = None) -> bool:
        now = time.monotonic() if timestamp is None else float(timestamp)
        trigger = False
        with self._lock:
            if self._last_esc_ts is not None and 0.0 <= (now - self._last_esc_ts) <= self._double_tap_window_s:
                trigger = True
                self._last_esc_ts = None
            else:
                self._last_esc_ts = now
        if trigger:
            self.trigger_stop('double_tap_escape')
        return trigger


class ObservationState:
    """Single-use observation state IDs so stale actions cannot replay."""

    def __init__(self):
        self._lock = threading.Lock()
        self._active_id: str | None = None

    @property
    def active_id(self) -> str | None:
        with self._lock:
            return self._active_id

    def next_state_id(self) -> str:
        state_id = secrets.token_urlsafe(12)
        with self._lock:
            self._active_id = state_id
        return state_id

    def consume_state_id(self, state_id: str | None) -> bool:
        if not isinstance(state_id, str) or not state_id:
            return False
        with self._lock:
            if self._active_id is None or not secrets.compare_digest(self._active_id, state_id):
                return False
            self._active_id = None
            return True

    def invalidate(self) -> None:
        with self._lock:
            self._active_id = None


STOP_CONTROLLER = StopController()
OBSERVATION_STATE = ObservationState()

SLOW_TOOLS = frozenset({
    'web_search', 'internet_search', 'open_page', 'read_page_text', 'read_screen',
    'browser_task', 'compose_windows', 'run_in_terminal', 'gui_observe_desktop',
    'gui_browser_navigate', 'gui_browser_snapshot', 'execute_platform_action',
    'composio_execute_tool', 'api_anything_propose', 'api_anything_learn',
    'api_anything_call', 'api_anything_search', 'api_anything_list_operations',
})

CONFIRMATION_DECISION_CRITERIA = {
    'true_description': 'Destructive, irreversible, or high-impact desktop action requiring explicit user confirmation before execution.',
    'false_description': 'Safe, benign, read-only, informational, or non-destructive routine action.',
}

DESTRUCTIVE_COMMAND_PATTERNS = [
    re.compile(r'\b(?:shutdown|reboot|restart|poweroff)\b', re.IGNORECASE),
    re.compile(r'\b(?:lock[-_ ]?screen|lock\s+(?:pc|screen|computer)|suspend|hibernate)\b', re.IGNORECASE),
    re.compile(r'\brm\s+-[a-zA-Z]*[rf]', re.IGNORECASE),
    re.compile(r'\b(?:mkfs|shred|wipefs|cryptsetup|pkexec)\b', re.IGNORECASE),
    re.compile(r'\bdd\s+if=', re.IGNORECASE),
    re.compile(r'>\s*/dev/[sn][dv]', re.IGNORECASE),
    re.compile(r'\bcurl\b.*\|\s*(?:ba)?sh', re.IGNORECASE),
    re.compile(r'\bomarchy\s+(?:update|drive|pkg|install|refresh|reinstall)\b', re.IGNORECASE),
    re.compile(r'\b(?:close[-_ ]?all|uninstall|delete|erase|format|purge)\b', re.IGNORECASE),
]

DESTRUCTIVE_TOOL_NAMES = frozenset({
    'uninstall_app', 'execute_system_command', 'modify_system_config',
    'manage_system_service', 'privileged_exec', 'shutdown_system',
    'restart_system', 'lock_screen',
    'gmail_send_draft', 'calendar_delete_event', 'calendar_delete_calendar',
    'google.gmail_send_draft', 'google.calendar_delete_event', 'google.calendar_delete_calendar',
})


def requires_confirmation(action_or_command: str, arguments: dict | None = None) -> bool:
    """Evaluate whether an action or desktop command requires explicit user confirmation before running."""
    if not action_or_command or not isinstance(action_or_command, str):
        return False
    normalized = action_or_command.strip()
    args = arguments if isinstance(arguments, dict) else {}
    if normalized == 'execute_domain_tool':
        from .security import domain_call
        call = domain_call(args)
        return requires_confirmation(*call) if call else True
    if normalized == 'capability_run':
        from .capability_registry import needs_review
        return needs_review(args.get('capability'))
    if normalized in DESTRUCTIVE_TOOL_NAMES:
        return True
    action = str(args.get('action', ''))
    if action in {'shutdown', 'reboot', 'poweroff', 'restart', 'suspend', 'hibernate', 'lock_screen'}:
        return True
    command_str = str(args.get('command', '')) or str(args.get('cmd', '')) or normalized
    for pattern in DESTRUCTIVE_COMMAND_PATTERNS:
        if pattern.search(command_str) or pattern.search(action):
            return True
    return False


def tool_timeout(name, arguments=None):

    if name == 'execute_domain_tool':
        arguments = arguments if isinstance(arguments, dict) else {}
        name = arguments.get('tool_name')
        if not isinstance(name, str) or name == 'execute_domain_tool':
            return 15
    if name in ('api_anything_learn', 'cli_hub_matrix_install'):
        return 310
    if name in ('api_anything_propose', 'cli_hub_install'):
        return 135
    if name.startswith('cli_hub_'):
        return 75
    return 90 if name in SLOW_TOOLS else 30 if name == 'system_control' else 45
