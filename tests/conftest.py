import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Test processes must never inherit provider credentials or live-API consent.
os.environ["JARVIS_TESTING"] = "1"
for name in tuple(os.environ):
    if re.search(r"(?:API_KEY|_KEY$|TOKEN|PASSWORD|SECRET|AUTHORIZATION|CREDENTIAL|CLIENT_ID|ACCESS_KEY)",
                 name.upper()):
        os.environ.pop(name, None)
os.environ.pop("JARVIS_LIVE", None)
os.environ["JARVIS_PAIRING_TOKEN"] = "jarvis-test-pairing-token-32-chars"
_TEST_HOME = Path(tempfile.mkdtemp(prefix="jt-"))
_ORIGINAL_ENV = {name: os.environ.get(name) for name in (
    "HOME", "PATH", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
    "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
)}
for directory in ("config", "data", "state", "cache", "runtime"):
    (_TEST_HOME / directory).mkdir(mode=0o700)
os.environ.update(
    HOME=str(_TEST_HOME),
    PATH=os.pathsep.join((str(Path(sys.executable).parent), "/usr/local/bin", "/usr/bin", "/bin")),
    TMPDIR="/tmp",
    XDG_CONFIG_HOME=str(_TEST_HOME / "config"),
    XDG_DATA_HOME=str(_TEST_HOME / "data"),
    XDG_STATE_HOME=str(_TEST_HOME / "state"),
    XDG_CACHE_HOME=str(_TEST_HOME / "cache"),
    XDG_RUNTIME_DIR=str(_TEST_HOME / "runtime"),
)
tempfile.tempdir = "/tmp"
for name in ("JARVIS_INSTALL_HOME", "JARVIS_CONFIG", "JARVIS_MEMORY_PATH", "JARVIS_TEST_ROOT"):
    os.environ.pop(name, None)



root = str(Path(__file__).resolve().parent.parent)
sys.path = [p for p in sys.path if p != root]
sys.path.insert(0, root)

try:
    import sitecustomize  # noqa: F401
except ImportError:
    pass

try:
    import sounddevice  # noqa: F401
except Exception:  # noqa: BLE001 - optional audio import failures use the test mock.
    mock_sd = MagicMock()
    mock_sd.default = MagicMock()
    mock_sd.query_devices.return_value = [{'name': 'default', 'max_input_channels': 2, 'max_output_channels': 2}]
    mock_sd.InputStream = MagicMock()
    mock_sd.OutputStream = MagicMock()
    mock_sd.RawInputStream = MagicMock()
    mock_sd.RawOutputStream = MagicMock()
    mock_sd.PortAudioError = type('PortAudioError', (Exception,), {})
    mock_sd.CallbackStop = type('CallbackStop', (Exception,), {})
    mock_sd.CallbackAbort = type('CallbackAbort', (Exception,), {})
    sys.modules['sounddevice'] = mock_sd


@pytest.fixture(autouse=True)
def isolated_desktop_environment(tmp_path, monkeypatch):
    """Never touch the owner's live proactive routine or Hyprland session from tests."""
    monkeypatch.setenv('JARVIS_PROACTIVE_ROOT', str(tmp_path / 'proactive'))
    monkeypatch.delenv('HYPRLAND_INSTANCE_SIGNATURE', raising=False)



@pytest.fixture(scope="session", autouse=True)
def restore_test_environment():
    try:
        yield
    finally:
        shutil.rmtree(_TEST_HOME, ignore_errors=True)
        for name, value in _ORIGINAL_ENV.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        tempfile.tempdir = None
