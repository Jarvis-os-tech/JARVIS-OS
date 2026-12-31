"""Voice configuration and credential loading."""
import os
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from memory.config import MemoryConfig
from memory.config import load_config as load_memory_config

from .local_speech import LocalSpeechConfig

CONFIG_HOME = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config'))
STATE_HOME = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
RUNTIME_DIR = Path(os.environ.get('XDG_RUNTIME_DIR', STATE_HOME)) / 'jarvis'
SOCKET_PATH = RUNTIME_DIR / 'control.sock'
STATE_FILE = RUNTIME_DIR / 'state.json'
LEVEL_FILE = RUNTIME_DIR / 'level'
ENV_FILE = CONFIG_HOME / 'jarvis-voice' / 'env'


def dir_is_private(path: Path) -> bool:
    s = Path(path).stat()
    return s.st_uid == os.getuid() and stat.S_IMODE(s.st_mode) & 0o077 == 0


def load_env(api_key_env="GEMINI_API_KEY"):
    config_home = Path(os.environ.get('XDG_CONFIG_HOME', CONFIG_HOME))
    env_file = config_home / 'jarvis-voice' / 'env'
    cfg_dot_env = config_home / 'jarvis-voice' / '.env'
    project_env = None if os.environ.get('JARVIS_TESTING') == '1' else Path(__file__).resolve().parents[1] / '.env'
    for f in (env_file, cfg_dot_env, project_env):
        if f is not None and f.is_file():
            for line in f.read_text(encoding='utf-8').splitlines():
                line = line.strip()
                if line.startswith('export '):
                    line = line[7:].strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                name, value = line.split('=', 1)
                name = name.strip()
                val = value.strip().strip('"\'')
                if name and val:
                    curr = os.environ.get(name, "")
                    if name not in os.environ or curr.startswith("PASTE_"):
                        os.environ[name] = val

    setup_file = config_home / 'jarvis-voice' / 'keys'
    if setup_file.is_file():
        from foundation.setup import read_keys
        from kernel.env import is_placeholder

        try:
            keys = read_keys(setup_file)
        except (OSError, ValueError):
            keys = {}
        if keys.pop('JARVIS_LIVE', None) == '1':
            for name, value in keys.items():
                if is_placeholder(os.environ.get(name)) and not is_placeholder(value):
                    os.environ[name] = value

    # If GEMINI_API_KEY is not set directly, check numbered keys (e.g. GEMINI_API_KEY_1, GEMINI_API_KEY_4)
    if 'GEMINI_API_KEY' not in os.environ or os.environ.get('GEMINI_API_KEY', '').startswith('PASTE_'):
        for suffix in ('_1', '_2', '_3', '_4', '_5', '_6', '_7'):
            alt = f"GEMINI_API_KEY{suffix}"
            if alt in os.environ and os.environ[alt] and not os.environ[alt].startswith('PASTE_'):
                os.environ['GEMINI_API_KEY'] = os.environ[alt]
                break

    # GOOGLE_API_KEY defaults to GEMINI_API_KEY if not explicitly set
    if 'GEMINI_API_KEY' in os.environ and not os.environ.get('GOOGLE_API_KEY'):
        os.environ['GOOGLE_API_KEY'] = os.environ['GEMINI_API_KEY']

    if not os.environ.get('GROQ_API_KEY'):
        for suffix in ('_1', '_2', '_3'):
            alt = f"GROQ_API_KEY{suffix}"
            if os.environ.get(alt):
                os.environ['GROQ_API_KEY'] = os.environ[alt]
                break

    # NVIDIA_NIM_API_KEY fallbacks (including numbered keys _2.._5)
    nim_key = os.environ.get('NVIDIA_NIM_API_KEY', '')
    if not nim_key or nim_key.startswith('PASTE_'):
        for suffix in ('', '_1', '_2', '_3', '_4', '_5'):
            alt = f"NVIDIA_NIM_API_KEY{suffix}"
            if alt in os.environ and os.environ[alt] and not os.environ[alt].startswith('PASTE_'):
                os.environ['NVIDIA_NIM_API_KEY'] = os.environ[alt]
                break
    # Also check NVIDIA_API_KEY as fallback
    if not os.environ.get('NVIDIA_NIM_API_KEY') or os.environ.get('NVIDIA_NIM_API_KEY', '').startswith('PASTE_'):
        nv_key = os.environ.get('NVIDIA_API_KEY', '')
        if nv_key and not nv_key.startswith('PASTE_'):
            os.environ['NVIDIA_NIM_API_KEY'] = nv_key
        else:
            for suffix in ('_1', '_2', '_3', '_4', '_5'):
                alt = f"NVIDIA_API_KEY{suffix}"
                if alt in os.environ and os.environ[alt] and not os.environ[alt].startswith('PASTE_'):
                    os.environ['NVIDIA_NIM_API_KEY'] = os.environ[alt]
                    break

