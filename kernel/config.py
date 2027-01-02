"""Dynamic configuration for the Jarvis voice agent.

Loads settings from TOML or JSON config files with sensible defaults.
All previously-hardcoded values become configurable through config files,
environment variables, or CLI arguments.

Priority (highest to lowest):
1. Explicit keyword overrides (from CLI args)
2. Environment variables (JARVIS_*)
3. Config file (explicit, then jarvis/config.toml or .json under the active
   config root, then the read-only legacy location; cwd only without a root override)
4. Built-in defaults
"""
from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from foundation.timezones import default_timezone

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class AgentConfig:
    """Agent identity and persona settings."""
    name: str = 'Jarvis'
    system_instruction: str | None = None  # None = use default template
    voice: str = 'Aoede'
    model: str = 'gemini-3.8-live'
    language: str = 'en'  # Primary language code (e.g. 'en', 'te', 'hi', or 'auto')
    greet_on_activation: bool = True  # Proactively greet user when activated
    greeting_prompt: str | None = None  # Custom greeting instruction if specified
    greeting_cooldown_seconds: int = 14400  # Suppress repeat startup greetings on the same day
    greeting_resume_work: bool = True  # Offer one continuation from saved conversation evidence
    single_sentence: bool = False  # Allow complete answers when the user asks for detail
    tool_router: str = 'gemini'
    groq_tool_model: str = 'openai/gpt-oss-20b'
    tool_router_timeout_seconds: int = 8
    connect_timeout_seconds: int = 10
    auto_heal: bool = True


