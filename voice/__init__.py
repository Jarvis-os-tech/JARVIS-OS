"""The Voice Layer — sovereign voice foundation for JARVIS OS.

Unified package providing real-time audio capture, PipeWire AEC, Silero VAD,
bounded playback with generation fences, offline wake-word standby, and
full-duplex Gemini Live conversation sessions.
"""
from .daemon import LiveVoice, live_config  # noqa: I001  # Preserve daemon-first eager package initialization.
from .decision_router import DecisionRouter, DecisionResult
from .echo import EchoCancellation, MonitorEchoCancellation, monitor_properties
from .speech import SpeechTurnGate, SileroSpeechDetector, SpokenInterruption, GateFrame
from .playback import Playback, MicrophoneBacklogError, PlaybackBacklogError
from .recovery import ConnectionRecovery, RecoveryDecision
from .standby import OpenWakeWordDetector, StandbyController, WakeWordUnavailable
from .ipc import ControlServer
from .fish_speaker import FishAudioClient, has_emotion_cues, strip_cues
from .config import Config, load as load_config, load_env
from .hypr_monitor import HyprlandMonitor, SessionContext
from . import daemon as daemon
from . import playback as playback
from . import speech as speech
from . import config as config
from . import echo as echo
from . import decision_router as decision_router
from . import hypr_monitor as hypr_monitor
from . import ipc as ipc
from . import recovery as recovery
from . import standby as standby
from . import fish_speaker as fish_speaker
from . import local_speech as local_speech
from . import needle_router as needle_router
from . import progress as progress
from . import acknowledgements as acknowledgements

def __getattr__(name: str):
    import importlib
    try:
        mod = importlib.import_module(f"{__name__}.{name}")
        globals()[name] = mod
        return mod
    except ModuleNotFoundError as e:
        if e.name == f"{__name__}.{name}":
            raise AttributeError(f"module '{__name__}' has no attribute '{name}'") from e
        raise

__version__ = '0.1.0'

__all__ = [
    'Config',
    'ConnectionRecovery',
    'ControlServer',
    'DecisionResult',
    'DecisionRouter',
    'EchoCancellation',
    'FishAudioClient',
    'GateFrame',
    'HyprlandMonitor',
    'LiveVoice',
    'MicrophoneBacklogError',
    'MonitorEchoCancellation',
    'OpenWakeWordDetector',
    'Playback',
    'PlaybackBacklogError',
    'RecoveryDecision',
    'SessionContext',
    'SileroSpeechDetector',
    'SpeechTurnGate',
    'SpokenInterruption',
    'StandbyController',
    'WakeWordUnavailable',
    'has_emotion_cues',
    'live_config',
    'load_config',
    'load_env',
    'monitor_properties',
    'strip_cues',
]
