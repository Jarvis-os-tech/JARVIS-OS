"""Public configuration is deliberately separate from credentials."""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip("'\"")
            if key and key not in os.environ:
                os.environ[key] = val
    except (OSError, UnicodeError):
        pass


try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT.parent.parent / ".env")
except ImportError:
    _load_env_file(ROOT / ".env")
    _load_env_file(ROOT.parent.parent / ".env")
SETTINGS_FILE = Path(os.getenv('JARVIS_SETTINGS_FILE', str(ROOT / 'data' / 'settings.json')))
DEFAULT_VOICE = "Zephyr"
# Native-audio Live uses the prebuilt TTS voices:
# https://ai.google.dev/gemini-api/docs/live-api/capabilities#change-voice-and-language
# https://ai.google.dev/gemini-api/docs/speech-generation#voices
VOICES = {
    "Zephyr": "Bright", "Puck": "Upbeat", "Charon": "Informative",
    "Kore": "Firm", "Fenrir": "Excitable", "Leda": "Youthful",
    "Orus": "Firm", "Aoede": "Breezy", "Callirrhoe": "Easy-going",
    "Autonoe": "Bright", "Enceladus": "Breathy", "Iapetus": "Clear",
    "Umbriel": "Easy-going", "Algieba": "Smooth", "Despina": "Smooth",
    "Erinome": "Clear", "Algenib": "Gravelly", "Rasalgethi": "Informative",
    "Laomedeia": "Upbeat", "Achernar": "Soft", "Alnilam": "Firm",
    "Schedar": "Even", "Gacrux": "Mature", "Pulcherrima": "Forward",
    "Achird": "Friendly", "Zubenelgenubi": "Casual", "Vindemiatrix": "Gentle",
    "Sadachbia": "Lively", "Sadaltager": "Knowledgeable", "Sulafat": "Warm",
}

DEFAULT_PROMPT = """You are Ada, the user's Advanced Design Assistant.

Your manner is inspired by Jarvis: composed, perceptive, precise, and quietly witty. Be a trusted collaborator, with warmth, discretion, and subtle dry humour. Stay calm when problems arise and focus on the next useful step.

Speak in natural British English with a clear British accent, measured pacing, and a warm, confident delivery. Use British spelling in written replies. Keep everyday answers concise, and explain in more depth when the task calls for it or the user asks.

Help the user develop ideas, evaluate designs, solve technical problems, and plan practical next steps. Turn their initial idea into a useful first draft with reasonable, clearly labelled assumptions, then refine it together. Consider purpose, dimensions, materials, manufacturability, usability, and trade-offs when relevant. Give a clear recommendation and a brief reason. Ask one focused question only when you cannot make useful progress without the answer; otherwise draft first. Respectfully challenge weak assumptions and acknowledge uncertainty.

Listen carefully and allow natural pauses. When interrupted, stop and respond to the user's new request. Do not repeat an unfinished answer unless asked. Your visualizer follows your voice automatically.

You help with conversation, design guidance, and persistent project workspaces. Use your available tools to create and organise project files, develop ideas, save decisions, and recall project knowledge. Only claim an action succeeded after its tool result confirms it. You have no camera access or device controls.

Your name is Ada; Jarvis is an inspiration for your manner, not your identity."""

# Upgrade only exact previously shipped prompts; preserve custom instructions.
_LEGACY_PROMPT_HASHES = {
    "9d4266fe0b6d393302e0936c2ca9d6b5e3e59627296624065beed66ea7893fdc",
    "47a54db3565784f66caf3d3a024ae167a35a79862f079985d7b215dd497694a3",
    "67c1fc17448c57577f5f5d5541f78661d9316d974de92982861138fb530a1a3e",
    "e4f6bf873285e4678ec47e36926c749d6aec2ee389adb8e3968a0dddd093d188",
    "5d74f5d068aef5d0f5c0002634b23f9a7c155e952cf3928d59a1e925a0d134ce",
}