@dataclass
class AudioConfig:
    """Audio capture and playback parameters."""
    backend: str = 'native'
    native_cushion_s: float = 0.08
    native_webrtc_gain: bool = False
    start_muted: bool = False
    input_sample_rate: int = 16000
    output_sample_rate: int = 24000
    input_frame_ms: int = 20
    output_frame_ms: int = 20
    queue_max_seconds: int = 60
    playback_latency_ms: int = 100
    capture_latency_ms: int = 30
    command_timeout: int = 8
    noise_suppression: bool = True
    local_barge_in: bool = True
    diagnostic_transcripts: bool = False
    mic_volume_percent: int | None = 55
    playback_cushion_s: float = 0.32
    voice_rms_threshold: float = 450.0
    voice_band_ratio: float = 0.55
    duck_after_ms: int = 40
    barge_in_after_ms: int = 300
    release_after_ms: int = 120
    duck_gain: float = 1.0
    fade_ms: int = 10

    def validate(self):
        if self.backend not in ('legacy', 'native', 'pipewire'):
            raise ValueError('audio.backend must be legacy, native or pipewire')
        for name in ('native_webrtc_gain', 'start_muted'):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f'audio.{name} must be a boolean')
        if self.native_webrtc_gain and self.backend != 'native':
            raise ValueError('audio.native_webrtc_gain requires the native backend')
        if (type(self.native_cushion_s) not in (int, float) or
                not math.isfinite(self.native_cushion_s) or not 0 <= self.native_cushion_s <= 1):
            raise ValueError('audio.native_cushion_s must be between 0 and 1')
        for name in ('input_sample_rate', 'output_sample_rate', 'input_frame_ms',
                     'output_frame_ms', 'queue_max_seconds', 'playback_latency_ms',
                     'capture_latency_ms', 'command_timeout', 'duck_after_ms',
                     'barge_in_after_ms', 'release_after_ms'):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f'audio.{name} must be a positive integer')
        if self.input_sample_rate < 8000:
            raise ValueError('audio.input_sample_rate must be at least 8000 for speech detection')
        if self.backend == 'pipewire' and (
                self.input_sample_rate, self.output_sample_rate,
                self.input_frame_ms, self.output_frame_ms) != (16000, 24000, 20, 20):
            raise ValueError('pipewire audio requires 16/24 kHz and 20 ms frames')
        if self.output_sample_rate != 24000:
            raise ValueError('audio.output_sample_rate must be 24000; output resampling is not implemented')
        for direction in ('input', 'output'):
            rate = getattr(self, f'{direction}_sample_rate')
            duration = getattr(self, f'{direction}_frame_ms')
            if rate * duration % 1000:
                raise ValueError(f'audio.{direction}_frame_ms must produce an integral number of samples')
        if self.backend == 'native' and (
                (self.input_sample_rate, self.output_sample_rate, self.input_frame_ms, self.output_frame_ms)
                != (16000, 24000, 20, 20) or self.queue_max_seconds > 120):
            raise ValueError('native audio requires 16/24 kHz, 20 ms frames and at most 120 s backlog')
        if self.barge_in_after_ms <= self.duck_after_ms:
            raise ValueError('audio.barge_in_after_ms must be greater than audio.duck_after_ms')
        if type(self.fade_ms) is not int or self.fade_ms < 0:
            raise ValueError('audio.fade_ms must be a nonnegative integer')
        if type(self.noise_suppression) is not bool:
            raise ValueError('audio.noise_suppression must be a boolean')
        if type(self.local_barge_in) is not bool:
            raise ValueError('audio.local_barge_in must be a boolean')
        if type(self.diagnostic_transcripts) is not bool:
            raise ValueError('audio.diagnostic_transcripts must be a boolean')
        if self.mic_volume_percent is not None and (
                type(self.mic_volume_percent) is not int or not 1 <= self.mic_volume_percent <= 100):
            raise ValueError('audio.mic_volume_percent must be an integer from 1 to 100 or null')
        for name in ('playback_cushion_s', 'voice_rms_threshold', 'voice_band_ratio', 'duck_gain'):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f'audio.{name} must be a finite nonnegative number')
        for name in ('voice_band_ratio', 'duck_gain'):
            if getattr(self, name) > 1:
                raise ValueError(f'audio.{name} must be between 0 and 1')

    @property
    def input_frame_bytes(self) -> int:
        """Bytes per input frame: rate * frame_ms / 1000 * 2 (16-bit mono)."""
        return self.input_sample_rate * self.input_frame_ms // 1000 * 2

    @property
    def output_frame_bytes(self) -> int:
        """Bytes per output frame: rate * frame_ms / 1000 * 2 (16-bit mono)."""
        return self.output_sample_rate * self.output_frame_ms // 1000 * 2

    @property
    def queue_max_chunks(self) -> int:
        """Maximum number of output chunks in the playback queue."""
        chunk_duration = self.output_frame_ms / 1000
        return int(self.queue_max_seconds / chunk_duration) if chunk_duration > 0 else 500


@dataclass
class VADConfig:
    """Voice Activity Detection parameters for Gemini Live."""
    enabled: bool = True
    start_sensitivity: str = 'START_SENSITIVITY_LOW'
    end_sensitivity: str = 'END_SENSITIVITY_LOW'
    prefix_padding_ms: int = 300
    silence_duration_ms: int = 800
    vad_silence_duration_ms: int = 1200
    activity_handling: str = 'START_OF_ACTIVITY_INTERRUPTS'

    def validate(self):
        if type(self.enabled) is not bool:
            raise ValueError('vad.enabled must be a boolean')
        if not self.enabled:
            raise ValueError('vad.enabled must be true; manual activity signals are not implemented')
        for name, choices in (
                ('start_sensitivity', ('START_SENSITIVITY_LOW', 'START_SENSITIVITY_HIGH')),
                ('end_sensitivity', ('END_SENSITIVITY_LOW', 'END_SENSITIVITY_HIGH')),
                ('activity_handling', ('START_OF_ACTIVITY_INTERRUPTS', 'NO_INTERRUPTION'))):
            if getattr(self, name) not in choices:
                raise ValueError(f'vad.{name} must be one of {", ".join(choices)}')
        if type(self.prefix_padding_ms) is not int or self.prefix_padding_ms < 0:
            raise ValueError('vad.prefix_padding_ms must be a nonnegative integer')
        if type(self.silence_duration_ms) is not int or self.silence_duration_ms <= 0:
            raise ValueError('vad.silence_duration_ms must be a positive integer')
        if type(self.vad_silence_duration_ms) is not int or self.vad_silence_duration_ms < 0:
            raise ValueError('vad.vad_silence_duration_ms must be a nonnegative integer')


