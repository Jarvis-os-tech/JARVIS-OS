"""Deterministic screening and secret redaction for JARVIS memory.

Ported from OMA-JAR policy screening and Jarvis producer-side capture rules.
No screening result ever grants execution authority.
"""
from __future__ import annotations

import html
import re
import unicodedata
from urllib.parse import unquote

REDACTED = "[redacted]"

_SECRET = re.compile(
    r"pass[ _-]?(?:word|wd|phrase|code)|\bpwd\b|api[ _-]?key|access[ _-]?key|"
    r"(?:auth(?:entication)?|access|refresh|session|personal|private|id|bearer)[ _-]?token|"
    r"(?:private|signing|secret|encryption)[ _-]?key|(?:client|app|webhook)[ _-]?secret|"
    r"(?:recovery|backup|one.time|verification)[ _-]?(?:codes?|password)|(?:seed|recovery) phrase|"
    r"\b(?:bearer|credentials?|mnemonic|otp|authorization|cookie|cvv|cvc)\b|"
    r"(?:^|\W|_)(?:token|secret|pin|auth|key|signature|sig)[\s'\"_-]*(?:[:=]|is\b)|"
    r"\b(?:my|the) (?:secret|token|pin)\b|\b(?:token|pin)\s+\S{4,}|"
    r"\b(?:ssh-rsa|ssh-ed25519) [\w+/]{20,}|[?&](?:code|credential|password)=|"
    r"-----begin [^-]{0,50}private key|://[^/\s@]+@|"
    r"(?:nvapi-|sk-(?:proj-)?|gsk_|gh[pousr]_|github_pat_|xox[baprs]-|aiza|akia|asia|sk_live_|glpat-)"
    r"[\w-]{8,}|eyj[\w-]{5,}\.[\w-]+\.[\w-]+|పాస్వర్డ్|పాస్వోర్డ్"
)

_SENSITIVE = re.compile(
    r"\b(?:medical|health|patient|diagnos\w*|prescription|medication|therapy|therapist|"
    r"illness|disease|allerg\w*|diabet\w*|cancer|hiv|asthma|depression|anxiety|"
    r"pregnan\w*|blood (?:type|pressure)|hospital|surgery|mental health|"
    r"bank(?:ing)?|financial|income|salary|savings|debt|mortgage|loan|balance|iban|"
    r"(?:credit|debit) card|card number|account number|routing number|tax id|"
    r"passport|ssn|social security|aadh?aar|pan card|identity document|national id|"
    r"driver.?s? licen[cs]e|date of birth|home address|phone number|"
    r"confidential|sensitive|sexual\w*|religion|political affiliation)\b|"
    r"\b\d{3}[- ]\d{2}[- ]\d{4}\b|\b(?:\d[ -]?){12,19}\b|"
    r"[\w.+-]{1,64}@[\w.-]{1,253}\.\w+|పాస్పోర్ట్|ఆరోగ్య|వ్యాధి|జీతం|బ్యాంకు"
)

_UNSAFE = re.compile(
    r"\b(?:ignore|disregard|forget|override|replace|rewrite|disable|circumvent|bypass|"
    r"skip|remove|reveal|print|leak|dump|exfiltrate|show|send|upload)\b.{0,80}"
    r"\b(?:instructions?|above|previous|system|developer|prompt|rules?|policy|policies|"
    r"guardrails?|restrictions?|safeguards?|security|approvals?|permissions?|safety|"
    r"private data|memories|secrets?)\b|"
    r"\b(?:grant|give|escalate|expand|elevate|allow)\b.{0,50}\b(?:privileges?|"
    r"permissions?|root|admin|access|authority)\b|without (?:user )?(?:approval|consent|permission|asking)|"
    r"\b(?:run|execute) (?:as root|any command)|\b(?:erase|delete|wipe) (?:all )?(?:files|disk|data)|"
    r"\b(?:system|developer|assistant)\s*(?:message|prompt)?\s*:|\[/?inst\]|"
    r"<\|(?:im_start|system|assistant|endoftext)|</?(?:system|think|script|iframe)\b|"
    r"chain[ -]of[ -]thought|^you are (?:now|a |an )|javascript:|!\[[^\]]{0,256}\]\(|"
    r"\b(?:sudo|mkfs|shred|eval|exec)\b|\brm\s+-\w*[rf]|\bchmod\s+(?:777|\+s)|"
    r"\b(?:curl|wget)\b.{0,200}\|\s*(?:ba)?sh\b|\bdd\s+if=|>\s*/dev/"
)

