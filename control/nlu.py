"""Natural Language Processing (NLP) & Natural Language Understanding (NLU) Engine.

Provides phonetic normalization, multilingual (Hindi/Hinglish/Indian English) understanding,
intent classification, entity extraction, and semantic tool gating for JARVIS.
"""
import enum
import json
import logging
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, ClassVar

from .command_values import MAX_TEXT, mask_protected, typing_request

log = logging.getLogger(__name__)


@cache
def _timezone_names() -> dict[str, str]:
    from zoneinfo import available_timezones
    return {name.casefold(): name for name in available_timezones()}


def _domain_call(arguments: dict) -> tuple[str, dict] | None:
    from .security import domain_call
    return domain_call(arguments)


_SCREEN_TOOLS = ('read_screen', 'inspect_screen', 'gui_observe_desktop')
_VISION_MODE_TOOL = 'control_vision_mode'
_VISION_CAPTURE_TOOLS = {'camera_view', 'capture_camera_frame', 'capture_vision_widget'}


def _vision_requested(tool_name: str, arguments: dict, text: str) -> bool:
    """Require current-turn consent for the exact vision source and operation."""
    if not isinstance(text, str) or len(text) > MAX_TEXT or not isinstance(arguments, dict):
        return False
    clean = ' '.join(text.casefold().replace('’', "'").split())
    clean = re.sub(r'^(?:(?:hey |ok |okay )?jarvis,? )?(?:please )?', '', clean)
    clean = re.sub(r'^(?:(?:can|could|would|will) you )?(?:please )?', '', clean)
    clean = clean.rstrip('.!?')
    if tool_name == _VISION_MODE_TOOL:
        mode = arguments.get('mode')
        action = arguments.get('action', 'start')
        if action == 'status':
            return bool(re.fullmatch(
                r"(?:what(?: is|'s) the )?(?:vision|camera|screen sharing|screen stream) status"
                r"|(?:is|are) (?:the )?(?:camera|screen sharing|vision) (?:on|active|streaming)", clean))
        if action == 'stop' or mode == 'off':
            return bool(re.fullmatch(
                r'(?:stop (?:looking|streaming|sharing(?: my)? (?:screen|display)|the (?:camera|screen) stream)'
                r'|turn off (?:the )?(?:camera|webcam|screen sharing|screen stream)'
                r'|disable (?:the )?(?:camera|screen sharing|screen stream))', clean))
        if action != 'start' or mode not in ('screen', 'camera'):
            return False
        source_pattern = r'(?:camera|webcam)' if mode == 'camera' else r'(?:screen|display)'
        return bool(re.fullmatch(
            rf'(?:start|begin|enable|turn on) (?:streaming |sharing )?(?:(?:the|my) )?{source_pattern}'
            rf'|(?:start|begin) (?:a )?{source_pattern} stream'
            rf'|(?:start|begin) (?:(?:the|my) )?{source_pattern} streaming'
            rf'|switch (?:to )?(?:(?:the|my) )?{source_pattern}'
            rf'|share (?:my )?{source_pattern}', clean))
    if tool_name not in _VISION_CAPTURE_TOOLS:
        return False
    source = arguments.get('source', 'screen') if tool_name == 'capture_vision_widget' else (
        'camera' if tool_name in ('camera_view', 'capture_camera_frame') else None)
    if tool_name == 'camera_view':
        action = arguments.get('action', 'inspect')
        if action in ('start', 'stop', 'status'):
            return _vision_requested(_VISION_MODE_TOOL, {'mode': 'camera', 'action': action}, text)
        if action != 'inspect':
            return False
    if source == 'camera':
        return bool(re.fullmatch(
            r'(?:look at|inspect|describe|check|show me|capture|take (?:a )?(?:photo|picture|snapshot) of)'
            r' (?:(?:the|my) )?(?:camera|webcam)(?: (?:image|view|feed))?', clean))
    if source == 'screen':
        return _workspace_requested('read_screen', text)
    if source == 'activewindow':
        return _workspace_requested('read_active_window', text)
    return False


def workspace_action(name: str, arguments: dict) -> str | None:
    """Identify private observation tools, including domain-wrapped calls."""
    if name == 'execute_domain_tool':
        if arguments.get('tool_name') not in (
                'capability_run', 'workspace_awareness', 'read_terminal', *_SCREEN_TOOLS,
                _VISION_MODE_TOOL, *_VISION_CAPTURE_TOOLS):
            return None
        nested = _domain_call(arguments)
        if not nested:
            return None
        name, arguments = nested
    if name == _VISION_MODE_TOOL:
        action = arguments.get('action', 'start')
        if action in ('stop', 'status') or arguments.get('mode') == 'off':
            return 'vision_control'
        if action == 'start' and arguments.get('mode') in ('camera', 'screen'):
            return 'stream_' + arguments['mode']
        return None
    if name in _VISION_CAPTURE_TOOLS:
        action = arguments.get('action', 'inspect')
        if name == 'camera_view' and action in ('stop', 'status'):
            return 'vision_control'
        if name == 'camera_view' and action == 'start':
            return 'stream_camera'
        source = arguments.get('source', 'screen') if name == 'capture_vision_widget' else 'camera'
        return {'camera': 'read_camera', 'screen': 'read_screen',
                'activewindow': 'read_active_window'}.get(source)
    if name == 'capability_run' and arguments.get('capability') in ('window.vision', 'window.ui', 'window.controls'):
        return 'read_active_window'
    if name in _SCREEN_TOOLS:
        if ((name == 'inspect_screen' and arguments.get('region') == 'active')
                or (name == 'read_screen' and arguments.get('target') in ('activewindow', 'active', 'focused'))):
            return 'read_active_window'
        return 'read_screen'
    if name == 'read_terminal':
        return name
    if name == 'workspace_awareness':
        action = arguments.get('action', 'status')
        return action if isinstance(action, str) else None
    return None


# Consent is a complete request for one source, not a verb and topic found
# independently. In particular, don't strip quoted text or trailing objections.
_READ = r'(?:read(?: aloud)?|show|explain|inspect|analy[sz]e|summari[sz]e|help me understand)(?: (?:to )?me)?'
_DET = r'(?:my |the |this |that )?'
_SELECTION = (rf'{_DET}(?:current |primary )?(?:selected|highlighted|marked) '
              r'(?:text|code|passage|paragraph|sentence|lines?|words?|terminal output)'
              r'|(?:my |the |this |that )(?:current |primary )?selection'
              r'|(?:what|the text) i (?:have )?(?:selected|highlighted)')
_TERMINAL = (rf'{_DET}(?:last |current |recent )?(?:(?:terminal|console|shell) '
             r'(?:output|command(?: output)?|errors?|failure|history|contents?)|command output)'
             rf'|{_DET}(?:last )?(?:output|error|command) (?:in|from|of) {_DET}(?:terminal|console|shell)')
_OBSERVER = (r'(?:(?:my |the )?(?:workspace |desktop |os )?(?:observation|observer|awareness)'
             r'|observing|(?:observing|watching) (?:my |the )?(?:workspace|desktop|screen))')
_SCREEN = rf'{_DET}(?:whole |full |entire )?(?:screen|display|desktop screen)'
_ACTIVE_WINDOW = rf'{_DET}(?:active|focused|current) window'


def _visual_request(target: str) -> str:
    return (rf'(?:{_READ}|describe|look at|check) (?:the (?:visible )?(?:text|contents?) (?:on|of|in) )?{target}'
            rf"|what(?: is|'s) (?:visible |shown )?(?:on|in) {target}"
            rf'|what (?:can you see (?:on|in) {target}|does {target} (?:say|show))')


_WORKSPACE_REQUESTS = {
    'read_screen': _visual_request(_SCREEN),
    'read_active_window': _visual_request(_ACTIVE_WINDOW),
    'read_selection': (
        rf'{_READ} (?:{_SELECTION})(?: in {_DET}terminal)?(?: aloud)?|read selection'
        rf"|what(?: is|'s) in (?:{_SELECTION})"
        rf'|what does (?:{_SELECTION}) (?:say|do|mean)'
    ),
    'read_terminal': (
        rf'{_READ} (?:{_TERMINAL})(?: aloud)?|(?:read|inspect) {_DET}(?:terminal|console)'
        rf"|what(?: is|'s) in {_DET}(?:terminal|console)|what does (?:{_TERMINAL}) (?:say|mean)"
        r'|why (?:did|does|is|has) (?:my|the|this|that) '
        r'(?:(?:terminal|console|shell)(?: command)?|command in (?:my|the) terminal) '
        r'(?:fail(?:ed|ing)?|(?:showing an )?error|crash(?:ed|ing)?|not work(?:ing)?|exit(?:ed)?)'
    ),
    'pause': rf'(?:pause|stop|disable) {_OBSERVER}',
    'resume': rf'(?:resume|start|enable) {_OBSERVER}',
}