@dataclass
class SkillsConfig:
    """Skill system configuration."""
    enabled: bool = True
    manifest_dirs: list[str] | None = None  # None = use default bundled dir
    exclude_unavailable: bool = False  # Graceful degradation


@dataclass
class StandbyConfig:
    """Local-only wake-word standby settings."""
    enabled: bool = True
    threshold: float = 0.05
    vad_threshold: float = 0.0
    arming_delay: float = 0.1

    def validate(self):
        if type(self.enabled) is not bool:
            raise ValueError('standby.enabled must be a boolean')
        for name in ('threshold', 'vad_threshold'):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f'standby.{name} must be between 0 and 1')
        if (type(self.arming_delay) not in (int, float) or
                not math.isfinite(self.arming_delay) or self.arming_delay < 0):
            raise ValueError('standby.arming_delay must be a nonnegative number')


@dataclass
class FilesystemConfig:
    """Filesystem autonomy and capability parameters."""
    enabled: bool = True
    autonomous: bool = True  # Full autonomy flag
    allow_delete: bool = True  # Allow permanent deletion in addition to trash
    max_read_chars: int = 50000
    max_write_bytes: int = 5 * 1024 * 1024  # 5 MiB


@dataclass
class MemoryConfig:
    """Persistent memory and optional local background extraction settings."""
    enabled: bool = True
    path: str = ''  # Bridge resolves XDG_STATE_HOME/jarvis-oma/memory
    max_facts: int = 1000
    context_max_chars: int = 6000
    record_sessions: bool = True  # Continuous conversation memory across restarts
    auto_capture: bool = False
    extraction_model: str = ''
    extraction_url: str = 'http://127.0.0.1:11434'
    obsidian_vault: str = ''
    obsidian_auto_sync: bool = True
    obsidian_timezone: str = field(default_factory=default_timezone)
    obsidian_layout: str = 'legacy'
    structured_capture: bool = True  # Local evidence-grounded extraction; no model required
    semantic_retrieval: bool = False  # Requires an explicitly configured embedding model
    semantic_provider: str = 'gemini'
    semantic_model: str = ''
    semantic_url: str = 'http://127.0.0.1:11434'
    semantic_dimension: int = 768
    semantic_min_score: float = 0.55

    def validate(self):
        for name in ('enabled', 'record_sessions', 'auto_capture', 'obsidian_auto_sync',
                     'structured_capture', 'semantic_retrieval'):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f'memory.{name} must be a boolean')
        for name in ('max_facts', 'context_max_chars'):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f'memory.{name} must be a positive integer')
        for name in ('path', 'extraction_model', 'extraction_url', 'obsidian_vault', 'obsidian_timezone',
                     'obsidian_layout', 'semantic_provider', 'semantic_model', 'semantic_url'):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f'memory.{name} must be a string')
        if self.semantic_provider not in ('gemini', 'ollama'):
            raise ValueError('memory.semantic_provider must be gemini or ollama')
        if self.obsidian_layout not in ('legacy', 'organized', 'sovereign'):
            raise ValueError('memory.obsidian_layout must be legacy, organized, or sovereign')
        if (isinstance(self.semantic_min_score, bool) or
                not isinstance(self.semantic_min_score, (int, float)) or
                not 0 <= self.semantic_min_score <= 1):
            raise ValueError('memory.semantic_min_score must be a number from 0 to 1')
        if (isinstance(self.semantic_dimension, bool) or
                not isinstance(self.semantic_dimension, int) or
                not 1 <= self.semantic_dimension <= 65536):
            raise ValueError('memory.semantic_dimension must be an integer from 1 to 65536')
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(self.obsidian_timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError('memory.obsidian_timezone must be a valid IANA timezone') from error
        if self.auto_capture and not self.extraction_model.strip():
            raise ValueError('memory.auto_capture requires a nonempty memory.extraction_model')
        if self.semantic_retrieval and not self.semantic_model.strip():
            raise ValueError('memory.semantic_retrieval requires memory.semantic_model')


@dataclass
class ProactiveConfig:
    """Useful observations and polite delivery; never authorization for actions."""
    enabled: bool = True
    calendar: bool = True
    system_alerts: bool = True
    daily_focus: bool = False
    poll_interval_seconds: int = 30
    calendar_refresh_seconds: int = 120
    quiet_seconds: float = 2.0
    notice_cooldown_seconds: float = 30.0

    def validate(self):
        for name in ('enabled', 'calendar', 'system_alerts', 'daily_focus'):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f'proactive.{name} must be a boolean')
        for name in ('poll_interval_seconds', 'calendar_refresh_seconds'):
            value = getattr(self, name)
            if type(value) is not int or not 5 <= value <= 3600:
                raise ValueError(f'proactive.{name} must be between 5 and 3600 seconds')
        for name in ('quiet_seconds', 'notice_cooldown_seconds'):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 3600:
                raise ValueError(f'proactive.{name} must be between 0 and 3600 seconds')


