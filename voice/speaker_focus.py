"""Ephemeral session speaker similarity focus & guest-mode toggle."""
from __future__ import annotations

import json
import logging
import math
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np

from .speech import acoustic_features

log = logging.getLogger('voice_layer')

_RATE = 16000
_FRAME_BYTES = 640

_INVITE_RE = re.compile(
    r'\b(?:listen to|let|include) (?:my |our )?(?:friend|friends|guest|guests|everyone|them|her|him)\b'
    r'|అందరితో మాట్లాడు'
)
_PRIVATE_RE = re.compile(
    r'\b(?:only listen to me|just me now|just us now|stop listening to (?:them|others|everyone|my friend))\b'
    r'|నాతో మాత్రమే'
)
_CLAIM_RE = re.compile(r'(?:jarvis|only) listen to me|just me now|నాతో మాత్రమే')
_ADDRESSED_RE = re.compile(r'(?:^| )(?:jarvis|oma)(?: |$)')


def normalize_phrase(text: str) -> str:
    return ' '.join(re.sub(r"[.,!?;:…'’\-—]", ' ', (text or '').casefold()).split())


def guest_mode_toggle(text: str, current: bool) -> tuple[bool, bool]:
    """Return (new_guest_mode, re_enroll_requested) for a session transcript."""
    norm = normalize_phrase(text)
    if not norm:
        return current, False
    if _PRIVATE_RE.search(norm):
        return False, bool(_CLAIM_RE.search(norm))
    if _INVITE_RE.search(norm):
        return True, False
    return current, False


def is_addressed(text: str) -> bool:
    return bool(_ADDRESSED_RE.search(normalize_phrase(text)))


def _default_asr_model_path() -> Path:
    env_path = os.environ.get('JARVIS_SPEAKER_ASR_MODEL') or os.environ.get('OMARCHY_VOICE_MODEL')
    if env_path:
        return Path(env_path).expanduser()
    omarchy_default = Path('~/.local/share/omarchy-voice/vosk-model-small-en-us-0.15').expanduser()
    if omarchy_default.is_dir():
        return omarchy_default
    return Path(__file__).with_name('assets') / 'wake-model'


def _default_spk_model_path() -> Path:
    env_path = os.environ.get('JARVIS_SPEAKER_MODEL')
    if env_path:
        return Path(env_path).expanduser()
    return Path('~/.local/share/omarchy-voice/vosk-model-spk-0.4').expanduser()


@lru_cache(maxsize=2)
def _load_vosk_models(asr_path: str, spk_path: str):
    from vosk import Model, SetLogLevel, SpkModel

    SetLogLevel(-1)
    return Model(asr_path), SpkModel(spk_path)