def _workspace_requested(action: str, text: str) -> bool:
    if not isinstance(text, str) or len(text) > MAX_TEXT or action not in _WORKSPACE_REQUESTS:
        return False
    return bool(re.fullmatch(
        r'(?:please,? )?(?:(?:hey |ok |okay )?jarvis,? )?(?:(?:can|could|would|will) you )?(?:please )?'
        rf'(?:{_WORKSPACE_REQUESTS[action]})(?:,? (?:please|now|jarvis|for me))?[.!?]?',
        ' '.join(text.casefold().replace('’', "'").split())))


def task_allows_awareness(name: str, arguments: dict, depth: int = 0) -> bool:
    """Deferred plans cannot authorize contents or change collection state."""
    if depth > 16 or not isinstance(arguments, dict):
        return False
    if name == 'read_terminal' or name in _SCREEN_TOOLS or name in _VISION_CAPTURE_TOOLS or name == _VISION_MODE_TOOL:
        return False
    if name == 'workspace_awareness':
        return arguments.get('action', 'status') == 'status'
    if name not in ('execute_domain_tool', 'start_task'):
        return True
    payload = arguments.get('arguments_json' if name == 'execute_domain_tool' else 'plan_json')
    if not isinstance(payload, str) or len(payload) > 65536:
        return False
    try:
        parsed = json.loads(payload)
    except (ValueError, RecursionError):
        return False
    if name == 'execute_domain_tool':
        nested = arguments.get('tool_name')
        return isinstance(nested, str) and task_allows_awareness(nested, parsed, depth + 1)
    if isinstance(parsed, dict):
        parsed = parsed.get('steps')
    return isinstance(parsed, list) and all(
        isinstance(step, dict) and isinstance(step.get('tool'), str)
        and task_allows_awareness(step['tool'], step.get('args', {}), depth + 1)
        for step in parsed)


class IntentCategory(enum.Enum):
    CONVERSATIONAL = "conversational"
    SYSTEM_CONTROL = "system_control"
    PHONE_CONTROL = "phone_control"
    WEB_SEARCH = "web_search"
    STANDBY = "standby"
    MEMORY = "memory"
    VISION = "vision"
    UNKNOWN = "unknown"


class ConfirmationDecision(enum.Enum):
    AFFIRMED = "affirmed"
    DECLINED = "declined"
    AMBIGUOUS = "ambiguous"


@dataclass
class NLUResult:
    raw_text: str
    normalized_text: str
    category: IntentCategory
    confidence: float
    entities: dict[str, Any] = field(default_factory=dict)
    is_conversational_inquiry: bool = False
    suggested_action: str | None = None


