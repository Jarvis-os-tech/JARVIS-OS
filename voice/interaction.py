"""Session-local speech decisions. No verdict grants permission to run a tool.

Turn cues adapted from omarchy_voice/turns.py (MIT License).
Copyright (c) 2026 omarchy-voice contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
import re
from copy import copy

from control.command_values import typing_request


def _words(text: str) -> str:
    # Splitting on non-word characters would lose Telugu vowel signs.
    return ' '.join(re.sub(r"[.,!?;:…'’\-—।]", ' ', text.casefold()).split())


_NARRATIVE = re.compile(
    r'(?:i|we|my|our|nenu|nēnu|memu|manam|naa|maa|నేను|మేము|మనం|నా|మా) ')
_REJECT = re.compile(
    r'\b(?:can you|could you|would you|will you|please|i need|i want|tell me|show me|help|'
    r'find|search|open|close|set|turn|change|run|send|delete|play|stop|wait|listen|quiet|'
    r'don t|dont|do not|not|never|avoid|no|can t|cannot|didn t|won t|isn t|wasn t|haven t|'
    r'sad|upset|hurt|scared|afraid|anxious|crying|panic|distressed|depressed|angry|worried|'
    r'overwhelmed|stressed|suicidal|lonely|heartbroken|struggling|died|grieving|'
    r'what|why|where|who|how|should i|do you|jarvis|'
    r'ka?adu|\w*leedu|\w*ledu|vaddu|oddu|kaavali|kavali|cheppu|cheppandi|chey\w*|chesey\w*|'
    r'enti|emiti|enduku|ela|eppudu|ekkada|evaru|em|avuna|ba?adha\w*|bhaya\w*|'
    r'kasta\w*|kashta\w*|edustu\w*|chestava|cheptava|vin\w* chaalu)\b'
    r'|కాదు|లేదు|వద్దు|కావాలి|చెప్పు|చెప్పండి|చేయి|చేయండి|చెయ్యి|ఆపు|ఆగు|విను|'
    r'ఏంటి|ఏమి|ఎవరు|ఎలా|ఎందుకు|ఎప్పుడు|ఎక్కడ|బాధ|భయం|భయంగా|పానిక్|ఏడుస్త|విషాద|కష్టం|'
    r'చేస్తావా|చెప్తావా|జార్విస్')


class InteractionPolicy:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self._played_turn = None
        self._last_at = float('-inf')

    def candidate(self, turn_id, transcript, started_at, now, quiet_seconds,
                  remaining_seconds, *, allowed=True):
        """Return a quiet backchannel candidate for a long narrative, or None."""
        text = str(transcript or '').strip()
        if (not self.enabled or not allowed or turn_id is None or not text or '?' in text
                or now - started_at < 8 or quiet_seconds < .4 or remaining_seconds <= 0
                or turn_id == self._played_turn or now - self._last_at < 20):
            return None
        words = _words(text)
        if (not _NARRATIVE.match(words) or words.count(' ') < 3 or _REJECT.search(words)
                or unfinished(text)):
            return None
        return 'ack_short_hmm'

    def mark_played(self, turn_id, now):
        """Record only a backchannel that was successfully queued."""
        self._played_turn = turn_id
        self._last_at = now


_PREFIX = re.compile(r'^(?:hey |please |jarvis |జార్విస్ )+')
_NAME = r'(?:jarvis|jarvijs|జార్విస్\u200c?|जार्विस)'
_ATTENTION = re.compile(rf'(?:(?:hey|hello|hi) )?{_NAME}(?: {_NAME})*')
_STOP = re.compile(r'(?:stop|aapu|apu|ఆపు|ఆపండి)(?: now| right now| talking| it)?')
_WAIT = re.compile(r'(?:wait|hold on|pause|aagu|agu|ఆగు|ఆగండి)(?: (?:a|one) (?:second|minute|moment))?')


def control(text: str) -> str | None:
    """Only a whole floor-control utterance, not a correction beginning with it."""
    return _control(_words(text))


def _control(words: str) -> str | None:
    words = _PREFIX.sub('', words).removesuffix(' please').removesuffix(' jarvis')
    if _STOP.fullmatch(words):
        return 'stop'
    if _WAIT.fullmatch(words):
        return 'wait'
    return None


_THINK = re.compile(
    r'(?:^| )(?:let me think|i m thinking|give me a moment|one moment|um+|uh+|erm+|'
    r'alochistunnanu|okka nimisham|ఆలోచిస్తున్నాను|ఒక్క నిమిషం)$')
_FRAGMENT = re.compile(
    r'(?:^| )(?:actually|actually no|i mean|i meant|i was|i m|i was wondering|'
    r'can you|could you|would you|will you|tell me|what if|if|because|when|with|'
    r'and|but|or|the|a|to|about|for|of|my|your|kaani|kani|endukante|'
    r'అంటే|మరి|కానీ|ఎందుకంటే|మీరు|నాకు|(?:what|where|when|why|how|who) (?:is|are|do|does|did))$')
_REQUEST = re.compile(
    r'^(?:who|what|when|where|why|which|how|is|are|do|does|did|can|could|would|will|should|'
    r'tell me|explain|describe|show|open|play|summarize|compare|find|list|help me|'
    r'create|generate|make|build|render|display|draw) .+'
    r'|(?:^| )(?:enti|emiti|ela|enduku|cheppu|ఏంటి|ఏమిటి|ఎలా|ఎందుకు|చెప్పు)(?: |$)')
_ASIDE = re.compile(
    r'\b(?:quick (?:question|aside)|before you (?:continue|go on)|what does .+ mean|'
    r'then continue|clarify)\b|చిన్న ప్రశ్న| (?:ante|అంటే)(?: enti| ఏమిటి| ఏంటి)?$')


def _delay(text: str, words: str) -> int:
    if _THINK.search(words):
        return 160
    if text.endswith(('…', '...', '—', '-')) or (
            _FRAGMENT.search(words) and not (text.endswith('?') and _ASIDE.search(words))):
        return 80
    return 0


def unfinished(text: str) -> bool:
    return bool(_delay(text.rstrip(), _words(text)))


def endpoint_frames(text: str, default: int) -> int:
    """Silence budget in 20 ms frames; keep the caller's budget on weak evidence."""
    text = text.rstrip()
    words = _words(text)
    delay = _delay(text, words)
    if delay:
        return max(default, delay)
    if words and (text.endswith(('?', '!', '.', '।')) or _control(words)
                  or _REQUEST.search(words) and words.count(' ') >= 2):
        return min(default, 18)
    return default


