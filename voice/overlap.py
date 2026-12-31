"""Hold uncommitted microphone overlap locally while playback continues."""
import asyncio
import json
import os
from pathlib import Path

from .interaction import control
from .speaker_focus import _default_asr_model_path


def _load_model():
    path = Path(os.environ['JARVIS_WAKE_MODEL']).expanduser() if os.environ.get(
        'JARVIS_WAKE_MODEL') else _default_asr_model_path()
    if path.is_dir():
        from vosk import Model
        return Model(str(path))  # Never let Vosk resolve or download a model by name.
    return None


def _vosk_hint(model, pcm):
    from vosk import KaldiRecognizer

    # A cancelled worker may still finish in its thread. Never reuse its decoder.
    decoder = KaldiRecognizer(model, 16000)
    decoder.SetWords(True)
    decoder.AcceptWaveform(pcm)
    result = json.loads(decoder.FinalResult())
    words = result.get('result') or []
    if words and all(.8 <= word.get('conf', 0) <= 1 for word in words):
        return result.get('text', '')
    return ''


class Overlap:
    """One candidate, with the capture gate's pre-roll and 20 ms follow-up frames."""

    def __init__(self, local_speech):
        self._local = local_speech
        self._model = None
        self._parts = []
        self._probe = None
        self._whistle = None
        self._sampled: int = 0

    @property
    def ready(self) -> bool:
        return self._model is not None or bool(self._local and self._local.ready)

    async def start(self):
        if self._model is None:
            try:
                self._model = await asyncio.to_thread(_load_model)
            except (ImportError, OSError, RuntimeError, TypeError, ValueError):
                # Vosk is optional; missing or invalid models disable overlap recognition.
                self._model = None

    @property
    def pending(self) -> bool:
        return bool(self._parts)

    def reset(self):
        self._parts.clear()
        if self._probe is not None:
            # Cancelling an active Whistle request closes the shared command worker.
            if self._probe is not self._whistle:
                self._probe.cancel()
            self._probe = None

    async def _recognize(self, pcm):
        try:
            if self._model is not None:
                return await asyncio.to_thread(_vosk_hint, self._model, pcm)
            if self._whistle is not None or not (self._local and self._local.ready):
                return ''
            self._whistle = asyncio.current_task()
            try:
                return await self._local.transcribe(pcm) or ''
            finally:
                self._whistle = None
        except (OSError, RuntimeError, TypeError, ValueError):
            # A failed local recognizer must not take down capture or discard speech.
            return ''

    def _release(self, text='', complete=False):
        audio = b''.join(self._parts)
        self.reset()
        return audio, text, complete

    def push(self, pcm: bytes, *, speech: bool, now: float) -> tuple[bytes, str, bool] | None:
        """Return retained audio once, with a provisional hint and a quiet-gap flag."""
        if not self.pending:
            self._deadline = now + .30
            self._quiet = 0
        self._parts.append(pcm)
        if not self.ready or (speech and self._quiet >= 2):
            return self._release()

        self._quiet = 0 if speech else self._quiet + 1
        complete = self._quiet >= 4
        frames = len(self._parts)
        # Only a trailing gap may cross the speech deadline, by at most four frames.
        expired = now >= self._deadline or frames >= 16
        if (expired and speech) or now >= self._deadline + .08 or frames >= 20:
            return self._release()
        if self._probe is not None and self._probe.done():
            if self._probe.cancelled():
                return self._release()
            hint = self._probe.result()
            # A prefix can yield the floor, but must not become the correction's text.
            current = self._sampled >= frames - self._quiet
            if complete and current:
                return self._release(hint, True)
            if hint and control(hint):
                return self._release(hint if current else '')
            if not current and self._quiet:
                self._probe = None

        if expired and complete:
            return self._release('', complete)
        if self._probe is None and (self._quiet or frames >= 6):
            self._sampled = frames
            self._probe = asyncio.create_task(self._recognize(b''.join(self._parts)))
        return None