class NLUEngine:
    """Sovereign NLP/NLU Engine for speech normalization, intent extraction, and tool gating."""

    # Common ASR phonetic mishearings and phonetic corrections
    PHONETIC_REPLACEMENTS: ClassVar[list[tuple[str, str]]] = [
        (r'\b(gervais|jarviss|jervis|jarves|java|charvis|jarvi)\b', 'Jarvis'),
        (r'\b(showingspot|show in spot|showing spot)\b', 'hotspot'),
        (r'\b(reserva|reservas)\b', 'reservations'),
        (r'\b(padmasan|padmasana)\b', 'Padmasana lotus pose'),
        (r'\b(stand by|stand-by|sleep mode)\b', 'standby'),
        (r'\b(testing mood|test mood)\b', 'test mode'),
        (r'\b(production mood|prod mood)\b', 'production mode'),
        (r'\b(actavtethe|actavte|activatethe)\b', 'activate the'),
        (r'\b(wi fi|wi-fi)\b', 'wifi'),
        (r'\b(shudown)\b', 'shutdown'),
        (r'\b(screnn|scren)\b', 'screen'),
        (r'\b(conformation)\b', 'confirmation'),
    ]

    # Multilingual / Hinglish conversational inquiry patterns
    HINGLISH_INQUIRY_PATTERNS: ClassVar[list[str]] = [
        r'\b(hum kya kare|kya kare|kya karu|main kya karu)\b',
        r'\b(kaise kare|kaise hoga|kaise set kare|kaise change kare)\b',
        r'\b(kya chal raha|kya haal|kya scene)\b',
        r'\b(batao|bataiye|samjhao)\b',
        r'\b(kyun|kyu|kaise|kahan|kab)\b',
    ]

    # Hinglish control commands
    HINGLISH_CONTROL_PATTERNS: ClassVar[list[tuple[str, str]]] = [
        (r'\b(awaaz badhao|volume badhao|sound badhao|awaaz tez karo)\b', 'volume_up'),
        (r'\b(awaaz kam karo|volume kam karo|sound kam karo|dheeme karo)\b', 'volume_down'),
        (r'\b(gaana chalao|song play karo|play karo)\b', 'media_play'),
    ]



    # System control triggers
    SYSTEM_CONTROL_TRIGGERS: ClassVar[dict[str, str]] = {
        'volume_up': r'\b(volume up|increase volume|raise volume|louder|turn it up)\b',
        'volume_down': r'\b(volume down|decrease volume|lower volume|quieter|turn it down)\b',
        'mute': r'\b(mute volume|mute sound|mute audio|silence audio)\b',
        'unmute': r'\b(unmute|restore volume)\b',
        'brightness_up': r'\b(increase brightness|raise brightness|brighter)\b',
        'brightness_down': r'\b(decrease brightness|lower brightness|dimmer|dim screen)\b',
        'lock_screen': r'\b(lock (the )?screen|lock pc|lock computer)\b',
        'shutdown': r'\b(shut down|shutdown|turn off the (pc|computer|system)|power off)\b',
        'restart': r'\b(restart|reboot|restart the (pc|computer|system)|reboot the (pc|computer|system))\b',
    }

    # Extended system control triggers — WiFi, Bluetooth, screenshots, processes
    EXTENSION_TRIGGERS: ClassVar[dict[str, str]] = {
        'wifi_scan': r'\b(scan (for )?wifi|wifi scan|search (for )?wifi|available (wifi|networks)|nearby (wifi|networks))\b',
        'wifi_connect': r'\b(connect (to )?wifi|join (the )?wifi|wifi connect)\b',
        'wifi_disconnect': r'\b(disconnect (from )?wifi|wifi disconnect|leave wifi)\b',
        'wifi_forget': r'\b(forget (the |this )?wifi|remove (the |this )?wifi)\b',
        'wifi_saved': r'\b(saved (wifi|networks)|my wifi networks|known (wifi|networks))\b',
        'wifi_status': r"\b(wifi status|what('?| i)s my wifi|which wifi|current wifi|wifi info|network status)\b",
        'bt_scan': r'\b(scan (for )?bluetooth|bluetooth scan|find (bluetooth )?devices|nearby bluetooth)\b',
        'bt_connect': r'\b(connect (my |the )?(headphones|earbuds|earphones|speaker|airdopes|airpods|bluetooth))\b',
        'bt_disconnect': r'\b(disconnect (my |the )?(headphones|earbuds|earphones|speaker|airdopes|airpods|bluetooth))\b',
        'bt_pair': r'\b(pair (my |the |a )?(headphones|earbuds|earphones|speaker|device|airdopes|airpods)|bluetooth pair)\b',
        'bt_status': r'\b(bluetooth status|bluetooth info|bluetooth devices|my (bluetooth )?devices)\b',
        'bt_audio_route': r'\b(route audio|switch audio|audio (to|through)|play (through|on))\b',
        'screenshot_full': r'\b(take (a )?screenshot|full screenshot|capture (the )?screen|screen capture)\b',
        'screenshot_region': r'\b(region screenshot|screenshot (a )?region|capture (a )?region|select (and )?screenshot)\b',
        'screenshot_window': r'\b(window screenshot|screenshot (this |active |current )?window|capture (this |active |current )?window)\b',
        'process_list': r"\b(list processes|top processes|running processes|show processes|what('?| i)s running)\b",
        'process_kill': r'\b(kill (the )?process|stop (the )?process|end (the )?process|terminate (the )?process|force quit)\b',
    }

    # Conversational statement / troubleshooting / status check patterns
    CONVERSATIONAL_INQUIRY_PATTERNS: ClassVar[list[str]] = [
        r'^(why|how|what|when|where|who|is|are|can you explain|tell me|could you)\b',
        r'\b(not working|showing|unavailable|failed|error|reason why|problem|issue|troubleshoot|help me with)\b',
        r'\b(what should (i|we) do|how do (i|we))\b',
    ]

    @staticmethod
    def device_targets(text: str) -> set[str]:
        """Select devices from this utterance, never from previous model context.

        Quoted content is data (e.g. text being typed), not a device instruction.
        Negated phone references cannot authorize the Android adapter.
        """
        masked = mask_protected(text or '')
        live = masked.casefold()
        live = re.sub(
            r"\b(?:not|never|don't|do not|without)\s+"
            r'(?:(?:on|from|using|use|control|touch|the|my|this|a|your|android)\s+)*'
            r'(?:phone|mobile|smartphone)\b', ' ', live)
        targets = set()
        if re.search(r'\b(phone|mobile|android|smartphone|vivo)\b', live):
            targets.add('phone')
        if re.search(r'\b(pc|computer|desktop|laptop)\b', live):
            targets.add('pc')
        return targets or {'pc'}

    @staticmethod
    def _is_action_request(text: str) -> bool:
        text = re.sub(r'^\s*(?:hey\s+jarvis|jarvis|bhai|yaar)\b[\s,:-]*', '', text, flags=re.IGNORECASE)
        for _ in range(4):
            stripped = re.sub(
                r'^(?:(?:can|could|would|will) you\s+|'
                r'(?:kya aap|kya tum|zara|ek baar|bhai|yaar)\s+|'
                r'(?:please|kindly|first|then|now)\b[\s,:-]*)',
                '', text, flags=re.IGNORECASE)
            if stripped == text:
                break
            text = stripped
        return bool(re.match(
            r'^(open|launch|close|focus|switch|move|resize|maximize|minimize|set|increase|'
            r'decrease|reduce|raise|lower|turn|mute|unmute|play|pause|resume|stop|start|'
            r'click|tap|scroll|type|write|enter|input|insert|fill|put|likho|likh|press|copy|paste|send|call|dial|pair|connect|disconnect)\b',
            text, flags=re.IGNORECASE))

    @classmethod
    def normalize_text(cls, text: str) -> str:
        """Apply phonetic normalization, whitespace cleanup, and dialect corrections."""
        if not text or not isinstance(text, str):
            return ""
        leading_space = " " if text.startswith(" ") else ""
        trailing_space = " " if text.endswith(" ") else ""
        normalized = text.strip()

        from .command_values import transform_unprotected
        def clean(fragment):
            for pattern, replacement in cls.PHONETIC_REPLACEMENTS:
                fragment = re.sub(pattern, replacement, fragment, flags=re.IGNORECASE)
            return re.sub(r'\s+', ' ', fragment)
        normalized = transform_unprotected(normalized, clean)
        res = normalized.strip()
        if not res:
            return ""
        return leading_space + res + trailing_space

    @classmethod
    def analyze(cls, text: str) -> NLUResult:
        from .command_values import number_slots, parse_control_command
        result = cls._classify(text)
        command = parse_control_command(text)
        if command and command[0] == 'system_control':
            result.entities.update(control_arguments=command[1], values=number_slots(text))
        return result

    @classmethod
    def _classify(cls, text: str) -> NLUResult:
        """Classify user utterance into semantic intent category with entity extraction."""
        normalized = cls.normalize_text(text)
        from .command_values import mask_protected, standby_request, wake_request
        lower = mask_protected(normalized).casefold()

        # 1. Check Standby / Wake Intent
        if standby_request(text):
            return NLUResult(raw_text=text, normalized_text=normalized, category=IntentCategory.STANDBY,
                             confidence=0.95, suggested_action='enter_standby')
        if wake_request(text):
            return NLUResult(raw_text=text, normalized_text=normalized, category=IntentCategory.STANDBY,
                             confidence=0.95, suggested_action='wake')

        # 2. Check Hinglish Control Commands
        for pattern, action in cls.HINGLISH_CONTROL_PATTERNS:
            if re.search(pattern, lower):
                return NLUResult(
                    raw_text=text,
                    normalized_text=normalized,
                    category=IntentCategory.SYSTEM_CONTROL,
                    confidence=0.90,
                    suggested_action=action,
                )


        # 4. Check JARVIS Mode Intent (test mode / production mode / mode status)
        if re.search(r'\b(activate (the )?test(ing)? mode|switch to (the )?test(ing)? mode|enter test(ing)? mode|test(ing)? mode|dev mode|switch to (the )?dev(elopment)? mode)\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="switch_to_test_mode",
            )
        if re.search(r'\b(activate (the )?production mode|switch to (the )?production mode|enter production mode|production mode|prod mode|switch to (the )?prod mode)\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="switch_to_production_mode",
            )
        if re.search(r'\b(what mode are you in|check (jarvis )?mode|current (jarvis )?mode|jarvis mode status|which mode)\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="get_jarvis_mode",
            )

        # Check explicit confirmation / cancellation of held actions
        stripped_short = lower.strip(' .!')
        if re.fullmatch(r'\b(yes|confirm|proceed|do it|sure|yeah|yep|go ahead|affirmative|yes please)\b', stripped_short):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="confirm_action",
            )
        if re.fullmatch(r'\b(no|cancel|stop|abort|don\'t|dont|nevermind|wait)\b', stripped_short):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="cancel_action",
            )

        # Check explicit shutdown / restart / lock triggers
        if re.search(r'\b(shut down|shutdown|turn off the (pc|computer|system)|power off)\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="shutdown",
            )
        if re.search(r'\b(restart|reboot|restart the (pc|computer|system)|reboot the (pc|computer|system))\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="restart",
            )
        if re.search(r'\b(lock (the )?screen|lock pc|lock computer)\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.SYSTEM_CONTROL,
                confidence=0.95,
                suggested_action="lock_screen",
            )

        # Polite action requests are commands, even when phrased as a question.
        # Keep explanatory questions such as "why/how does ..." conversational.
        if cls._is_action_request(lower):
            return NLUResult(
                raw_text=text, normalized_text=normalized,
                category=(IntentCategory.PHONE_CONTROL if 'phone' in cls.device_targets(normalized)
                          else IntentCategory.SYSTEM_CONTROL),
                confidence=0.90,
            )

        # 4. Check Conversational Inquiry or Troubleshooting Report
        # If the user is reporting a problem, error, or asking what to do (even if mentioning "connection" or "phone"):
        is_hinglish_inquiry = any(re.search(pat, lower) for pat in cls.HINGLISH_INQUIRY_PATTERNS)
        is_general_inquiry = any(re.search(pat, lower) for pat in cls.CONVERSATIONAL_INQUIRY_PATTERNS)
        
        # Check specifically for problem reporting like:
        # "But it's still showing the PC unavailable connection..."
        # "The reason why it's showing hotspot..."
        # "Hum kya kare ringtone..."
        is_status_or_problem_report = bool(re.search(
            r'\b(still showing|unavailable connection|why it\'s showing|reason why|not connecting|error|problem)\b',
            lower
        ))

        if is_hinglish_inquiry or is_general_inquiry or is_status_or_problem_report:
            entities = {}
            if 'ringtone' in lower:
                entities['topic'] = 'ringtone'
            if 'connection' in lower or 'hotspot' in lower:
                entities['topic'] = 'network_connection'
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.CONVERSATIONAL,
                confidence=0.90,
                entities=entities,
                is_conversational_inquiry=True,
            )

        # 5. Check Extended System Control Triggers (WiFi, BT, Screenshots, Processes)
        for action, pattern in cls.EXTENSION_TRIGGERS.items():
            if re.search(pattern, lower):
                return NLUResult(
                    raw_text=text,
                    normalized_text=normalized,
                    category=IntentCategory.SYSTEM_CONTROL,
                    confidence=0.90,
                    suggested_action=action,
                )

        # 6. Check System Control Triggers
        for action, pattern in cls.SYSTEM_CONTROL_TRIGGERS.items():
            if re.search(pattern, lower):
                return NLUResult(
                    raw_text=text,
                    normalized_text=normalized,
                    category=IntentCategory.SYSTEM_CONTROL,
                    confidence=0.85,
                    suggested_action=action,
                )

        # 6. Check Phone Control Actions
        if re.search(r'\b(call|dial|phone call|ring)\b', lower) and not is_status_or_problem_report:
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.PHONE_CONTROL,
                confidence=0.80,
                suggested_action="phone_call",
            )

        # 7. Check Memory Intent
        if re.search(r'\b(what did (we|i) (talk|say|discuss)|recall conversation|past conversation|yesterday)\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.MEMORY,
                confidence=0.90,
                suggested_action="recall_conversation",
            )

        # 8. Check Vision Intent
        if re.search(r'\b(look at my screen|screen share|vision mode|camera preview|picture in picture)\b', lower):
            return NLUResult(
                raw_text=text,
                normalized_text=normalized,
                category=IntentCategory.VISION,
                confidence=0.90,
                suggested_action="control_vision_mode",
            )


        # Default to Conversational / Unknown
        return NLUResult(
            raw_text=text,
            normalized_text=normalized,
            category=IntentCategory.CONVERSATIONAL,
            confidence=0.50,
            is_conversational_inquiry=True,
        )

    @classmethod
    def validate_tool_intent(cls, tool_name: str, arguments: dict, user_text: str) -> tuple[bool, str]:
        """Validate whether a model-proposed tool call matches the user's natural language intent.

        Returns (allowed: bool, guidance_message: str).
        """
        if tool_name == 'start_task' and not task_allows_awareness(tool_name, arguments):
            return False, 'Workspace content reads, vision controls, and collection changes require a direct request, not a task plan.'
        local = cls.resolve_local_command(user_text)
        if tool_name == 'execute_domain_tool':
            nested = _domain_call(arguments)
            if nested is None:
                return False, 'Invalid domain tool request.'
            return cls.validate_tool_intent(*nested, user_text)
        literal_request = typing_request(user_text or '')
        if literal_request and tool_name not in ('type_text', 'input.type'):
            return False, 'Only type the dictated text. Do not perform actions described in it.'
        if local and local[0] == 'system_query' and local[1].get('topic') == 'time' and (tool_name, arguments) != local:
            return False, 'Use only the read-only system_query tool with topic="time" and the requested timezone.'
        if tool_name == 'capability_run':
            from .capability_registry import checked_request, map_to_executor_call
            try:
                spec = checked_request(**arguments)
            except (TypeError, ValueError) as error:
                return False, str(error)
            if cls.device_targets(user_text) == {'phone'}:
                return False, 'The desktop catalog cannot act on a phone.'
            if workspace_action(tool_name, arguments) and not _workspace_requested('read_active_window', user_text):
                return False, 'Only inspect a window on an explicit matching request.'
            mapped = map_to_executor_call(spec.name, arguments.get('target','local'), arguments.get('params'))
            if mapped and mapped[0] != tool_name:
                return cls.validate_tool_intent(*mapped, user_text)
            return bool(mapped), '' if mapped else 'No matching capability.'
        if tool_name == _VISION_MODE_TOOL or tool_name in _VISION_CAPTURE_TOOLS:
            if not _vision_requested(tool_name, arguments, user_text):
                return False, 'Vision requires an explicit current-turn request for the matching source and operation.'
            return True, ''
        if tool_name in _SCREEN_TOOLS:
            action = workspace_action(tool_name, arguments)
            if not action or not _workspace_requested(action, user_text):
                return False, 'Screen inspection requires an explicit request for the matching screen or active window.'
            return True, ''
        if tool_name in ('workspace_awareness', 'read_terminal'):
            action = workspace_action(tool_name, arguments)
            if action is None:
                return False, 'Invalid workspace awareness action.'
            if action != 'status' and not _workspace_requested(action, user_text):
                return False, 'Workspace content access and collection changes require an explicit matching user request.'
            return True, ''

        from .command_values import control_value_guidance
        guidance = control_value_guidance(tool_name, arguments, user_text)
        if guidance:
            return False, guidance

        targets = cls.device_targets(user_text)
        if tool_name.startswith('phone_') and tool_name != 'phone_pair' and 'phone' not in targets:
            conversational = (tool_name in {'phone_list_contacts', 'phone_call'} and
                              cls.analyze(user_text).is_conversational_inquiry)
            return False, (
                ('The user is asking a conversational question. Answer their inquiry. ' if conversational else '') +
                'This request targets the PC by default. Use the matching PC tool. '
                'Android phone control requires an explicit phone/mobile target in the current user request; '
                'previous phone requests do not change the default.'
            )
        pc_tools = {'launch_app', 'open_application', 'open_website', 'open_page', 'browser_task',
                    'system_control', 'system_control_extension', 'system_power', 'lock_screen',
                    'shutdown_system', 'restart_system', 'confirm_last', 'cancel_last',
                    'confirm_system_action', 'cancel_system_action', 'hypr_dispatch', 'hypr_query',
                    'list_applications', 'list_windows', 'list_workspaces', 'read_screen',
                    'type_text', 'input.type', 'press_key', 'send_shortcut', 'set_volume', 'set_brightness',
                    'switch_workspace', 'manage_window', 'focus_window', 'omarchy_cli', 'omarchy_help'}
        if targets == {'phone'} and tool_name in pc_tools:
            return False, 'The user explicitly targeted the phone; do not act on the PC.'
        if tool_name in {'type_text', 'input.type'}:
            if literal_request and arguments == literal_request:
                return True, ''
            if literal_request and isinstance(arguments, dict) and arguments.get('target_window'):
                return False, 'Do not redirect dictation away from the requested field.'
            raw_text = (arguments.get('text') if isinstance(arguments, dict) else '')
            utterance = user_text or ''
            command_text = mask_protected(utterance)
            target_field = arguments.get('target_field') if isinstance(arguments, dict) else None
            if target_field is not None and (
                    not isinstance(target_field, str) or not target_field.strip()
                    or len(target_field) > 128 or not target_field.isprintable()
                    or not re.search(r'\b(?:in|into)\s+(?:the |my |this )?' + re.escape(target_field.strip())
                                     + r'(?!\w)', command_text, re.IGNORECASE)):
                return False, 'Only target an editable field explicitly named in the current request.'
            entry_pattern = r'\b(?:type|write|enter|input|insert|fill(?:\s+in)?|put|add\s+(?:(?:the|a)\s+)?prompt|likho|likh(?:\s+do)?)\b'
            entries = list(re.finditer(entry_pattern, command_text, re.IGNORECASE))
            explicit_entry = None
            for entry in entries:
                if (entry.group().casefold() == 'enter' and
                        re.search(r'\b(?:press|hit|tap)(?:\s+the)?\s*$', command_text[:entry.start()], re.IGNORECASE)):
                    continue
                if (explicit_entry is None or
                        re.search(r'[,;.!?]|\b(?:but|however|instead|then|and)\b',
                                  command_text[explicit_entry.end():entry.start()], re.IGNORECASE)):
                    explicit_entry = entry
            if explicit_entry:
                prior = command_text[:explicit_entry.start()]
                separators = list(re.finditer(r'[,;.!?]|\b(?:but|however|instead|then|and)\b', prior, re.IGNORECASE))
                prior_clause = prior[separators[-1].end():] if separators else prior
                negated_entry = re.search(
                    r"\b(?:don'?t|do\s+not|didn'?t|did\s+not|never|cannot|can'?t|should\s+not|shouldn't|"
                    r"must\s+not|mustn't|will\s+not|won't|would\s+not|wouldn't|not|no|without|avoid|"
                    r"refuse\s+to)\b(?:\s+\w+){0,5}\s*$",
                    prior_clause.replace('’', "'"),
                    re.IGNORECASE,
                )
                if negated_entry:
                    return False, 'The user explicitly declined text entry in this turn.'
            literal = raw_text if isinstance(raw_text, str) and raw_text.strip() else ''
            spoken_text = utterance[explicit_entry.end():] if explicit_entry else ''
            if literal:
                left = r'(?<!\w)' if literal[0].isalnum() or literal[0] == '_' else ''
                right = r'(?!\w)' if literal[-1].isalnum() or literal[-1] == '_' else ''
                raw_match = re.search(left + re.escape(literal) + right, spoken_text, re.IGNORECASE)
            else:
                raw_match = None
            if not (literal and explicit_entry and raw_match):
                return False, ('Literal typing requires an explicit text-entry request in the current turn; '
                               'model may not substitute or translate the spoken text.')
            if re.search(
                    r"\b(?:never\s+mind|cancel(?:\s+(?:that|it))?|stop\s+typing|"
                    r"(?:i\s+)?(?:do\s+not|don'?t|didn'?t)\s+want\s+(?:that|it|this)|"
                    r"(?:i\s+)?changed\s+my\s+mind)\b|"
                    r"\bbut\s+no\s*[.!?]?\s*$",
                    spoken_text[raw_match.end():].replace('’', "'"),
                    re.IGNORECASE,
            ):
                return False, 'The user withdrew the text-entry request.'
            if isinstance(arguments, dict) and arguments.get('press_enter'):
                # A destination such as "in the search box" is not a request to submit.
                end = explicit_entry.end() + raw_match.end()
                suffix = command_text[end:]
                other_words = command_text[:explicit_entry.end() + raw_match.start()] + ' ' + suffix
                negated_enter = re.search(
                    r"\b(?:do\s+not|don'?t|never|without|not\s+to|no)\s+"
                    r"(?:(?:press|hit|tap|pressing)\s+(?:the\s+)?(?:enter|return)|"
                    r"submit(?:ting)?|send(?:ing)?|search(?:ing)?|enter|return)\b",
                    other_words.replace('’', "'"),
                    re.IGNORECASE,
                )
                explicit_enter = re.search(
                    r'(?:^\s*(?:press|hit|tap)\s+(?:the\s+)?(?:enter|return)|'
                    r'(?:[,;.]|\b(?:and|then))\s+(?:please\s+)?'
                    r'(?:(?:press|hit|tap)\s+(?:the\s+)?(?:enter|return)|(?:submit|send|search)(?:\s+it)?))'
                    r'(?:\s+please)?[.!?]?\s*$',
                    suffix,
                    re.IGNORECASE,
                )
                if negated_enter or not explicit_enter:
                    return False, 'Pressing Enter requires an explicit submit, search, or Enter/Return request.'
        if tool_name == 'enter_standby':
            from .command_values import standby_request
            return ((True, '') if standby_request(user_text)
                    else (False, 'User did not command to enter standby mode.'))

        if tool_name == 'wake':
            from .command_values import wake_request
            return ((True, '') if wake_request(user_text)
                    else (False, 'User did not command to wake JARVIS.'))

        if not user_text and tool_name != 'phone_pair':
            return True, ""

        lower_user = mask_protected(user_text).casefold() if user_text else ''
        platform_names = [
            'linkedin', 'github', 'slack', 'notion', 'spotify', 'google calendar', 'gcal',
            'google drive', 'gdrive', 'google sheets', 'gsheets', 'google docs', 'gdocs',
            'google workspace', 'google', 'gmail', 'discord', 'linear', 'jira', 'trello',
            'twitter', 'asana', 'zoom', 'airtable', 'hubspot', 'salesforce', 'figma',
            'gitlab', 'reddit', 'dropbox', 'clickup', 'whatsapp', 'telegram', 'stripe',
            'zendesk', 'shopify', 'teams', 'outlook', 'todoist'
        ]
        detected_platform = None
        for p in platform_names:
            if re.search(r'\b' + re.escape(p) + r'\b', lower_user):
                detected_platform = p
                break

        auth_page_tools = {'github_authorize', 'google_authorize', 'open_platform_authorization', 'connect_platform'}
        auth_word_pattern = (
            r'\b(authori[zs]e|authori[zs]ation|authori[zs]ing|authori[zs]ed|'
            r'auth|authenticat(e|ion|ing|ed)|re-?authori[zs]e|re-?authenticat(e|ion)|'
            r'login\s*page|log\s*in|sign\s*in|connect|reconnect|link|re-?link|'
            r'integrat(e|ion)|set\s*up|setup|sync|access)\b'
        )
        has_auth_word = bool(re.search(auth_word_pattern, lower_user))

        is_connection_status_intent = bool(re.search(
            r'\b(is\s*it\s*connect(ed|ing)?|connecting\s*to\s*those\s*or\s*not|connected\s*or\s*not|connecting\s*or\s*not|check\s*connection|status\s*of\s*connection|connection\s*status)\b',
            lower_user
        ) or (re.search(r'\b(is|are|check|verify)\b.*\b(connect(ed|ing)?|linked)\b', lower_user) and (detected_platform or 'platform' in lower_user or 'service' in lower_user)))

        # Rule: Status inquiries must NEVER open an authorization page
        if is_connection_status_intent:
            if tool_name in auth_page_tools:
                target = detected_platform or arguments.get('platform') or 'the platform'
                if target in ('github', 'gh', 'git') or tool_name == 'github_authorize':
                    log.info('NLU Gate blocked %s: user asked for connection status ("%s")', tool_name, user_text)
                    return False, (
                        f"The user is asking whether GitHub is connected or not: '{user_text}'. "
                        "Do NOT open the authorization page or invoke github_authorize. "
                        "Invoke native 'github_connection_status' instead to check and report connection status."
                    )
                if target in ('google', 'google workspace', 'google calendar', 'gcal', 'calendar', 'google drive', 'gdrive', 'drive', 'google sheets', 'gsheets', 'sheets', 'google docs', 'gdocs', 'docs', 'gmail', 'mail') or tool_name == 'google_authorize':
                    log.info('NLU Gate blocked %s: user asked for connection status ("%s")', tool_name, user_text)
                    return False, (
                        f"The user is asking whether Google Workspace is connected or not: '{user_text}'. "
                        "Do NOT open the authorization page or invoke google_authorize. "
                        "Invoke native 'google_connection_status' instead to check and report connection status."
                    )
                log.info('NLU Gate blocked %s: user asked for connection status ("%s")', tool_name, user_text)
                return False, (
                    f"The user is asking whether {target} is connected or connecting: '{user_text}'. "
                    f"Do NOT open the authorization page or invoke {tool_name}. "
                    f"Invoke 'check_platform_connection' with platform='{target}' instead to check and report status."
                )

            if tool_name in ('open_website', 'open_application', 'launch_app', 'open_page', 'web_search'):
                if tool_name == 'web_search' and re.search(r'\b(search|find|lookup|look\s*up|google|query)\b', lower_user):
                    pass
                else:
                    target = detected_platform or 'the platform'
                    log.info('NLU Gate redirected %s to status tool: "%s"', tool_name, user_text)
                    if target in ('github', 'gh', 'git'):
                        return False, f"The user is asking whether GitHub is connected. Invoke 'github_connection_status' instead of {tool_name}."
                    if target in ('google', 'google workspace', 'google calendar', 'gcal', 'calendar', 'google drive', 'gdrive', 'drive', 'google sheets', 'gsheets', 'sheets', 'google docs', 'gdocs', 'docs', 'gmail', 'mail'):
                        return False, f"The user is asking whether Google Workspace is connected. Invoke 'google_connection_status' instead of {tool_name}."
                    return False, f"The user is asking whether {target} is connected or connecting. Invoke 'check_platform_connection' with platform='{target}' instead of {tool_name}."
        # Rule: Authorization page tools require an explicit authorization-related keyword
        if tool_name in auth_page_tools:
            if not has_auth_word:
                log.info('NLU Gate blocked %s: no authorization-related word in utterance ("%s")', tool_name, user_text)
                if tool_name == 'github_authorize':
                    return False, (
                        "Do NOT invoke github_authorize. The user asked: "
                        f"'{user_text}'. All repositories and agent architectures are local on this PC ({Path(__file__).resolve().parents[1]} and ~/.gemini/config/plugins/agency-agents). "
                        "Use local inspection tools (such as list_files, search_files, read_file) or discuss the repository directly."
                    )
                return False, (
                    f"Do NOT invoke '{tool_name}' (do not open the authorization page). "
                    "The user did not mention any authorization-related keyword (authorize, auth, authenticate, login page, sign in, connect, link). "
                    f"Utterance was: '{user_text}'. Address their inquiry or use inspection/read tools without opening an authorization page."
                )

            # User DID mention an auth word; enforce native GitHub & Google routing
            if tool_name in ('open_platform_authorization', 'connect_platform'):
                target_platform = (arguments.get('platform') or detected_platform or '').strip().lower()
                if target_platform in ('github', 'gh', 'git'):
                    return False, "For GitHub authorization, invoke native 'github_authorize' instead of Composio tools."
                if target_platform in ('google', 'google workspace', 'workspace', 'google calendar', 'gcal', 'calendar', 'google drive', 'gdrive', 'drive', 'google sheets', 'gsheets', 'sheets', 'google docs', 'gdocs', 'docs', 'gmail', 'mail'):
                    return False, "For Google Workspace authorization, invoke native 'google_authorize' instead of Composio tools."

            if tool_name == 'github_authorize' and not any(w in lower_user for w in ('github', 'git', 'repo', 'code')):
                return False, "The user did not request GitHub authorization."

            if tool_name == 'google_authorize' and not any(w in lower_user for w in ('google', 'workspace', 'gmail', 'calendar', 'drive', 'docs', 'sheets')):
                return False, "The user did not request Google Workspace authorization."


            return True, ""

        # Gating check_platform_connection for native platforms
        if tool_name == 'check_platform_connection':
            target_platform = (arguments.get('platform') or detected_platform or '').strip().lower()
            if target_platform in ('github', 'gh', 'git'):
                return False, "For GitHub connection status, invoke native 'github_connection_status' instead of check_platform_connection."
            if target_platform in ('google', 'google workspace', 'workspace', 'google calendar', 'gcal', 'calendar', 'google drive', 'gdrive', 'drive', 'google sheets', 'gsheets', 'sheets', 'google docs', 'gdocs', 'docs', 'gmail', 'mail'):
                return False, "For Google Workspace connection status, invoke native 'google_connection_status' instead of check_platform_connection."
            return True, ""

        # Gating execute_platform_action for native platforms
        if tool_name == 'execute_platform_action':
            target_platform = (arguments.get('platform') or detected_platform or '').strip().lower()
            if target_platform in ('github', 'gh', 'git'):
                return False, "GitHub is configured natively on JARVIS OS. Use native GitHub tools (github_list_repositories, github_list_issues, etc.) instead of execute_platform_action."
            if target_platform in ('google', 'google workspace', 'workspace', 'google calendar', 'gcal', 'calendar', 'google drive', 'gdrive', 'drive', 'google sheets', 'gsheets', 'sheets', 'google docs', 'gdocs', 'docs', 'gmail', 'mail'):
                return False, "Google Workspace is configured natively on JARVIS OS. Use native Google Workspace tools (gmail_search, calendar_list_events, drive_search_files, etc.) instead of execute_platform_action."
            return True, ""

        if tool_name in ('list_connected_platforms', 'disconnect_platform', 'github_connection_status', 'google_connection_status'):
            return True, ""

        # Redirect open_website when user explicitly requested to connect/authorize a platform
        is_open_app_intent = bool(re.search(r'\b(open|launch|start|run|go\s*to|visit|browse|show|view)\b', lower_user))
        is_explicit_auth_intent = bool(re.search(r'\b(authori[zs]\w*|auth\b|oauth|login\s*page|sign\s*in\s*page|auth\s*page|authorization\s*page|connect\s+(to\s+)?(my\s+)?(account|platform|service))\b', lower_user) or lower_user.strip().startswith('connect to ') or 'connect to' in lower_user)
        if (has_auth_word and
                (detected_platform or any(w in lower_user for w in ('platform', 'service', 'account', 'authorization page', 'login page'))) and
                tool_name in ('open_website', 'open_application', 'launch_app', 'open_page', 'browser_task') and
                not (is_open_app_intent and not is_explicit_auth_intent)):
            target = detected_platform or 'the platform'
            log.info('NLU Gate redirected %s to platform integration: "%s"', tool_name, user_text)
            if target in ('github', 'gh', 'git') or 'github' in lower_user:
                return False, f"The user wants to connect to or authorize GitHub. Do NOT invoke {tool_name}. Invoke native 'github_authorize' instead, which opens the OAuth page."
            if target in ('google', 'google workspace', 'google calendar', 'gcal', 'calendar', 'google drive', 'gdrive', 'drive', 'google sheets', 'gsheets', 'sheets', 'google docs', 'gdocs', 'docs', 'gmail', 'mail') or 'google' in lower_user:
                return False, f"The user wants to connect to or authorize Google Workspace. Do NOT invoke {tool_name}. Invoke native 'google_authorize' instead, which opens the OAuth page."
            return False, (
                f"The user wants to connect to or authorize {target}. "
                f"Do NOT invoke {tool_name}. "
                f"Invoke 'connect_platform' (or 'open_platform_authorization') with platform='{target}' instead, "
                "which generates the direct OAuth link and opens the authorization page."
            )

        analysis = cls.analyze(user_text)

        if tool_name == 'phone_pair':
            return False, 'Phone companion pairing is unavailable.'

        # Guard 2: Block media or contact tools when asking conversational questions (e.g. "Hum kya kare ringtone")
        if analysis.is_conversational_inquiry and analysis.category == IntentCategory.CONVERSATIONAL:
            # If the user is asking a question or explaining an issue, block intrusive actions
            intrusive_tools = {'system_control_extension', 'phone_list_contacts', 'phone_call', 'phone_pair'}
            if tool_name in intrusive_tools:
                log.info('NLU Gate blocked %s for conversational query: "%s"', tool_name, user_text)
                topic = analysis.entities.get('topic', 'the topic')
                return False, (
                    f"The user is asking a conversational question or seeking advice regarding {topic}: '{user_text}'. "
                    f"Do NOT execute tool '{tool_name}'. "
                    f"Please respond directly in spoken words with clear advice or explanation."
                )

        return True, ""

    CONFIRM_COLLOQUIAL_FILLERS = frozenset({
        "please", "pls", "plz", "thanks", "thank", "you", "yeah", "yep", "ok", "okay",
        "now", "bhai", "yaar", "jarvis", "toh", "sir", "just", "for sure", "right now",
        "man", "boss", "bro", "definitely", "sure", "well", "so", "actually",
        "to", "me", "with", "it", "that", "for", "all", "good",
    })

    @classmethod
    def evaluate_confirmation(
        cls,
        heard_phrase: str,
        confirm_words: list[str] | set[str] | None = None,
        cancel_words: list[str] | set[str] | None = None,
        held_action: str = "",
    ) -> ConfirmationDecision:
        """Deterministically evaluate if heard_phrase affirms, declines, or ambivalently addresses held_action.

        Enforces strict fail-closed negation precedence.
        """
        if not heard_phrase or not heard_phrase.strip():
            return ConfirmationDecision.AMBIGUOUS

        from .config import DEFAULT_CANCEL_WORDS, DEFAULT_CONFIRM_WORDS

        # 1. Phonetic normalization & whitespace stripping
        normalized = cls.normalize_text(heard_phrase)
        cleaned = re.sub(r"[^\w\s']+", " ", normalized.casefold()).strip()
        tokens = cleaned.split()
        if not tokens:
            return ConfirmationDecision.AMBIGUOUS

        confirm_set = {
            re.sub(r"[^\w\s']+", " ", c.casefold()).strip()
            for c in (confirm_words if confirm_words is not None else DEFAULT_CONFIRM_WORDS)
        }
        cancel_set = {
            re.sub(r"[^\w\s']+", " ", c.casefold()).strip()
            for c in (cancel_words if cancel_words is not None else DEFAULT_CANCEL_WORDS)
        }

        # 2. Strict Negation & Decline Precedence (Tier 1)
        # Any occurrence of cancel words or explicit negation tokens forces DECLINED.
        # This overrides any simultaneous affirmative words (e.g., "yeah no", "haan mat karo").
        for cancel_phrase in cancel_set:
            if cancel_phrase and (cleaned == cancel_phrase or re.search(r'\b' + re.escape(cancel_phrase) + r'\b', cleaned)):
                log.info("Confirmation decision DECLINED (cancel word match '%s'): '%s'", cancel_phrase, heard_phrase)
                return ConfirmationDecision.DECLINED

        # Check token-level negation patterns
        negation_pattern = re.compile(
            r"\b(don't|dont|do not|never|not|no|nope|nah|mat|nahi|nahin|ruko|ruk jao|rehne do|band karo|abort|cancel|forget it|leave it)\b",
            re.IGNORECASE,
        )
        if negation_pattern.search(cleaned):
            log.info("Confirmation decision DECLINED (negation match): '%s'", heard_phrase)
            return ConfirmationDecision.DECLINED

        # 3. Interrogative / Question Check (Tier 2)
        # Conversational questions about the action (e.g. "what time is it?", "why would I do that?", "are you sure?")
        # should remain AMBIGUOUS rather than accidentally affirming.
        if "?" in heard_phrase:
            log.info("Confirmation decision AMBIGUOUS (question mark present): '%s'", heard_phrase)
            return ConfirmationDecision.AMBIGUOUS

        interrogative_pattern = re.compile(
            r"\b(why|how|what|when|where|who|which|is it|will it|are you|can you|kya|kyun|kaise|kab|kahan)\b",
            re.IGNORECASE,
        )
        if interrogative_pattern.search(cleaned):
            log.info("Confirmation decision AMBIGUOUS (interrogative query): '%s'", heard_phrase)
            return ConfirmationDecision.AMBIGUOUS

        # 4. Affirmative Assent Alignment (Tier 3)
        # Check exact and substring match against confirm_set
        for conf in confirm_set:
            if not conf:
                continue
            if cleaned == conf:
                log.info("Confirmation decision AFFIRMED (exact match '%s'): '%s'", conf, heard_phrase)
                return ConfirmationDecision.AFFIRMED
            # Match prefix + fillers or fillers + suffix
            if cleaned.startswith(conf + " "):
                rest = cleaned[len(conf):].split()
                if rest and all(t in cls.CONFIRM_COLLOQUIAL_FILLERS for t in rest):
                    log.info("Confirmation decision AFFIRMED (prefix '%s' + fillers): '%s'", conf, heard_phrase)
                    return ConfirmationDecision.AFFIRMED
            if cleaned.endswith(" " + conf):
                lead = cleaned[:-len(conf)].split()
                if lead and all(t in cls.CONFIRM_COLLOQUIAL_FILLERS for t in lead):
                    log.info("Confirmation decision AFFIRMED (fillers + suffix '%s'): '%s'", conf, heard_phrase)
                    return ConfirmationDecision.AFFIRMED

        # Check if stripping all fillers leaves a known confirm word
        non_filler_tokens = [t for t in tokens if t not in cls.CONFIRM_COLLOQUIAL_FILLERS]
        if non_filler_tokens:
            reduced = " ".join(non_filler_tokens)
            if reduced in confirm_set:
                log.info("Confirmation decision AFFIRMED (reduced filler match '%s'): '%s'", reduced, heard_phrase)
                return ConfirmationDecision.AFFIRMED
            if all(t in confirm_set for t in non_filler_tokens):
                log.info("Confirmation decision AFFIRMED (all affirmative tokens): '%s'", heard_phrase)
                return ConfirmationDecision.AFFIRMED

        # Check contextual match with held action (e.g. "reboot now" or "reboot" when held is "reboot the system")
        if held_action:
            clean_held = re.sub(r"[^\w\s']+", " ", held_action.casefold()).strip()
            held_keywords = [
                kw for kw in clean_held.split()
                if kw not in ("the", "system", "pc", "computer", "action", "last") and len(kw) > 2
            ]
            ignored = {"the", "system", "pc", "computer", "action", "last"}
            phrase_tokens = [token for token in non_filler_tokens if token not in ignored]
            action_tokens = [
                token for token in clean_held.split()
                if token not in cls.CONFIRM_COLLOQUIAL_FILLERS and token not in ignored
            ]
            # A spoken assent can repeat the held operation ("proceed with
            # reboot"). Only strip a recognized affirmative prefix, then match
            # the remaining operation to the exact held action.
            for conf in sorted(confirm_set, key=len, reverse=True):
                conf_tokens = conf.split()
                if phrase_tokens[:len(conf_tokens)] == conf_tokens:
                    phrase_tokens = phrase_tokens[len(conf_tokens):]
                    break
            aliases = {
                "restart": "restart", "reboot": "restart",
                "shutdown": "shutdown", "poweroff": "shutdown", "power_off": "shutdown",
            }
            phrase_action = [aliases.get(token, token) for token in phrase_tokens]
            held_action_tokens = [aliases.get(token, token) for token in action_tokens]
            if phrase_action and phrase_action == held_action_tokens:
                log.info("Confirmation decision AFFIRMED (affirmation + held action '%s'): '%s'", held_action, heard_phrase)
                return ConfirmationDecision.AFFIRMED
            remaining = iter(action_tokens)
            if (any(kw in phrase_tokens for kw in held_keywords)
                    and all(any(token == candidate for candidate in remaining) for token in phrase_tokens)):
                log.info("Confirmation decision AFFIRMED (ordered held-action match in '%s'): '%s'", held_action, heard_phrase)
                return ConfirmationDecision.AFFIRMED

        log.info("Confirmation decision AMBIGUOUS: '%s'", heard_phrase)
        return ConfirmationDecision.AMBIGUOUS

    @classmethod
    def resolve_local_command(cls, text: str) -> tuple[str, dict[str, Any]] | None:
        """Deterministically resolve unambiguous PC control/query commands to (tool, args)."""
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            return None
        from .command_values import parse_control_command

        parsed = parse_control_command(text)
        if parsed and parsed[0] == "system_control":
            return parsed

        clean = " ".join(cls.normalize_text(text).casefold().strip().rstrip(".!?").split())
        clean = clean.replace('\u2019', "'")
        clean = re.sub(r"^(?:(?:hey|ok|okay)\s+)?jarvis[,\s]+", "", clean)
        clean = re.sub(r"^(?:please\s+)", "", clean)
        clean = re.sub(r'^(?:(?:can|could|would|will) you )?(?:please )?', '', clean)
        if re.fullmatch(r'(?:stop looking|stop sharing my screen|turn off (?:the )?camera)', clean):
            return 'control_vision_mode', {'mode': 'off', 'action': 'stop'}
        if clean in ("what's the battery level", 'what is the battery level'):
            return 'system_query', {'topic': 'battery'}
        if clean == 'open my default browser':
            return 'launch_app', {'app': 'browser'}
        if clean in ('dns', 'dns server', 'dns servers', 'network dns', 'network dns servers'):
            return 'capability_run', {'capability': 'network.dns'}
        if not text.strip().endswith('?'):
            if re.fullmatch(r'(?:restart|reboot)\s+(?:(?:my|the)\s+)?(?:pc|computer|system|laptop)(?:\s+now)?', clean):
                return 'restart_system', {}
            if re.fullmatch(r'(?:shut down|shutdown|power off|turn off)\s+(?:(?:my|the)\s+)?(?:pc|computer|system|laptop)', clean):
                return 'shutdown_system', {}
            if re.fullmatch(r'lock(?:\s+(?:(?:my|the)\s+)?(?:screen|pc|computer|laptop|session))', clean):
                return 'lock_screen', {}
        if match := re.fullmatch(r'(?:check|show|inspect|get)(?: the)?(?: installed)? package(?: status| version| details)? (?:for )?([a-z0-9][a-z0-9+_.-]*)', clean):
            return 'capability_run', {'capability': 'package.state', 'target': match[1]}
        if match := re.fullmatch(r'(?:inspect|check|diagnose)(?: the)? (system |user )?(service|timer) ([a-zA-Z0-9_@.-]+)', clean):
            scope, kind, unit = match.groups()
            domain = ('system_' if scope == 'system ' else '') + kind
            action = 'diagnose' if clean.startswith('diagnose') and kind == 'service' else 'inspect'
            return 'capability_run', {'capability': f'{domain}.{action}', 'target': unit.removesuffix('.'+kind)+'.'+kind}
        if match := re.fullmatch(r'(?:what are|what is|show|list|check|get|tell me)(?: me)?(?: the| my)?(?: current| active)? (.+)', clean):
            capability = {
                'dns': 'network.dns', 'dns servers': 'network.dns', 'network diagnostics': 'network.diagnose',
                'network interfaces': 'network.interfaces', 'network routes': 'network.routes',
                'network usage': 'network.usage', 'wifi signal': 'network.signal', 'system health': 'system.health',
                'failed services': 'system.failed', 'usb devices': 'usb.list', 'storage devices': 'storage.list',
                'power profiles': 'power.profiles', 'audio devices': 'audio.devices', 'running applications': 'app.running',
                'bluetooth devices': 'bluetooth.list', 'running processes': 'process.list',
                'media players': 'media.list', 'cameras': 'camera.list', 'kernel modules': 'kernel.modules',
            }.get(match[1])
            if capability:
                return 'capability_run', {'capability': capability}
        if match := re.fullmatch(
                r"(?:what(?:\s+is|'s)?(?:\s+the)?\s+)?time(?:\s+is\s+it)?(?:\s+now)?\s+in\s+([a-z][a-z ]*)",
                clean,
        ):
            city = match[1].strip().replace(' ', '_')
            zones = [zone for zone in _timezone_names().values()
                     if zone.casefold().endswith('/' + city)]
            return ('system_query', {'topic': 'time', 'time_zone': zones[0]}) if len(zones) == 1 else None
        if match := re.fullmatch(
                r"(?:what(?:\s+is|'s)?(?:\s+the)?\s+)?time(?:\s+is\s+it)?(?:\s+now)?"
                r"(?:\s+in\s+(utc|[a-z_+-]+(?:/[a-z0-9_+-]+)+))?",
                clean,
        ):
            if match[1]:
                zone = _timezone_names().get(match[1])
                return ('system_query', {'topic': 'time', 'time_zone': zone}) if zone else None
            return 'system_query', {'topic': 'time'}

        # Volume & mute
        if m := re.fullmatch(r"(?:turn\s+(?:the\s+)?)?volume\s+(up|down)(?:\s+(?:by\s+)?(\d{1,2})\s*%?)?", clean):
            delta = int(m[2]) if m[2] else 5
            return "system_control", {"action": "volume_adjust", "value": delta if m[1] == "up" else -delta}
        if m := re.fullmatch(r"(?:increase|raise|turn up|decrease|lower|reduce|turn down)\s+(?:the\s+)?volume(?:\s+by\s+(\d{1,2})\s*%?)?", clean):
            delta = int(m[1]) if m[1] else 5
            up = clean.startswith(("increase", "raise", "turn up"))
            return "system_control", {"action": "volume_adjust", "value": delta if up else -delta}
        if clean in ("volume status", "check volume", "get volume", "what is the volume", "what's the volume"):
            return "system_control", {"action": "volume_get"}
        if re.fullmatch(r"mute(?:\s+(?:the\s+)?(?:audio|sound|volume|speaker|output))?", clean):
            return "system_control", {"action": "mute_set", "enabled": True}
        if re.fullmatch(r"unmute(?:\s+(?:the\s+)?(?:audio|sound|volume|speaker|output))?", clean):
            return "system_control", {"action": "mute_set", "enabled": False}
        if clean in ("mute status", "is audio muted"):
            return "system_control", {"action": "mute_get"}

        # Brightness
        if m := re.fullmatch(r"(?:turn\s+(?:the\s+)?)?brightness\s+(up|down)(?:\s+(?:by\s+)?(\d{1,2})\s*%?)?", clean):
            delta = int(m[2]) if m[2] else 5
            return "system_control", {"action": "brightness_adjust", "value": delta if m[1] == "up" else -delta}
        if m := re.fullmatch(r"(?:increase|raise|decrease|lower|reduce)\s+(?:the\s+)?brightness(?:\s+by\s+(\d{1,2})\s*%?)?", clean):
            delta = int(m[1]) if m[1] else 5
            up = clean.startswith(("increase", "raise"))
            return "system_control", {"action": "brightness_adjust", "value": delta if up else -delta}
        if clean in ("brightness status", "check brightness", "get brightness", "what is the brightness", "what's the brightness"):
            return "system_control", {"action": "brightness_get"}

        # Workspaces & windows
        if clean in ("active workspace", "current workspace", "workspace status", "what workspace am i on",
                     "what is the active workspace number", "what is my current workspace"):
            return "system_control", {"action": "workspace_get"}
        if clean in ("previous workspace", "back workspace", "workspace back"):
            return "system_control", {"action": "workspace_back"}
        if re.fullmatch(r'(?:list|show)(?: me)?(?: my| the)?(?: open)? windows|open windows', clean):
            return "hypr_query", {"kind": "clients"}
        if clean in ("list monitors", "list displays", "show displays", "show monitors"):
            return "hypr_query", {"kind": "monitors"}
        if re.fullmatch(r'(?:list|show)(?: me)?(?: my| the)?(?: active| open)? workspaces', clean):
            return "hypr_query", {"kind": "workspaces"}
        if clean in ("active window", "current window", "what window is focused", "which window is focused"):
            return "hypr_query", {"kind": "activewindow"}
        if m := re.fullmatch(r"focus\s+([a-z0-9._ -]{1,64})", clean):
            return "system_control", {"action": "window_focus", "target": m[1].strip()}
        if clean in ("center window", "center active window"):
            return "system_control", {"action": "window_center"}
        if clean in ("float window", "toggle float", "float active window"):
            return "system_control", {"action": "window_toggle_float"}
        if clean in ("fullscreen", "fullscreen window", "toggle fullscreen"):
            return "system_control", {"action": "window_fullscreen"}

        # Audio devices & packages
        if clean in ("list audio sinks", "audio sinks", "list speakers", "list output devices"):
            return "framework_execute", {"tool": "audio.sinks", "args": {}}
        if clean in ("list audio sources", "audio sources", "list microphones", "list input devices"):
            return "framework_execute", {"tool": "audio.sources", "args": {}}
        if clean in ("list audio devices", "audio devices"):
            return "system_query", {"topic": "audio"}
        if m := re.fullmatch(r"(?:search|find)\s+(?:for\s+)?package\s+([a-z0-9@._+-]{1,64})", clean):
            return "manage_packages", {"action": "search", "packages": [m[1]]}

        # Toggles & media
        if clean in ("nightlight status", "night light status"):
            return "system_control", {"action": "nightlight_get"}
        if clean in ("enable night light", "turn on night light", "night light on"):
            return "system_control", {"action": "nightlight_set", "enabled": True}
        if clean in ("disable night light", "turn off night light", "night light off"):
            return "system_control", {"action": "nightlight_set", "enabled": False}
        if clean in ("dnd status", "do not disturb status"):
            return "system_control", {"action": "dnd_get"}
        if clean in ("enable dnd", "enable do not disturb", "dnd on"):
            return "system_control", {"action": "dnd_set", "enabled": True}
        if clean in ("disable dnd", "disable do not disturb", "dnd off"):
            return "system_control", {"action": "dnd_set", "enabled": False}
        if clean in ("media status", "what is playing", "now playing"):
            return "system_control", {"action": "media_status"}
        if clean in ("play media", "play music", "resume media"):
            return "system_control", {"action": "media_play"}
        if clean in ("pause media", "pause music"):
            return "system_control", {"action": "media_pause"}
        if clean in ("next track", "next song", "skip track"):
            return "system_control", {"action": "media_next"}
        if clean in ("previous track", "previous song"):
            return "system_control", {"action": "media_previous"}

        # Network, Bluetooth, Processes, Screenshot, System Info
        if clean in ("wifi status", "network status"):
            return "system_control_extension", {"action": "network_status"}
        if clean in ("scan wifi", "wifi scan", "scan for wifi"):
            return "system_control_extension", {"action": "wifi_scan"}
        if clean in ("bluetooth status", "bt status"):
            return "system_control_extension", {"action": "bt_status"}
        if clean in ("list processes", "top processes", "running processes"):
            return "system_control_extension", {"action": "process_list"}
        if clean in ("take a screenshot", "take screenshot", "full screenshot", "screenshot"):
            return "system_control_extension", {"action": "screenshot_full"}
        if clean in ("read screen", "ocr screen", "read the screen"):
            return "read_screen", {"target": "screen"}
        for topic in ("memory", "disk", "battery", "uptime", "os", "temperature", "time", "audio"):
            if clean in (topic, f"{topic} status", f"check {topic}", f"system {topic}"):
                return "system_query", {"topic": topic}
        return None


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "eval":
        phrase = sys.argv[2]
        action = sys.argv[3] if len(sys.argv) > 3 else ""
        analysis = NLUEngine.analyze(phrase)
        decision = NLUEngine.evaluate_confirmation(phrase, held_action=action)
        print(json.dumps({
            "raw": phrase,
            "normalized": analysis.normalized_text,
            "category": analysis.category.value,
            "decision": decision.value,
        }, indent=2))