@dataclass
class StandbyConfig:
    enabled: bool = True
    threshold: float = 0.50
    vad_threshold: float = 0.50
    arming_delay: float = 0.1

    def validate(self):
        if not isinstance(self.enabled, bool):
            raise TypeError('standby.enabled must be a boolean')
        for name in ('threshold', 'vad_threshold'):
            val = getattr(self, name)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not (0.0 <= float(val) <= 1.0):
                raise ValueError(f'standby.{name} must be between 0.0 and 1.0')
        if not isinstance(self.arming_delay, (int, float)) or isinstance(self.arming_delay, bool) or float(self.arming_delay) < 0.0:
            raise ValueError('standby.arming_delay must be a non-negative number')
        return self


@dataclass
class FillerMixingConfig:
    ducking_window_ms: int = 50
    local_buffer_precharge: int = 2

    def validate(self):
        if not isinstance(self.ducking_window_ms, int) or isinstance(self.ducking_window_ms, bool) or self.ducking_window_ms < 0:
            raise ValueError('fillers.mixing.ducking_window_ms must be a non-negative integer')
        if not isinstance(self.local_buffer_precharge, int) or isinstance(self.local_buffer_precharge, bool) or self.local_buffer_precharge < 0:
            raise ValueError('fillers.mixing.local_buffer_precharge must be a non-negative integer')
        return self


@dataclass
class FillerConfig:
    enable_local_fillers: bool = True
    filler_audio_dir: str = "~/.local/share/jarvis/audio/fillers/"
    phrases: list = field(default_factory=lambda: [
        {"text": "humm", "file": "humm_thoughtful.pcm", "duration_ms": 800, "context": "generic_deep_thought"},
        {"text": "wait a sec", "file": "wait_sec_system.pcm", "duration_ms": 1100, "context": "system_mutation"},
        {"text": "let's see", "file": "lets_see_code.pcm", "duration_ms": 950, "context": "filesystem_grep"},
        {"text": "give me a moment", "file": "moment_agent.pcm", "duration_ms": 1400, "context": "sub_agent_spawn"},
    ])
    mixing: FillerMixingConfig = field(default_factory=FillerMixingConfig)

    def validate(self):
        if not isinstance(self.enable_local_fillers, bool):
            raise TypeError('fillers.enable_local_fillers must be a boolean')
        if not isinstance(self.filler_audio_dir, str):
            raise TypeError('fillers.filler_audio_dir must be a string')
        if not isinstance(self.phrases, list):
            raise TypeError('fillers.phrases must be a list of phrase mappings')
        self.mixing.validate()
        return self



@dataclass
class VADConfig:
    enabled: bool = True
    silence_duration_ms: int = 800
    vad_silence_duration_ms: int = 1200
    activity_handling: str = "START_OF_ACTIVITY_INTERRUPTS"

    def validate(self):
        if not isinstance(self.enabled, bool):
            raise TypeError('vad.enabled must be a boolean')
        for name in ('silence_duration_ms', 'vad_silence_duration_ms'):
            val = getattr(self, name)
            if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                raise ValueError(f'vad.{name} must be a non-negative integer')
        if self.activity_handling not in ("START_OF_ACTIVITY_INTERRUPTS", "NO_INTERRUPTION"):
            raise ValueError('vad.activity_handling must be START_OF_ACTIVITY_INTERRUPTS or NO_INTERRUPTION')
        return self


@dataclass
class DecisionConfig:
    enabled: bool = True
    model: str = 'gemini-decision-1'
    timeout_seconds: float = 2.5

    def validate(self):
        if not isinstance(self.enabled, bool):
            raise TypeError('decision.enabled must be a boolean')
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError('decision.model must be a nonempty string')
        if not isinstance(self.timeout_seconds, (int, float)) or isinstance(self.timeout_seconds, bool) or self.timeout_seconds <= 0:
            raise ValueError('decision.timeout_seconds must be a positive number')
        return self


