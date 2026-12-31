"""Conservative recognition of clear operational turns, independent of the model."""
import re

from .nlu import NLUEngine

META_TOOLS=frozenset({'discover_domain_tools','list_capabilities','get_assistant_status','play_local_filler','parse_command_values','capability_catalog'})

_READ_REQUEST = re.compile(
    r"^(?:(?:hey |okay )?jarvis[, :]+)?(?:please )?(?:(?:can|could|would) you )?"
    r"(?:what(?:'s| is| are)?|which|is|are|how (?:much|many|long|hot)|check|report|tell me|show me|list|get|read|give me)\b")
_METRICS = {
    'volume': r'volume(?: level)?', 'brightness': r'brightness', 'workspace': r'workspaces?',
    'windows': r'open windows|focused window|active window|window is focused',
    'dns': r'dns(?: servers?)?', 'package': r'(?:installed )?package (?:status|version|details)',
    'cpu': r'cpu (?:usage|utilization|load)', 'battery': r'battery(?: level| percentage| charge| status)?',
    'memory': r'ram|(?:available|free|used|physical|system) memory|memory (?:usage|available|free|left)|how much memory',
    'disks': r'disk (?:space|usage)|storage space',
    'temperatures': r'(?:cpu |gpu |system |computer )temperature|temperature of (?:my |the )?(?:cpu|gpu|system)',
    'uptime': r'uptime', 'network': r'wi[ -]?fi|network (?:connection|status)',
    'mic_mute': r'(?:mic|microphone) (?:muted|mute status)',
    'mute': r'(?:(?:sound|output|speakers?|audio) )?muted',
}
_METRIC = re.compile(r'\b(?:' + '|'.join(f'(?P<{key}>{pattern})' for key, pattern in _METRICS.items()) + r')\b')


def missing_live_evidence(text, observed=()):
    """Only measurements from this turn can support a live readback."""
    text = text.strip().casefold().replace('’', "'")
    if not _READ_REQUEST.match(text):
        return False
    if re.search(r'\b(?:how to|why|definition|mean|means|in general|should|would happen|volume of a[n]?)\b', text):
        return False
    if re.fullmatch(r"what(?:'s| is) (?:a |an )?(?:ram|memory|volume|brightness|battery|workspace|wi[ -]?fi)[?!.]*", text):
        return False
    return any(match.lastgroup not in observed for match in _METRIC.finditer(text))


def observed_metrics(name, args):
    if name == 'execute_domain_tool':
        from .security import domain_call
        name, args = domain_call(args) or ('', {})
    if name == 'capability_run':
        capability = args.get('capability')
        if not isinstance(capability, str):
            return ()
        return {
            'network.dns': ('dns',), 'network.diagnose': ('network', 'dns'),
            'network.signal': ('network',), 'network.state': ('network',),
            'network.ip': ('network',), 'network.interfaces': ('network',),
            'package.state': ('package',), 'desktop.workspaces': ('workspace',),
            'desktop.state': ('windows',), 'audio.state': ('volume',),
            'display.brightness_state': ('brightness',), 'battery.state': ('battery',),
            'system.uptime': ('uptime',), 'system.state': ('uptime',),
        }.get(capability, ())
    if (name == 'list_windows' or (name == 'manage_app_stage' and args.get('action') == 'windows')
            or (name == 'hypr_query' and args.get('kind') in ('clients', 'activewindow'))):
        return ('windows',)
    if name == 'system_control':
        action = args.get('action', '')
        if isinstance(action, str) and action.endswith('_get'):
            return (action[:-4],)
    if name in ('get_system_information', 'system_query'):
        section = args.get('section' if name == 'get_system_information' else 'topic', 'overview')
        if not isinstance(section, str):
            return ()
        if section == 'audio':
            return ('volume', 'mute')
        return ({'temperature': 'temperatures', 'disk': 'disks', 'overview': 'uptime'}.get(section, section),)
    if name == 'list_workspaces' or (name == 'hypr_query' and args.get('kind') in ('workspaces', 'activeworkspace')):
        return ('workspace',)
    return ()


def requires_action_evidence(text, app_names=(), *, tool_attempted=False):
    text=NLUEngine.normalize_text(text or '').casefold()
    if missing_live_evidence(text):
        return True
    if re.fullmatch(r"(?:hey jarvis[, ]+|jarvis[, ]+)?(?:what(?:'s| is) (?:the )?background work|"
                    r"what(?:'s| is) running in the background|what are you (?:doing|working on)"
                    r"(?: in the background)?|(?:are (?:there|you)|is there) any (?:background )?"
                    r"(?:tasks?|jobs?|work)(?: running)?)\s*[?!.]?", text.strip()):
        return True
    live_status=bool(re.match(r"^(?:is|are)\b.*\b(?:connected|muted|active|running|open)\b",text))
    if not NLUEngine._is_action_request(text) and not live_status:
        return False
    if tool_attempted:return True
    if re.search(r'\b(volume|brightness|workspace|application|app|browser|window|terminal|'
                 r'file|folder|directory|clipboard|message|email|phone|bluetooth|wifi|screen|'
                 r'microphone|whatsapp|chrome|firefox|task|reminder|account|service|'
                 r'linkedin|github|slack|notion|spotify|google|discord|twitter|jira|linear)\b',text):
        return True
    return any(isinstance(name,str) and name and re.search(r'\b'+re.escape(name.casefold())+r'\b',text)
               for name in app_names)