@dataclass
class Config:
    """Root configuration container."""
    agent: AgentConfig = field(default_factory=AgentConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    vad: VADConfig = field(default_factory=VADConfig)
    skills: SkillsConfig = field(default_factory=SkillsConfig)
    standby: StandbyConfig = field(default_factory=StandbyConfig)
    filesystem: FilesystemConfig = field(default_factory=FilesystemConfig)
    commands: dict[str, str] = field(default_factory=dict)  # command overrides
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    proactive: ProactiveConfig = field(default_factory=ProactiveConfig)

    def validate(self):
        for name in ('model', 'voice'):
            value = getattr(self.agent, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f'agent.{name} must be a nonempty string')
        if self.agent.tool_router not in ('gemini', 'groq'):
            raise ValueError('agent.tool_router must be gemini or groq')
        if not isinstance(self.agent.groq_tool_model, str) or not self.agent.groq_tool_model.strip():
            raise ValueError('agent.groq_tool_model must be a nonempty string')
        if (type(self.agent.tool_router_timeout_seconds) is not int or
                not 1 <= self.agent.tool_router_timeout_seconds <= 30):
            raise ValueError('agent.tool_router_timeout_seconds must be between 1 and 30')
        if (type(self.agent.connect_timeout_seconds) is not int or
                not 1 <= self.agent.connect_timeout_seconds <= 60):
            raise ValueError('agent.connect_timeout_seconds must be between 1 and 60')
        if type(self.skills.enabled) is not bool:
            raise ValueError('skills.enabled must be a boolean')
        self.audio.validate()
        self.vad.validate()
        self.standby.validate()
        self.memory.validate()
        self.proactive.validate()


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------

def _load_toml(path: Path) -> dict:
    """Load a TOML file using the built-in tomllib (Python 3.11+)."""
    import tomllib
    with open(path, 'rb') as fh:
        return tomllib.load(fh)


def _load_json(path: Path) -> dict:
    """Load a JSON config file."""
    return json.loads(path.read_text(encoding='utf-8'))


_LOADERS = {
    '.toml': _load_toml,
    '.json': _load_json,
}


def _find_config_file() -> Path | None:
    """Auto-discover config file from standard locations."""
    # Explicit env var
    env_path = os.getenv('JARVIS_CONFIG')
    if env_path:
        path = Path(env_path).expanduser()
        if path.is_file():
            return path
        log.warning('JARVIS_CONFIG points to %s which does not exist', env_path)
        return None

    install_home = os.getenv('JARVIS_INSTALL_HOME')
    xdg_config = os.getenv('XDG_CONFIG_HOME')
    if install_home:
        config_home = Path(install_home).resolve() / '.config'
    else:
        config_home = Path(xdg_config or Path.home() / '.config')

    voice = config_home / 'jarvis-voice'
    legacy = config_home / 'jarvis-oma'
    canonical = voice
    roots = [voice, legacy]
    if not install_home and not xdg_config:
        roots.append(Path('.'))

    for root in roots:
        for suffix in _LOADERS:
            candidate = root / ('config' + suffix)
            if candidate.is_file():
                if root == legacy:
                    log.warning('Using legacy config %s; migrate to %s', candidate, canonical / candidate.name)
                return candidate
    return None


def _merge_section(target, data: dict):
    """Merge a dict into a dataclass, only setting known fields."""
    known = {f.name for f in fields(target)}
    for key, value in data.items():
        if key in known:
            # Preserve the supplied type so validation cannot hide malformed input.
            setattr(target, key, value)
        else:
            log.warning('Unknown config key ignored: %s', key)


def _apply_env_overrides(config: Config):
    """Apply JARVIS_* environment variables as overrides."""
    defaults = Config()
    env_map = {
        'GEMINI_LIVE_MODEL': ('agent', 'model'),  # Legacy alias; JARVIS_MODEL wins.
        'JARVIS_AGENT_NAME': ('agent', 'name'),
        'JARVIS_VOICE': ('agent', 'voice'),
        'JARVIS_MODEL': ('agent', 'model'),
        'JARVIS_LANGUAGE': ('agent', 'language'),
        'JARVIS_SYSTEM_INSTRUCTION': ('agent', 'system_instruction'),
        'JARVIS_FS_AUTONOMOUS': ('filesystem', 'autonomous'),
        'JARVIS_FS_ALLOW_DELETE': ('filesystem', 'allow_delete'),
        'JARVIS_FS_MAX_READ_CHARS': ('filesystem', 'max_read_chars'),
        'JARVIS_GREET_ON_ACTIVATION': ('agent', 'greet_on_activation'),
        'JARVIS_GREETING_PROMPT': ('agent', 'greeting_prompt'),
        'JARVIS_SINGLE_SENTENCE': ('agent', 'single_sentence'),
        'JARVIS_TOOL_ROUTER': ('agent', 'tool_router'),
        'JARVIS_GROQ_TOOL_MODEL': ('agent', 'groq_tool_model'),
        'JARVIS_NOISE_SUPPRESSION': ('audio', 'noise_suppression'),
        'JARVIS_AUDIO_BACKEND': ('audio', 'backend'),
        'JARVIS_NATIVE_CUSHION_S': ('audio', 'native_cushion_s'),
        'JARVIS_NATIVE_WEBRTC_GAIN': ('audio', 'native_webrtc_gain'),
        'JARVIS_START_MUTED': ('audio', 'start_muted'),
        'JARVIS_LOCAL_BARGE_IN': ('audio', 'local_barge_in'),
        'JARVIS_MIC_VOLUME_PERCENT': ('audio', 'mic_volume_percent'),
        'JARVIS_PLAYBACK_CUSHION_S': ('audio', 'playback_cushion_s'),
        'JARVIS_VAD_ACTIVITY_HANDLING': ('vad', 'activity_handling'),
        'JARVIS_MEMORY_ENABLED': ('memory', 'enabled'),
        'JARVIS_MEMORY_PATH': ('memory', 'path'),
        'JARVIS_OBSIDIAN_VAULT': ('memory', 'obsidian_vault'),
    }
    for env_key, (section, attr) in env_map.items():
        value = os.getenv(env_key)
        if value is not None:
            target_obj = getattr(config, section)
            # Parse using the schema default, even if the file supplied null or
            # a malformed value which this higher-priority override replaces.
            curr = getattr(getattr(defaults, section), attr)
            val: bool | int | float | str
            if env_key == 'JARVIS_MEMORY_ENABLED':
                normalized = value.strip().lower()
                if normalized not in ('true', '1', 'yes', 'false', '0', 'no'):
                    raise ValueError('JARVIS_MEMORY_ENABLED must be a boolean (true/false, 1/0, yes/no)')
                val = normalized in ('true', '1', 'yes')
            elif isinstance(curr, bool):
                normalized = value.strip().lower()
                if normalized not in ('true', '1', 'yes', 'false', '0', 'no'):
                    raise ValueError(f'{env_key} must be a boolean (true/false, 1/0, yes/no)')
                val = normalized in ('true', '1', 'yes')
            elif isinstance(curr, int):
                try:
                    val = int(value.strip())
                except ValueError:
                    raise ValueError(f'{env_key} must be an integer') from None
            elif isinstance(curr, float):
                try:
                    val = float(value.strip())
                except ValueError:
                    raise ValueError(f'{env_key} must be a number') from None
            else:
                val = value.strip()
            setattr(target_obj, attr, val)

    if os.getenv('JARVIS_NO_INTERRUPT', '').strip().lower() in ('true', '1', 'yes'):
        config.vad.activity_handling = 'NO_INTERRUPTION'


def load_config(path: str | Path | None = None, **overrides: Any) -> Config:
    """Load configuration with full priority chain.

    Args:
        path: Explicit config file path. None triggers auto-discovery.
        **overrides: Direct keyword overrides (highest priority).
                     Use dotted keys like agent_name, agent_voice, etc.
    """
    config = Config()

    # 1. Load config file
    config_path = Path(path) if path else _find_config_file()
    if config_path is not None and config_path.is_file():
        suffix = config_path.suffix.lower()
        loader = _LOADERS.get(suffix)
        if loader is None:
            raise ValueError(f'Unsupported config file format: {suffix} (use .toml or .json)')
        try:
            data = loader(config_path)
        except (OSError, ValueError) as error:
            raise ValueError(f'Cannot load config file {config_path}: {error}') from None

        if not isinstance(data, dict):
            raise ValueError(f'Config file must be a mapping, got {type(data).__name__}')

        # Merge sections
        for section_name in ('agent', 'audio', 'vad', 'skills', 'standby', 'filesystem', 'memory', 'proactive'):
            section_data = data.get(section_name)
            if section_name in data and not isinstance(section_data, dict):
                raise ValueError(f'{section_name} section must be a mapping')
            if isinstance(section_data, dict):
                if section_name == 'memory':
                    for key, value in section_data.items():
                        if key in {f.name for f in fields(MemoryConfig)}:
                            setattr(config.memory, key, value)
                        else:
                            log.warning('Unknown config key ignored: %s', key)
                else:
                    _merge_section(getattr(config, section_name), section_data)

        # Command overrides
        commands = data.get('commands')
        if isinstance(commands, dict):
            config.commands.update({
                str(k): str(v) for k, v in commands.items()
                if isinstance(k, str) and isinstance(v, str)
            })

        log.info('Loaded config from %s', config_path)

    # 2. Environment variable overrides
    _apply_env_overrides(config)

    # 3. Direct keyword overrides (highest priority)
    override_map = {
        'agent_name': ('agent', 'name'),
        'voice': ('agent', 'voice'),
        'model': ('agent', 'model'),
        'language': ('agent', 'language'),
        'system_instruction': ('agent', 'system_instruction'),
        'skills_enabled': ('skills', 'enabled'),
        'fs_autonomous': ('filesystem', 'autonomous'),
        'fs_allow_delete': ('filesystem', 'allow_delete'),
        'greet_on_activation': ('agent', 'greet_on_activation'),
        'greeting_prompt': ('agent', 'greeting_prompt'),
        'single_sentence': ('agent', 'single_sentence'),
        'noise_suppression': ('audio', 'noise_suppression'),
        'mic_volume_percent': ('audio', 'mic_volume_percent'),
        'playback_cushion_s': ('audio', 'playback_cushion_s'),
        'activity_handling': ('vad', 'activity_handling'),
    }
    for key, (section, attr) in override_map.items():
        if key in overrides and overrides[key] is not None:
            setattr(getattr(config, section), attr, overrides[key])

    if overrides.get('no_interrupt'):
        config.vad.activity_handling = 'NO_INTERRUPTION'

    config.validate()
    return config
