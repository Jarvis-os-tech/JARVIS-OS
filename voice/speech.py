"""Local speech admission, turn gating, and spoken interruption detection.

Fixes from 30 Oct 2026 audit:
- Fix 4: Quiet frames still pass through the detector for state continuity.
- Fix 5: Quiet frames update the interruption microphone buffer.
"""
import math
import struct
import time
from collections import deque
from dataclasses import dataclass

import numpy as np


class SileroSpeechDetector:
    """Reuse the installed OpenWakeWord package's Silero VAD."""

    def __init__(self):
        import onnxruntime as ort
        ort.disable_telemetry_events()
        from openwakeword.vad import VAD
        self.np = np
        self.model = VAD()
        self._pending = np.empty(0, dtype='<i2')
        self._last_score = 0.0
        self.fresh_prediction = False

    def __call__(self, pcm):
        self._pending = self.np.concatenate((
            self._pending, self.np.frombuffer(pcm, dtype='<i2')))
        if len(self._pending) < 480:
            self.fresh_prediction = False
            return self._last_score
        chunk, self._pending = self._pending[:480], self._pending[480:]
        score = float(self.model.predict(chunk, frame_size=480))
        if not math.isfinite(score):
            raise RuntimeError('Local speech detector returned an invalid score')
        self.fresh_prediction = True
        self._last_score = score
        return score

    def reset(self):
        self._pending = self.np.empty(0, dtype='<i2')
        self._last_score = 0.0
        self.fresh_prediction = False
        self.model.reset_states()


def _mel_filterbank(n_fft=512, rate=16000, n_mels=13, fmin=250.0, fmax=4200.0):
    def hz_to_mel(hz):
        return 2595.0 * math.log10(1.0 + hz / 700.0)

    def mel_to_hz(mel):
        return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

    mels = np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_mels + 2)
    freqs = np.array([mel_to_hz(m) for m in mels])
    bins = np.floor((n_fft + 1) * freqs / rate).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center > left:
            fb[m - 1, left:center] = np.linspace(0.0, 1.0, center - left, endpoint=False)
        if right > center:
            fb[m - 1, center:right] = np.linspace(1.0, 0.0, right - center, endpoint=False)
    return fb


_MEL_FB = _mel_filterbank()
_WINDOW = np.hanning(512).astype(np.float32)


def acoustic_features(pcm: bytes):
    """Return unit-normalized 13-band log-mel vector and median F0 (Hz) for 16 kHz PCM16."""
    if len(pcm) < 640:
        return None, None
    samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768.0
    n = len(samples)
    if n < 512:
        samples = np.pad(samples, (0, 512 - n))
        n = 512
    step = 256
    frames = []
    pitches = []
    min_lag, max_lag = 44, 213  # ~75 Hz to ~363 Hz at 16 kHz
    for offset in range(0, n - 511, step):
        seg = samples[offset:offset + 512]
        energy = float(seg @ seg)
        if energy < 1e-4:
            continue
        spec = np.abs(np.fft.rfft(seg * _WINDOW)) ** 2
        mel = np.log1p(_MEL_FB @ spec)
        frames.append(mel - mel.mean())
        centered = seg - seg.mean()
        denom = float(centered @ centered)
        if denom > 1e-4:
            ac = np.correlate(centered, centered, mode='full')[511:]
            peak_lag = int(np.argmax(ac[min_lag:max_lag + 1])) + min_lag
            if ac[peak_lag] / denom >= 0.35:
                pitches.append(16000.0 / peak_lag)
    if not frames:
        return None, None
    vec = np.mean(frames, axis=0)
    norm = float(np.linalg.norm(vec))
    if not norm or not math.isfinite(norm):
        return None, None
    vec = vec / norm
    pitch = float(np.median(pitches)) if pitches else None
    return vec, pitch


@dataclass(frozen=True)
class GateFrame:
    pcm: bytes
    opened: bool = False
    closed: bool = False
    barge_in: bool = False
    turn_id: int = 0