_OTHER = re.compile(
    r'^(?:(?:hey|hi|oye|అరే) )?(?:amma|అమ్మ|nanna|నాన్న|anna|అన్న|akka|అక్క|mom|dad|mama|babu|papa)(?: |$)'
    r'| (?:amma|అమ్మ|nanna|నాన్న|anna|అన్న|akka|అక్క)$')
_ACK = re.compile(
    r'h+m+|mm+|m+h+m+|mm hmm|uh huh|okay|ok|yeah|yes|yep|correct|right|i see|i understand|'
    r'got it|sare|avunu|alage|haan|theek hai|అవును|సరే|అలాగే|ఓకే|హ్మ్|हाँ|ठीक है')
_LISTEN = re.compile(
    r'(?:^| )(?:just listen|only listen|don t respond|don t reply|no advice|vinu chaalu|'
    r'vinte chaalu|విను చాలు|వింటే చాలు)(?: |$)')
_REPAIR = re.compile(
    r'\b(?:instead|forget (?:it|that)|cancel|never mind|new topic|start over|i meant|'
    r'actually no|scratch that|that s (?:wrong|incorrect)|let me explain|i have another question|'
    r'ka?adu|not that|no i mean|no pr|no project)\b|వద్దు|కాదు|మార్చు')
_AMBIGUOUS = re.compile(r'(?:(?:what|how) about|and) (?:that|this|it|them|those|these)|adi ka?adu|అది కాదు|not that')
_NUMBERS = {word: str(n) for names in (
    'zero one two three four five six seven eight nine ten',
    'sunna okati rendu moodu naalugu aidu aaru edu enimidi tommidi padi',
    'సున్నా ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది',
) for n, word in enumerate(names.split())}
_NUMBER = r'([0-9]{1,9}|' + '|'.join(_NUMBERS) + r')(?= |$)'
_PR = re.compile(r'\b(?:pr|pull request) *#?' + _NUMBER)
_FIX_NUMBER = re.compile(r'(?:^| )(?:ka?adu|కాదు|i meant|actually no|no|instead) (?:pr )?' + _NUMBER)