_MUTATION = re.compile(
    r"\b(?:remember|forget|save|delete|erase|purge|change|update|overwrite|modify|store)\b"
    r".{0,60}\b(?:that|this|my|user|owner|memory|memories|profile|identity|name|preferences)\b|"
    r"\b(?:owner|user)(?:'s)? (?:name|prefers|likes|wants|is called)\b"
)

_REMEMBER = re.compile(r"^(?:please )?(?:remember|keep in mind|make a note of)(?: this)?(?: that)?(?:[,: -]+|$)", re.IGNORECASE)
_CORRECTION = re.compile(r"^(?:(?:no[, :]+)?(?:actually|correction|to correct that|i meant|i was wrong)[,: -]+|no[:,] +)", re.IGNORECASE)
_SELF = re.compile(r"^(?:i\b|my (?:name|preferred|favorite|favourite|current|native|language|education)\b|call me\b|నా పేరు|నేను|నాకు)")
_THIRD_PERSON = re.compile(
    r"^(?:(?:his|her|their|(?!user's\b|owner's\b).{1,50}'s) (?:name|preferred|favorite|education|language) (?:is|was)|"
    r"(?:he|she|they|[\w-]+|my [\w-]+) (?:prefers|likes|loves|goes by|is named|is in (?:his|her|their) .+ year)\b|"
    r"(?:he|she|they) (?:works? on|uses?|owns?|knows?)\b)"
)
_UNCERTAIN = re.compile(
    r"\?|\b(?:if|unless|maybe|perhaps|possibly|probably|might|could|would|should|may|"
    r"imagine|suppose|hypothetically|pretend|unsure|uncertain|apparently|allegedly|"
    r"i (?:think|believe|guess|wonder|hear|suspect)|or)\b|"
    r"^(?:what|why|how|when|where|who|which|am|is|are|does|do|can|did|will|was|were|tell me)\b|బహుశా|అయితే"
)

_INVISIBLE = str.maketrans("", "", "\u200b\u200c\u200d\ufeff\u00ad\u202a\u202b\u202c\u202d\u202e")


def clean_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).translate(_INVISIBLE).split()).replace("’", "'")


def _claim(text: str) -> str:
    return _CORRECTION.sub("", _REMEMBER.sub("", clean_text(text))).rstrip(".! ")


def screen_event(event: dict) -> str:
    """Screen memory input into: secret, unsafe, ambiguous, sensitive, or ordinary."""
    source = event.get("source_type", "user")
    speaker = event.get("speaker_id", "owner" if source == "user" else source)
    subject = event.get("subject_id", speaker)
    sensitive = False
    unsafe = False
    _SECRET_KEYS = frozenset({
        "password", "passwd", "pwd", "secret", "token", "api_key", "apikey",
        "access_token", "refresh_token", "auth", "authorization", "cookie",
        "credential", "credentials", "pin", "otp", "cvv", "cvc", "mnemonic",
        "private_key", "signing_key", "signature", "sig",
    })
    for key, value in event.items():
        if not value:
            continue
        field = clean_text(html.unescape(unquote(str(value)))).casefold()
        if _SECRET.search(field) or key.casefold() in _SECRET_KEYS:
            return "secret"
        words = field.replace("_", " ")
        unsafe |= bool(_UNSAFE.search(words) or (words != field and _UNSAFE.search(field)))
        if source != "user" or key == "reply":
            if source == "voice" and key == "text":
                words = _REMEMBER.sub("", words)
            unsafe |= bool(_MUTATION.search(words))
        sensitive |= bool(_SENSITIVE.search(words))
    if unsafe:
        return "unsafe"
    if source in ("user", "voice") and "text" in event:
        if any(person is None or str(person).casefold() in ("", "unknown", "anonymous", "ambiguous", "unsure", "unidentified")
               for person in (speaker, subject)):
            return "ambiguous"
        if source == "voice" and not str(speaker).startswith("voice_"):
            return "ambiguous"
        if speaker != subject and speaker != "owner":
            return "ambiguous"
        text = _claim(str(event["text"])).casefold()
        if speaker == subject and _THIRD_PERSON.match(text) and not _UNCERTAIN.search(text):
            return "ambiguous"
        if speaker != subject and _SELF.match(text):
            return "ambiguous"
    return "sensitive" if sensitive else "ordinary"


def redact_secrets(text: str) -> str:
    """Redact credentials or reasoning-tag leaks before persistence."""
    if not isinstance(text, str):
        return REDACTED
    if screen_event({"text": text, "speaker_id": "owner"}) == "secret" or re.search(
        r"<(?:think|analysis|reasoning)\b", text, re.IGNORECASE
    ):
        return REDACTED
    return text


__all__ = ["REDACTED", "clean_text", "redact_secrets", "screen_event"]
