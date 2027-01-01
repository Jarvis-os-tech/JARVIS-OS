# tests/test_config.py
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

def test_default_config():
    from voice.config import Config
    c = Config()
    assert c.model == 'gemini-3.8-live'
    assert c.voice == 'Aoede'
    assert c.barge_in is True
    assert c.autostart_listening is True
    assert c.api_key_env == 'GEMINI_API_KEY'

def test_load_from_toml(tmp_path, monkeypatch):
    toml = tmp_path / 'config.toml'
    toml.write_text('model = "gemini-2.0-flash-live"\nvoice = "Puck"\nbarge_in = false\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    (tmp_path / 'jarvis-voice').mkdir()
    (tmp_path / 'jarvis-voice' / 'config.toml').write_text(toml.read_text())
    from voice.config import load
    c = load()
    assert c.model == 'gemini-2.0-flash-live'
    assert c.voice == 'Puck'
    assert c.barge_in is False

def test_unknown_setting_rejected(tmp_path, monkeypatch):
    (tmp_path / 'jarvis-voice').mkdir()
    (tmp_path / 'jarvis-voice' / 'config.toml').write_text('unknown_key = true\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    import pytest

    from voice.config import load
    with pytest.raises(ValueError, match='Unsupported'):
        load()

def test_load_env_sets_key(tmp_path, monkeypatch):
    (tmp_path / 'jarvis-voice').mkdir()
    env_file = tmp_path / 'jarvis-voice' / 'env'
    env_file.write_text('GEMINI_API_KEY=test-key-12345\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    from voice.config import load_env
    load_env()
    assert os.environ.get('GEMINI_API_KEY') == 'test-key-12345'


def test_load_env_preserves_explicit_google_key_and_selects_numbered_keys(tmp_path, monkeypatch):
    names = (
        'GEMINI_API_KEY', 'GEMINI_API_KEY_1', 'GEMINI_API_KEY_2', 'GOOGLE_API_KEY',
        'NVIDIA_API_KEY', 'NVIDIA_NIM_API_KEY', 'NVIDIA_NIM_API_KEY_1', 'NVIDIA_NIM_API_KEY_2',
    )
    for name in tuple(os.environ):
        if name.startswith('GEMINI_API_KEY_') and name.removeprefix('GEMINI_API_KEY_').isdigit():
            monkeypatch.delenv(name, raising=False)
    for name in names:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    monkeypatch.setenv('JARVIS_TESTING', '1')
    monkeypatch.setenv('GEMINI_API_KEY_2', 'synthetic-gemini-key')
    monkeypatch.setenv('GOOGLE_API_KEY', 'synthetic-explicit-google-key')
    monkeypatch.setenv('NVIDIA_NIM_API_KEY_1', 'PASTE_placeholder')
    monkeypatch.setenv('NVIDIA_NIM_API_KEY_2', 'synthetic-nim-key')

    from voice.config import load_env
    from voice.recovery import live_api_keys

    load_env()

    assert os.environ['GEMINI_API_KEY'] == 'synthetic-gemini-key'
    assert os.environ['GOOGLE_API_KEY'] == 'synthetic-explicit-google-key'
    assert os.environ['NVIDIA_NIM_API_KEY'] == 'synthetic-nim-key'
    assert live_api_keys(os.environ['GEMINI_API_KEY']) == (
        'synthetic-gemini-key', 'synthetic-explicit-google-key',
    )


def test_project_env_is_ignored_in_test_mode(tmp_path, monkeypatch):
    from voice import config

    project = tmp_path / 'project'
    (project / 'voice').mkdir(parents=True)
    (project / '.env').write_text('GEMINI_API_KEY=synthetic-project-only\n')
    monkeypatch.setattr(config, '__file__', str(project / 'voice/config.py'))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'isolated'))
    monkeypatch.setenv('JARVIS_TESTING', '1')
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    # Also clear numbered fallbacks that load_env() may copy from
    for i in range(1, 8):
        monkeypatch.delenv(f'GEMINI_API_KEY_{i}', raising=False)

    config.load_env()
    assert 'GEMINI_API_KEY' not in os.environ


@pytest.mark.parametrize('consent,mode,enabled', [
    ('', 0o600, False), ('JARVIS_LIVE=0\n', 0o600, False),
    ('JARVIS_LIVE=1\n', 0o644, False), ('JARVIS_LIVE=1\n', 0o600, True),
])
def test_setup_keys_require_private_file_and_its_own_live_consent(tmp_path, monkeypatch, consent, mode, enabled):
    from foundation import setup
    from voice import config
    from voice.recovery import live_api_keys

    monkeypatch.setattr(setup, '__file__', str(tmp_path / 'install/foundation/setup.py'))
    monkeypatch.setattr(config, '__file__', str(tmp_path / 'install/voice/config.py'))
    monkeypatch.setattr(os, 'environ', {'XDG_CONFIG_HOME': str(tmp_path), 'JARVIS_LIVE': '1'})
    path = tmp_path / 'jarvis-voice' / 'keys'
    path.parent.mkdir(mode=0o700)
    path.write_text(f'GEMINI_API_KEY_2=synthetic-voice\nGROQ_API_KEY=synthetic-other\n{consent}')
    path.chmod(mode)
    config.load_env()
    assert live_api_keys(None) == (('synthetic-voice',) if enabled else ())
    assert ('GROQ_API_KEY' in os.environ) is enabled


def test_runtime_paths():
    from voice.config import RUNTIME_DIR, SOCKET_PATH, STATE_FILE
    assert RUNTIME_DIR.name == 'jarvis'
    assert SOCKET_PATH.name == 'control.sock'
    assert STATE_FILE.name == 'state.json'


def test_input_and_output_devices_are_independent(tmp_path, monkeypatch):
    from voice.config import load

    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text('device = "microphone"\noutput_device = "speakers"\n')
    config = load()
    assert config.device == 'microphone'
    assert config.output_device == 'speakers'


def test_distributed_example_loads_with_memory(tmp_path, monkeypatch):
    from voice.config import load
    folder = tmp_path / 'jarvis-voice'
    folder.mkdir()
    cfg_example = Path(__file__).parents[1] / 'config/config.toml.example'
    if not cfg_example.exists():
        cfg_example = Path(__file__).parents[1] / 'configs/config.toml.example'
    (folder / 'config.toml').write_text(cfg_example.read_text())
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    config = load()
    assert config.memory.enabled
    config.memory.validate()


def test_invalid_voice_boolean_is_rejected(tmp_path, monkeypatch):
    import pytest

    from voice.config import load
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text('barge_in = "false"\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    with pytest.raises(ValueError, match='barge_in must be a boolean'):
        load()


def test_configured_credential_name_is_loaded(tmp_path, monkeypatch):
    from voice.config import load_env
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'env').write_text('CUSTOM_VOICE_KEY=synthetic-test-value\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    monkeypatch.delenv('CUSTOM_VOICE_KEY', raising=False)
    load_env('CUSTOM_VOICE_KEY')
    assert os.environ['CUSTOM_VOICE_KEY'] == 'synthetic-test-value'
    monkeypatch.delenv('CUSTOM_VOICE_KEY')


def test_control_sections_share_voice_switches_and_preserve_policy(tmp_path, monkeypatch):
    from voice.config import control_config, load
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text('''allow_shell = false
tasks_enabled = false
vision_enabled = false
[control]
allow_shell = true
confirm_patterns = ["custom-danger"]
[control.tasks]
max_active = 2
root = "/tmp/jarvis-synthetic-tasks"
[control.vision]
model = "synthetic-vision"
''')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    control = control_config(load())
    assert control.tasks_max_active == 2
    assert control.tasks_root == '/tmp/jarvis-synthetic-tasks'
    assert control.vision_model == 'synthetic-vision'
    assert not control.allow_shell
    assert not control.tasks_enabled
    assert not control.vision_enabled
    assert 'custom-danger' in control.confirm_patterns
    assert len(control.confirm_patterns) > 1



def test_control_planner_follows_gemini_voice_by_default():
    from voice.config import Config as VoiceConfig
    from voice.config import control_config

    voice = VoiceConfig(tasks_enabled=False, vision_enabled=False)
    control = control_config(voice)
    assert control.provider == "gemini"
    assert control.gemini_planner_model == "gemini-3.5-flash-lite"
    assert control_config(VoiceConfig(
        tasks_enabled=False, vision_enabled=False, control={"provider": "openai"})).provider == "openai"

def test_invalid_control_settings_fail_before_startup():
    import pytest

    from voice.config import Config
    with pytest.raises(ValueError, match='Unsupported control setting'):
        Config(control={'tasks': {'typo': 2}}).validate()
    with pytest.raises(ValueError, match='tasks.max_active'):
        Config(control={'tasks': {'max_active': 0}}).validate()


def test_barge_in_calibration_config(tmp_path, monkeypatch):
    from voice.config import load
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text(
        'barge_in = true\n'
        'barge_in_min_rms = 0.005\n'
        'barge_in_echo_threshold = 0.70\n'
        'barge_in_vad_threshold = 0.55\n'
    )
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    config = load()
    assert config.barge_in is True
    assert config.barge_in_min_rms == 0.005
    assert config.barge_in_echo_threshold == 0.70
    assert config.barge_in_vad_threshold == 0.55


def test_invalid_barge_in_calibration_rejected(tmp_path, monkeypatch):
    import pytest

    from voice.config import load
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text('barge_in_min_rms = "invalid"\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    with pytest.raises(ValueError, match='barge_in_min_rms must be a positive number'):
        load()


def test_language_config_loaded_and_validated(tmp_path, monkeypatch):
    import pytest

    from voice.config import Config, load
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text(
        'language = "en-IN"\n'
        'language_codes = ["en-IN", "en-US"]\n'
    )
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    config = load()
    assert config.language == 'en-IN'
    assert config.language_codes == ['en-IN', 'en-US']

    with pytest.raises(ValueError, match='language_codes must be a list'):
        Config(language_codes="invalid").validate()


def test_standby_config_loaded_and_validated(tmp_path, monkeypatch):
    import pytest

    from voice.config import Config, StandbyConfig, load
    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text(
        '[standby]\n'
        'enabled = true\n'
        'threshold = 0.08\n'
        'vad_threshold = 0.1\n'
    )
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    config = load()
    assert config.standby.enabled is True
    assert config.standby.threshold == 0.08
    assert config.standby.vad_threshold == 0.1

    with pytest.raises(ValueError, match='standby.threshold must be between'):
        Config(standby=StandbyConfig(threshold=1.5)).validate()


def test_vad_config_preserves_nested_and_root_settings(tmp_path, monkeypatch):
    from voice.config import load

    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text('''model = "synthetic-live"
barge_in = true
turn_silence_frames = 75
[vad]
enabled = false
silence_duration_ms = 450
vad_silence_duration_ms = 950
activity_handling = "NO_INTERRUPTION"
[standby]
enabled = false
threshold = 0.08
vad_threshold = 0.1
arming_delay = 0.3
[decision]
enabled = false
model = "synthetic-decision"
timeout_seconds = 4.5
''')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))

    config = load()
    assert config.model == 'synthetic-live'
    assert config.barge_in is True
    assert config.turn_silence_frames == 75
    assert config.vad.enabled is False
    assert config.vad.silence_duration_ms == 450
    assert config.vad.vad_silence_duration_ms == 950
    assert config.vad.activity_handling == 'NO_INTERRUPTION'
    assert config.standby.enabled is False
    assert config.standby.threshold == 0.08
    assert config.standby.vad_threshold == 0.1
    assert config.standby.arming_delay == 0.3
    assert config.decision.enabled is False
    assert config.decision.model == 'synthetic-decision'
    assert config.decision.timeout_seconds == 4.5


@pytest.mark.parametrize('setting,value,error', [
    ('enabled', '"false"', TypeError),
    ('enabled', '1', TypeError),
    ('silence_duration_ms', '-1', ValueError),
    ('silence_duration_ms', 'true', ValueError),
    ('silence_duration_ms', '1.5', ValueError),
    ('silence_duration_ms', '"800"', ValueError),
    ('vad_silence_duration_ms', '-1', ValueError),
    ('vad_silence_duration_ms', 'true', ValueError),
    ('vad_silence_duration_ms', '1.5', ValueError),
    ('vad_silence_duration_ms', '"1200"', ValueError),
    ('activity_handling', '"invalid"', ValueError),
    ('activity_handling', 'true', ValueError),
])
def test_invalid_vad_settings_rejected(tmp_path, monkeypatch, setting, value, error):
    from voice.config import load

    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text(f'[vad]\n{setting} = {value}\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    with pytest.raises(error, match=rf'vad\.{setting} must be'):
        load()


@pytest.mark.parametrize('section', ['vad', 'standby', 'decision'])
def test_unknown_nested_voice_setting_rejected(tmp_path, monkeypatch, section):
    from voice.config import load

    directory = tmp_path / 'jarvis-voice'
    directory.mkdir()
    (directory / 'config.toml').write_text(f'[{section}]\nunknown_key = true\n')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    with pytest.raises(TypeError, match="unexpected keyword argument 'unknown_key'"):
        load()