class SpeakerFocus:
    """An ephemeral similarity hint, never an identity or authentication check."""

    def __init__(self, *, asr_path: Path | None = None, spk_path: Path | None = None):
        asr = Path(asr_path) if asr_path else _default_asr_model_path()
        spk = Path(spk_path) if spk_path else _default_spk_model_path()
        if not asr.is_dir():
            raise FileNotFoundError(f'Speech model missing at {asr}')
        if not spk.is_dir():
            raise FileNotFoundError(f'Speaker model missing at {spk}')
        from vosk import KaldiRecognizer

        self._asr_model, self._spk_model = _load_vosk_models(str(asr), str(spk))
        self.decoder = KaldiRecognizer(self._asr_model, _RATE)
        self.decoder.SetSpkModel(self._spk_model)
        self._spk_decoder = KaldiRecognizer(self._asr_model, _RATE)
        self._spk_decoder.SetSpkModel(self._spk_model)
        self.reference: np.ndarray | None = None
        self.mfcc_ref: np.ndarray | None = None
        self.pitch_ref: float | None = None
        self._voiced_pcm = bytearray()
        self._features = None
        self.last_detail: dict | None = None

    def reset_reference(self) -> None:
        self.reference = None
        self.mfcc_ref = None
        self.pitch_ref = None

    def _extract_xvec(self, pcm: bytes):
        self._spk_decoder.Reset()
        self._spk_decoder.AcceptWaveform(pcm)
        return self._xvec(json.loads(self._spk_decoder.FinalResult()))

    @staticmethod
    def _xvec(result: dict):
        frames = result.get('spk_frames', 0)
        if frames < 60 or 'spk' not in result:
            return frames, None
        vector = np.asarray(result['spk'], dtype=np.float64)
        norm = float(np.linalg.norm(vector))
        if not norm or not math.isfinite(norm):
            return frames, None
        return frames, vector / norm

    def _update_acoustic(self, mfcc, pitch) -> None:
        if mfcc is not None:
            if self.mfcc_ref is None:
                self.mfcc_ref = mfcc
            else:
                blended = 0.85 * self.mfcc_ref + 0.15 * mfcc
                norm = float(np.linalg.norm(blended))
                if norm and math.isfinite(norm):
                    self.mfcc_ref = blended / norm
        if pitch is not None:
            if self.pitch_ref is None:
                self.pitch_ref = pitch
            else:
                self.pitch_ref = 0.85 * self.pitch_ref + 0.15 * pitch

    def _acoustic_delta(self, mfcc, pitch):
        sim_mfcc = float(self.mfcc_ref @ mfcc) if (self.mfcc_ref is not None and mfcc is not None) else None
        dpitch = abs(12.0 * math.log2(pitch / self.pitch_ref)) if (self.pitch_ref and pitch) else None
        return sim_mfcc, dpitch

    def enroll(self, pcm: bytes | bytearray, *, force: bool = False) -> bool:
        """Enroll or adapt the ephemeral session reference from voiced PCM16."""
        if not pcm or len(pcm) < 35 * _FRAME_BYTES:
            return False
        if self._features is not None and pcm == self._voiced_pcm:
            frames, vector, mfcc, pitch = self._features
        else:
            frames, vector = self._extract_xvec(bytes(pcm))
            mfcc, pitch = acoustic_features(bytes(pcm))
        if frames < 100:
            vector = None
        if vector is None:
            if not force or self.reference is not None or mfcc is None:
                return False
        elif not force:
            if self.reference is not None and float(self.reference @ vector) < 0.65:
                return False
            sim_mfcc, dpitch = self._acoustic_delta(mfcc, pitch)
            if sim_mfcc is not None and sim_mfcc < 0.65 and dpitch is not None and dpitch > 4.0:
                return False
        if force:
            self.reset_reference()
        if vector is not None:
            if self.reference is None:
                self.reference = vector
            else:
                blended = 0.85 * self.reference + 0.15 * vector
                norm = float(np.linalg.norm(blended))
                if norm and math.isfinite(norm):
                    self.reference = blended / norm
        self._update_acoustic(mfcc, pitch)
        return True

    def veto_short(self, pcm: bytes, peak: float, normal_energy: float, *, mode: str = 'stop') -> bool:
        if self.mfcc_ref is None or len(pcm) < 10 * _FRAME_BYTES:
            return False
        sim_mfcc, dpitch = self._acoustic_delta(*acoustic_features(pcm))
        if sim_mfcc is not None and dpitch is not None and sim_mfcc < 0.62 and dpitch > 4.5:
            return True
        if mode == 'standby' and sim_mfcc is not None and sim_mfcc < 0.55 and normal_energy > 0 and peak < normal_energy * 0.5:
            return True
        if normal_energy > 0 and peak < normal_energy * 0.35 and sim_mfcc is not None and sim_mfcc < 0.72:
            return True
        return False

    def process(self, pcm: bytes, first: bool, finish: bool):
        """Return (partial_hint, similarity_or_None) for an ongoing or finished utterance."""
        if first:
            self._voiced_pcm.clear()
            self.decoder.Reset()
            self.last_detail = None
            self._features = None
        before = len(self._voiced_pcm)
        if pcm and before < 150 * _FRAME_BYTES:
            chunk = bytes(pcm[:150 * _FRAME_BYTES - before])
            self._voiced_pcm.extend(chunk)
            self.decoder.AcceptWaveform(chunk)
            self._features = None
        hint = json.loads(self.decoder.PartialResult()).get('partial', '')
        size = len(self._voiced_pcm)
        if finish:
            final_res = json.loads(self.decoder.FinalResult())
            if final_res.get('text'):
                hint = final_res['text']
            if not size:
                return hint, None
            frames, vector = self._xvec(final_res)
        else:
            if (self.reference is None
                    or (self.last_detail and self.last_detail['spk_frames'] >= 100
                        and self.last_detail['sim_xvec'] is not None)
                    or not any(before < n * _FRAME_BYTES <= size for n in (35, 55, 80, 120))):
                return hint, None
            frames, vector = self._extract_xvec(bytes(self._voiced_pcm))
        if self._features is None:
            mfcc, pitch = acoustic_features(bytes(self._voiced_pcm))
        else:
            _, _, mfcc, pitch = self._features
        self._features = frames, vector, mfcc, pitch
        sim_mfcc, dpitch = self._acoustic_delta(mfcc, pitch)
        sim_xvec = float(self.reference @ vector) if self.reference is not None and vector is not None else None
        self.last_detail = {
            'spk_frames': frames,
            'sim_xvec': sim_xvec,
            'sim_mfcc': sim_mfcc,
            'dpitch': dpitch,
        }
        mismatch = (size >= 35 * _FRAME_BYTES and sim_mfcc is not None and sim_mfcc < 0.65
                    and dpitch is not None and dpitch > 4.0)
        if sim_xvec is not None:
            if frames < 100 and sim_xvec < 0.58 and not mismatch:
                return hint, None
            if sim_xvec < 0.52 and ((sim_mfcc is not None and sim_mfcc < 0.72) or (dpitch is not None and dpitch > 3.5)):
                return hint, min(sim_xvec, 0.35)
            return hint, sim_xvec
        if finish and self.mfcc_ref is not None and sim_mfcc is not None and dpitch is not None:
            if mismatch:
                return hint, 0.35
            if sim_mfcc >= 0.78 and dpitch <= 2.5:
                return hint, 0.70
        return hint, None