class Dialogue:
    """One volatile conversational frame per live session, never an action receipt."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.topic: str = ''
        self.target: str = ''
        self.language: str = ''
        self.depth: str = ''
        self.directive: str = ''
        self.question_at: float | None = None
        self._held_until: float | None = None
        self._listening = False
        self._needs_pr = False

    def snapshot(self) -> dict:
        """Capture dialogue frame fields for continuity across reconnect/standby."""
        return {
            'topic': self.topic,
            'target': self.target,
            'language': self.language,
            'depth': self.depth,
            'directive': self.directive,
            'question_at': self.question_at,
            'held_until': self._held_until,
            'listening': self._listening,
            'needs_pr': self._needs_pr,
        }

    def restore(self, state: dict | None) -> None:
        """Restore dialogue frame fields from a prior snapshot."""
        if not isinstance(state, dict) or not state:
            return
        self.topic = str(state.get('topic', '') or '')
        self.target = str(state.get('target', '') or '')
        self.language = str(state.get('language', '') or '')
        self.depth = str(state.get('depth', '') or '')
        self.directive = str(state.get('directive', '') or '')
        self.question_at = state.get('question_at')
        self._held_until = state.get('held_until')
        self._listening = bool(state.get('listening', False))
        self._needs_pr = bool(state.get('needs_pr', False))

    def heard(self, text: str, now: float) -> None:
        self.question_at = now if text.rstrip().endswith('?') else None

    def preview(self, text: str, **kwargs) -> str:
        """All frame fields are scalars; provisional decisions cannot consume context."""
        return copy(self).resolve(text, **kwargs)

    def resolve(self, text: str, *, overlap=False, pending=False, peak=0.0, voiced=0, now=0.0) -> str:
        self.directive = ''
        self.language = ''
        words = _words(text)
        if not words or (_OTHER.search(words) and not re.search(r'(?:^| )(?:jarvis|జార్విస్)(?: |$)', words)):
            return 'ignore'
        command = _control(words)
        if command == 'stop':
            self.reset()
            return 'stop'
        if command == 'wait':
            self.question_at = None
            self._listening = False
            self._held_until = now + 90
            return 'wait'
        if typing_request(text):
            self.question_at = self._held_until = None
            self._listening = False
            return 'answer'
        if _ATTENTION.fullmatch(words):
            if self._listening:
                return 'listen'
            self.directive = "Briefly say you're listening. Do not call tools or resume a task."
            return 'attention'
        words = _PREFIX.sub('', words).removesuffix(' please')
        if _LISTEN.search(words):
            self.question_at = self._held_until = None
            self._listening = True
            return 'listen'
        if words in ('continue', 'go on', 'resume', 'keep going', 'కొనసాగించు'):
            if self._held_until is None or now > self._held_until:
                return 'ack' if overlap else 'ignore'
            self._held_until = None
            self.directive = 'Resume only the next useful point once. Do not repeat an action.'
            return 'resume'

        question = text.rstrip().endswith('?')
        if self.question_at is not None and now - self.question_at > 60:
            self.question_at = None
        answering = self.question_at is not None and not pending
        repair = bool(_REPAIR.search(words))
        if (pending and not question and (not repair or words == 'cancel')
                and re.fullmatch(r'yes|no|cancel|confirm(?: .+)?|approve|reject', words)):
            self.question_at = self._held_until = None
            return 'approval'  # Route the original words to the confirmation gate only.
        if _ACK.fullmatch(words) and not question:
            if answering:
                self.question_at = None
                return 'answer'
            if overlap and (peak > .20 or voiced > 45):
                self.directive = 'Ask briefly whether to pause or continue.'
                return 'clarify'
            return 'ack'
        if _delay(text.rstrip(), words):
            return 'listen'

        self.question_at = None
        request = question or _REQUEST.search(words)
        if self._listening and not request and words not in ('respond now', 'your turn'):
            return 'listen'
        self._listening = False
        held = self._held_until is not None and now <= self._held_until
        self._held_until = None
        number_reply = re.fullmatch(_NUMBER, words) if self._needs_pr else None
        self._needs_pr = False
        if words.startswith(('wait ', 'hold on ', 'pause ')):
            words = re.sub(r'^(?:wait|hold on|pause) ', '', words)
            request = request or _REQUEST.search(words)
        if not repair and _ASIDE.search(words) and (overlap or held):
            self.directive = 'Answer the aside briefly.'
            if not held:
                self.directive += ' Then resume only the next useful point once, if still relevant.'
            return 'aside'

        language = re.search(r'\b(?:in (telugu|english|hindi)|(telugu|english|hindi) lo)\b|తెలుగులో|ఇంగ్లీషులో|हिंदी में', words)
        brief = re.search(r'\b(?:short|brief|briefly|shorter|concise|tldr)\b|క్లుప్తంగా|సంక్షిప్తంగా', words)
        detail = re.search(r'\b(?:in detail|detailed|step by step|detail ga|more detail)\b|వివరంగా', words)
        style = language or brief or detail
        pr = _PR.search(words)
        fix = number_reply
        if pr or self.target.startswith('PR '):
            fix = _FIX_NUMBER.search(words) or fix
        project = re.search(r'\bproject ([a-z0-9_-]+)', words)
        rejected = words.endswith((' kaadu', ' kadu', ' కాదు'))
        if (_AMBIGUOUS.fullmatch(words) or rejected
                or (overlap and not (request or repair or style or pr or project or fix or answering))):
            if rejected and (pr or self.target.startswith('PR ')):
                self.target = ''
                self._needs_pr = True
                self.directive = 'Ask which PR number they meant. Do not act.'
                return 'clarify'
            self.directive = 'Ask one short question to clarify the intended change. Do not act.'
            return 'clarify'
        new_topic = re.search(r'\b(?:new topic|another question|forget (?:it|that)|never mind|start over)\b', words)
        if new_topic or not (repair or style or fix or answering):
            self.topic = self.target = self.depth = ''
        if project:
            self.topic = 'project ' + project[1]
        elif not self.topic:
            self.topic = 'pull request' if pr else 'conversation'
        selected = fix or pr
        if selected:
            self.target = 'PR ' + _NUMBERS.get(selected[1], selected[1])
        if language:
            self.language = language[1] or language[2] or {
                'తెలుగులో': 'Telugu', 'ఇంగ్లీషులో': 'English', 'हिंदी में': 'Hindi',
            }[language[0]]
            self.language = self.language.title()
        if brief or detail:
            self.depth = 'brief' if brief else 'detailed'

        # Never interpolate free-form transcript or project names into model instructions.
        changed = repair or fix or (overlap and not answering) or (style and not request)
        hints = []
        if changed:
            hints.append('Use the latest request. Discard the obsolete answer.')
            if self.topic.startswith('project ') and not project:
                hints.append('Keep the same project.')
        if self.target:
            hints.append(f'Target: {self.target}.')
        if self.language:
            hints.append(f'Reply in {self.language}.')
        if self.depth:
            hints.append(f'Give a {self.depth} answer.')
        self.directive = ' '.join(hints)
        return 'replace' if changed else 'answer'