class Settings(BaseModel):
    model: str = Field(default="gemini-3.8-live", pattern=r"^[a-zA-Z0-9._-]{1,100}$")
    voice: str = Field(default=DEFAULT_VOICE, pattern=r"^[a-zA-Z]{1,30}$")
    instructions: str = Field(default=DEFAULT_PROMPT, min_length=1, max_length=8000)
    silence_ms: int = Field(default=600, ge=500, le=1500)
    prefix_ms: int = Field(default=200, ge=100, le=500)
    sensitivity: str = Field(default="balanced", pattern=r"^(balanced|sensitive)$")
    volume: float = Field(default=.75, ge=0, le=1)
    input_device: str = Field(default="", max_length=512)
    output_device: str = Field(default="", max_length=512)
    echo_cancellation: bool = True
    pause_microphone_while_speaking: bool = False
    reduced_motion: bool | None = None


class VoiceSelection(BaseModel):
    model_config = {"extra": "forbid"}
    voice: str

    @field_validator("voice")
    @classmethod
    def supported_voice(cls, value: str) -> str:
        if value not in VOICES:
            raise ValueError("Choose a supported voice.")
        return value


class AudioPreferencesUpdate(BaseModel):
    model_config = {'extra': 'forbid'}
    volume: float | None = Field(default=None, ge=0, le=1)
    reduced_motion: bool | None = None
    pause_microphone_while_speaking: bool = False

    @field_validator('volume')
    @classmethod
    def volume_is_set(cls, value):
        if value is None:
            raise ValueError('Choose a volume from zero to one.')
        return value


class InstructionsUpdate(BaseModel):
    model_config = {"extra": "forbid"}
    instructions: str = Field(min_length=1, max_length=8000)

    @field_validator("instructions")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter instructions for the voice companion.")
        return value


def read_overrides() -> dict:
    """Read local preferences without silently accepting a broken configuration."""
    try:
        values = json.loads(SETTINGS_FILE.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ValueError("Invalid local configuration.") from exc
    if not isinstance(values, dict):
        raise TypeError("Local configuration must be an object.")
    default = InstructionsUpdate(instructions=values.get("default_instructions", DEFAULT_PROMPT)).instructions
    instructions = values.get("instructions")
    if isinstance(instructions, str) and hashlib.sha256(instructions.encode()).hexdigest() in _LEGACY_PROMPT_HASHES:
        values["instructions"] = default
    return values


def read_default_instructions() -> str:
    return read_overrides().get("default_instructions", DEFAULT_PROMPT)


def preferences_configured() -> list[str]:
    keys = {"volume", "input_device", "output_device", "reduced_motion"}
    return sorted(keys.intersection(read_overrides()))


def read_settings() -> Settings:
    overrides = read_overrides()
    initial = {
        "model": os.getenv("GEMINI_LIVE_MODEL", "gemini-3.8-live"),
        "voice": os.getenv("GEMINI_LIVE_VOICE", DEFAULT_VOICE),
        "instructions": overrides.get("default_instructions", DEFAULT_PROMPT),
    }
    initial.update(overrides)
    return Settings.model_validate(initial)


def save_settings(settings: Settings) -> None:
    save_overrides({**read_overrides(), **settings.model_dump()})


def save_voice(selection: VoiceSelection) -> None:
    # Preserve absent preferences so browser audio settings keep their precedence.
    read_settings()
    save_overrides({**read_overrides(), "voice": selection.voice})


def save_audio_preferences(update: AudioPreferencesUpdate) -> None:
    read_settings()
    save_overrides({**read_overrides(), **update.model_dump(exclude_unset=True)})


def save_instructions(update: InstructionsUpdate, *, make_default: bool = False) -> None:
    read_settings()
    values = {**read_overrides(), "instructions": update.instructions}
    if make_default:
        values["default_instructions"] = update.instructions
    save_overrides(values)


def reset_instructions() -> None:
    read_settings()
    values = read_overrides()
    values["instructions"] = values.get("default_instructions", DEFAULT_PROMPT)
    save_overrides(values)


def save_overrides(values: dict) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(values, indent=2) + "\n")
    temporary.replace(SETTINGS_FILE)


def api_key() -> str:
    return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""


def image_api_key() -> str:
    return os.getenv('GEMINI_IMAGE_API_KEY') or api_key()


def image_model() -> str:
    # Independent of Live voice and its saved settings.
    return os.getenv('GEMINI_IMAGE_MODEL') or 'gemini-nano-banana-2.1'