@dataclass
class Config:
    model: str = 'gemini-3.8-live'
    voice: str = 'Aoede'
    device: str = ''  # Microphone source only
    output_device: str = ''  # Speaker sink; empty uses the system default
    barge_in: bool = True
    barge_in_min_rms: float = 0.018
    barge_in_echo_threshold: float = 0.40
    barge_in_vad_threshold: float = 0.50
    autostart_listening: bool = True
    greet_on_start: bool = True
    # Allow breathing/thinking pauses before handing the turn to the provider.
    turn_silence_frames: int = 60  # 1.2 s; leaves room for thinking pauses
    language: str = 'en-US'
    language_codes: list = field(default_factory=lambda: ['en-US', 'en-IN', 'te-IN', 'hi-IN'])
    api_key_env: str = 'GEMINI_API_KEY'
    enable_tools: bool = True
    allow_shell: bool = True
    dry_run: bool = False
    tasks_enabled: bool = True
    vision_enabled: bool = False
    auto_vad: bool = True
    auto_heal: bool = True
    control: dict = field(default_factory=dict)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    standby: StandbyConfig = field(default_factory=StandbyConfig)
    fillers: FillerConfig = field(default_factory=FillerConfig)
    local_speech: LocalSpeechConfig = field(default_factory=LocalSpeechConfig)
    decision: DecisionConfig = field(default_factory=DecisionConfig)
    vad: VADConfig = field(default_factory=VADConfig)

    def validate(self):
        for name in ('barge_in', 'autostart_listening', 'greet_on_start', 'enable_tools',
                     'allow_shell', 'dry_run', 'tasks_enabled', 'vision_enabled', 'auto_vad', 'auto_heal'):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f'{name} must be a boolean')
        for name in ('model', 'voice', 'device', 'output_device', 'api_key_env', 'language'):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f'{name} must be a string')
        if not isinstance(self.language_codes, list) or not all(isinstance(c, str) and c.strip() for c in self.language_codes):
            raise ValueError('language_codes must be a list of string language codes')
        for name in ('barge_in_min_rms', 'barge_in_echo_threshold', 'barge_in_vad_threshold'):
            val = getattr(self, name)
            if not isinstance(val, (int, float)) or isinstance(val, bool) or val < 0:
                raise ValueError(f'{name} must be a positive number')
        if not isinstance(self.turn_silence_frames, int) or isinstance(self.turn_silence_frames, bool) or self.turn_silence_frames < 10:
            raise ValueError('turn_silence_frames must be an integer >= 10')
        if not self.model.strip() or not self.voice.strip() or not self.api_key_env.isidentifier():
            raise ValueError('model, voice and api_key_env must be valid nonempty values')
        control_config(self)
        self.memory.validate()
        self.standby.validate()
        self.fillers.validate()
        self.local_speech.validate()
        self.decision.validate()
        self.vad.validate()
        return self


def load() -> Config:
    config_home = Path(os.environ.get('XDG_CONFIG_HOME', CONFIG_HOME))
    path = config_home / 'jarvis-voice' / 'config.toml'
    if path.exists():
        data = tomllib.loads(path.read_text())
        fillers_data = data.pop('fillers', None)
        voice_data = data.get('voice', None)
        if isinstance(voice_data, dict) and 'fillers' in voice_data:
            fillers_data = voice_data.pop('fillers')
            if 'voice' in voice_data:
                data['voice'] = voice_data['voice']
            else:
                data.pop('voice', None)
        if fillers_data and isinstance(fillers_data, dict):
            mixing_data = fillers_data.pop('mixing', {})
            mixing_cfg = FillerMixingConfig(**mixing_data) if isinstance(mixing_data, dict) else FillerMixingConfig()
            fillers_cfg = FillerConfig(**fillers_data, mixing=mixing_cfg)
        else:
            fillers_cfg = FillerConfig()

        memory_config = load_memory_config(path).memory
        data.pop('memory', None)
        unknown = set(data) - set(Config.__dataclass_fields__)
        if unknown:
            raise ValueError('Unsupported jarvis-voice setting: ' + ', '.join(sorted(unknown)))
        vad = VADConfig(**data.pop('vad', {}))
        standby_data = data.pop('standby', {})
        speech_data = data.pop('local_speech', {})
        decision = DecisionConfig(**data.pop('decision', {}))
        needle_root = Path(os.environ.get('JARVIS_NEEDLE_HOME', Path.home() / '.local/share/jarvis-runtime/needle'))
        speech_data.setdefault('needle_enabled', (needle_root / 'enabled').is_file())
        local_speech = LocalSpeechConfig(**speech_data)
        standby_cfg = StandbyConfig(**standby_data) if isinstance(standby_data, dict) else StandbyConfig()
        return Config(**data, standby=standby_cfg, fillers=fillers_cfg, local_speech=local_speech,
                      decision=decision, vad=vad, memory=memory_config).validate()
    return Config(memory=load_memory_config().memory).validate()


def control_config(voice_config: Config):
    """One control configuration shared by the voice adapter and control CLI."""
    from control.config import from_mapping
    from control.tasks import validate_config as validate_tasks
    from control.vision import settings as vision_settings

    control_settings = dict(voice_config.control)
    if "provider" not in control_settings and voice_config.api_key_env == "GEMINI_API_KEY":
        control_settings["provider"] = "gemini"
    config = from_mapping(control_settings, **{
        name: getattr(voice_config, name)
        for name in ('allow_shell', 'dry_run', 'tasks_enabled', 'vision_enabled')
    })
    if config.unknown_keys:
        raise ValueError('Unsupported control setting: ' + ', '.join(config.unknown_keys))
    validate_tasks(config)
    vision_settings(config)
    return config
