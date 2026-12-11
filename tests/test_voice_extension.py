import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch


def _audio_extension_registry():
    """Load the dependency-light registry without initializing PortAudio."""
    native_engine = ModuleType("voice.engine")
    native_engine.NativeAudioEngine = type("NativeAudioEngine", (), {})
    source = Path(__file__).resolve().parents[1] / "voice" / "extension.py"
    spec = importlib.util.spec_from_file_location("voice.extension_test_impl", source)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"voice.engine": native_engine}):
        spec.loader.exec_module(module)
    return module.AudioExtensionRegistry


class ExtensionFailure(Exception):
    pass


class FailingProcessor:
    def process_input_frame(self, frame: bytes) -> bytes:
        raise ExtensionFailure("processor failed")


class RecordingProcessor:
    def __init__(self):
        self.frames = []

    def process_input_frame(self, frame: bytes) -> bytes:
        self.frames.append(frame)
        return b"\x01\x00"


def test_failed_processor_preserves_frame_and_continues_pipeline():
    registry = _audio_extension_registry()()
    recorder = RecordingProcessor()
    registry.register_processor(FailingProcessor())
    registry.register_processor(recorder)

    result = registry.apply_input_frame(b"\x00\x00")

    assert result == b"\x01\x00"
    assert recorder.frames == [b"\x00\x00"]
    assert registry.processor_errors == 1


def test_failed_hook_does_not_block_later_hooks():
    registry = _audio_extension_registry()()
    observed = []

    class FailingHook:
        def on_state_change(self, state):
            raise ExtensionFailure("hook failed")

    class RecordingHook:
        def on_state_change(self, state):
            observed.append(state)

    registry.register_hook(FailingHook())
    registry.register_hook(RecordingHook())

    registry.dispatch_state_change("speaking")

    assert observed == ["speaking"]