class SpeechTurnGate:
    def __init__(
        self,
        detector=None,
        trigger_frames=2,
        silence_frames=30,
        tail_seconds=.45,
        reference=None,
        echo_threshold=.97,
        onset_threshold=.58,
        offset_threshold=.30,
    ):
        self.detector = detector
        self.trigger_frames, self.silence_frames = trigger_frames, silence_frames
        self.endpoint_frames = None
        self.tail_seconds = tail_seconds
        self.reference = reference
        self.echo_threshold = echo_threshold
        self.onset_threshold = onset_threshold
        self.offset_threshold = offset_threshold
        self.active = False
        self.accepted_turns = self.suppressed_frames = self.suppressed_echo_frames = 0
        self._voiced = self._quiet = 0
        self._hold_until = 0.0
        self._preroll = deque(maxlen=10)
        self._needs_reset = True
        self.last_probability = self.peak_unadmitted_probability = 0.0

    @property
    def quiet_seconds(self):
        return self._quiet * .02

    def reset(self, hold_until=0.0):
        self.active = False
        self.endpoint_frames = None
        self._voiced = self._quiet = 0
        self._hold_until = hold_until
        self._preroll.clear()
        self._needs_reset = True

    def admit_interruption(self):
        """Continue a locally verified interruption as a normal spoken turn."""
        self.reset()
        self.active = True
        self.accepted_turns += 1

    def process(self, pcm, now, blocked=False):
        if len(pcm) != 640:
            raise ValueError('Speech admission requires a 20 ms PCM16 frame')
        if blocked:
            self.reset(hold_until=now + self.tail_seconds)
        if blocked or now < self._hold_until:
            self.suppressed_frames += 1
            return GateFrame(bytes(640))
        if self._needs_reset:
            reset = getattr(self.detector, 'reset', None)
            if callable(reset):
                reset()
            self._needs_reset = False
        samples = np.frombuffer(pcm, dtype='<i2')
        energy = float(np.square(samples, dtype=np.float32).mean())

        # Residual echo gate: mute near-exact playback copies (not double-talk) before VAD.
        if energy > 0 and self.reference is not None and self.reference.correlation_8k(samples, now=now) >= self.echo_threshold:
            pcm = bytes(640)
            energy = 0.0
            self.suppressed_echo_frames += 1

        # Fix 4: Only skip detector for absolute silence (energy == 0).
        # Low-energy frames still pass through for detector state continuity.
        if energy == 0:
            score = 0.0
            fresh_prediction = True
        else:
            if self.detector is None:
                self.detector = SileroSpeechDetector()
            score = float(self.detector(pcm))
            fresh_prediction = getattr(self.detector, 'fresh_prediction', True)
            if not math.isfinite(score):
                raise RuntimeError('Local speech detector returned an invalid score')
            # Below -54 dBFS: clamp score to prevent ghost turns,
            # but we already fed the frame to the detector above.
            if energy < (32768 * .002) ** 2:
                score = 0.0

        self.last_probability = score
        if self.active:
            self._quiet = self._quiet + 1 if score < self.offset_threshold else 0
            if self._quiet >= (self.endpoint_frames or self.silence_frames):
                self.endpoint_frames = None
                self.active = False
                self._voiced = self._quiet = 0
                self._needs_reset = True
                return GateFrame(pcm, closed=True)
            return GateFrame(pcm)
        self._preroll.append(pcm)
        self.peak_unadmitted_probability = max(self.peak_unadmitted_probability, score)
        if fresh_prediction:
            self._voiced = self._voiced + 1 if score >= self.onset_threshold else 0
        if self._voiced >= self.trigger_frames:
            self.active = True
            self.accepted_turns += 1
            self.peak_unadmitted_probability = 0.0
            buffered = b''.join(self._preroll)
            self._preroll.clear()
            return GateFrame(buffered, opened=True)
        self.suppressed_frames += 1
        return GateFrame(bytes(640))


