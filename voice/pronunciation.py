"""Local speech spellings, never recognition hints, transcript edits or tool inputs.

Override exact terms in $XDG_CONFIG_HOME/jarvis-voice/pronunciations.json,
e.g. {"Sita": "సీత", "GPU": "జీ పీ యూ", "₹500": "ఐదు వందల రూపాయలు"}.
Only the public defaults can appear in native audio instructions.
"""
from __future__ import annotations

import json
import logging
import os
import re
import stat
import unicodedata
from pathlib import Path

from .persona import PUBLIC_TERMS


def _terms() -> dict[str, str]:
    home = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    path = home / 'jarvis-voice' / 'pronunciations.json'
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise ValueError('unsafe dictionary')
            data = source.read(65537)
        if len(data) > 65536:
            raise ValueError('dictionary too large')
        terms = json.loads(data.decode('utf-8'))
        if not isinstance(terms, dict) or len(terms) > 256 or any(
            not isinstance(s, str) or not s.strip() or len(s) > 128
            or any(not c.isprintable() and c not in '\u200c\u200d' for c in s)
            or any(c in s for c in '<>[]') for pair in terms.items() for s in pair
        ):
            raise ValueError('invalid pronunciation')
        return PUBLIC_TERMS | terms
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RecursionError):
        logging.getLogger('voice_layer').warning('Ignoring unsafe or invalid pronunciations.json')
    return PUBLIC_TERMS


def speech_text(text: str) -> str:
    """Apply the longest matching literal once, preserving surrounding text."""
    terms = _terms()
    alternatives = '|'.join(map(re.escape, sorted(terms, key=len, reverse=True)))

    def replace(match: re.Match) -> str:
        # Python's \w excludes Indic vowel signs and viramas.
        for i in (match.start() - 1, match.end()):
            if 0 <= i < len(text) and unicodedata.category(text[i]).startswith('M'):
                return match[0]
        return terms[match[0]]

    return re.sub(r'(?<!\w)(?:' + alternatives + r')(?!\w)', replace, text)