class PlaybackReference:
    def __init__(self):
        self.samples = deque(maxlen=2400)
        self.pending = b''
        self.updated_at = float('-inf')
        self._history_8k = (0.0, np.empty(0))
        self._partial_8k = b''

    def add(self, pcm, *, now=None):
        ts = time.monotonic() if now is None else now
        data = self.pending + pcm
        count = len(data) // 24 * 24
        self.pending = data[count:]
        if count:
            values = np.frombuffer(data[:count], dtype='<i2').astype(np.float32)
            self.samples.extend(values.reshape(-1, 12).mean(axis=1).tolist())
            self.updated_at = ts

        if pcm:
            updated, history = self._history_8k
            if ts - updated > 0.5:
                history = history[:0]
                self._partial_8k = b''
            buf = self._partial_8k + pcm
            size = len(buf) // 6 * 6
            self._partial_8k = buf[size:]
            if size:
                start = max(0, size - 4000 * 6)
                vals = np.frombuffer(buf, dtype='<i2', offset=start, count=(size - start) // 2)
                recent = vals.reshape(-1, 3).mean(axis=1)
                history = np.concatenate((history, recent))[-4000:] if history.size else recent
            self._history_8k = (ts, history)

    def correlation_8k(self, samples: np.ndarray, *, now=None) -> float:
        """Match near-copy residual echo across up to 0.5s of playback delay (8 kHz)."""
        updated, reference = self._history_8k
        ts = time.monotonic() if now is None else now
        if len(reference) < len(samples) // 2 or ts - updated > 0.5:
            return 0.0
        signal = samples.reshape(-1, 2).mean(axis=1).astype(np.float64)
        signal -= signal.mean()
        power = float(signal @ signal)
        if power <= 0:
            return 0.0
        n = len(signal)
        sums = np.concatenate(([0.0], reference.cumsum()))
        squares = np.concatenate(([0.0], (reference * reference).cumsum()))
        variance = squares[n:] - squares[:-n] - (sums[n:] - sums[:-n]) ** 2 / n
        products = np.correlate(reference, signal, mode='valid')
        scores = np.abs(products) / np.sqrt(np.maximum(variance, 1) * power)
        return min(1.0, float(scores.max(initial=0.0)))

    def correlation(self, microphone, now):
        if not self.samples:
            return None
        if now - self.updated_at > 1.2:
            return 0.0
        signal = np.asarray(microphone, dtype=np.float64)
        reference = np.asarray(self.samples, dtype=np.float64)
        if len(signal) < 80:
            return None
        if len(reference) < len(signal):
            if len(reference) < 40:
                return None
            signal = signal[-len(reference):]
        signal = signal - signal.mean()
        energy = float(signal @ signal)
        if energy < 1:
            return 0.0
        n = len(signal)
        sums = np.concatenate(([0.0], np.cumsum(reference)))
        squares = np.concatenate(([0.0], np.cumsum(reference * reference)))
        variance = np.maximum(0, squares[n:] - squares[:-n] - (sums[n:] - sums[:-n]) ** 2 / n)
        products = np.correlate(reference, signal, mode='valid')
        scores = np.divide(np.abs(products), np.sqrt(variance * energy),
                           out=np.zeros_like(products), where=variance > 1)
        return float(np.clip(scores.max(initial=0), 0, 1))


class SpokenInterruption:
    """Require speech evidence while rejecting speaker output echo."""

    def __init__(self, reference, detector=None, *,
                 min_rms: float = .018,
                 echo_threshold: float = .40,
                 vad_threshold: float = .50,
                 min_voiced: int = 4,
                 min_positives: int = 2):
        self.reference = reference
        self.detector = detector
        self.min_rms = min_rms
        self.echo_threshold = echo_threshold
        self.vad_threshold = vad_threshold
        self.min_voiced = min_voiced
        self.min_positives = min_positives
        self._frames: deque[bytes] = deque(maxlen=10)
        self._microphone: deque[float] = deque(maxlen=240)
        self._positives = self._voiced_frames = 0
        self.rejected_echo_frames = 0
        self.last_correlation = 0.0

    def reset(self):
        self._frames.clear()
        self._microphone.clear()
        self._positives = self._voiced_frames = 0
        reset = getattr(self.detector, 'reset', None)
        if callable(reset):
            reset()

    def process(self, pcm, now):
        if len(pcm) != 640:
            raise ValueError('Spoken interruption requires a 20 ms PCM16 frame')
        samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32)

        # Fix 5: Always update _microphone deque, even for quiet frames.
        self._microphone.extend(samples.reshape(-1, 8).mean(axis=1).tolist())
        self._frames.append(pcm)

        rms = float(np.sqrt(np.mean(samples * samples))) / 32768
        if rms < self.min_rms:
            if self.detector is not None:
                self.detector(pcm)
            self._positives = max(0, self._positives - 1)
            self._voiced_frames = max(0, self._voiced_frames - 1)
            return None
        if self.detector is None:
            self.detector = SileroSpeechDetector()
        probability = float(self.detector(pcm))
        if not np.isfinite(probability):
            raise RuntimeError('Interruption detector returned an invalid probability')
        correlation = self.reference.correlation(self._microphone, now)
        self.last_correlation = correlation if correlation is not None else 0.0
        if correlation is not None and correlation >= self.echo_threshold:
            self.rejected_echo_frames += 1
            self._positives = self._voiced_frames = 0
            self._frames.clear()
            return None
        if probability < self.vad_threshold:
            self._positives = max(0, self._positives - 1)
            self._voiced_frames = max(0, self._voiced_frames - 1)
            return None
        self._voiced_frames += 1
        if getattr(self.detector, 'fresh_prediction', True):
            self._positives += 1
        if self._voiced_frames < self.min_voiced or self._positives < self.min_positives or correlation is None:
            return None
        frame = GateFrame(b''.join(self._frames), opened=True, barge_in=True)
        self.reset()
        return frame
