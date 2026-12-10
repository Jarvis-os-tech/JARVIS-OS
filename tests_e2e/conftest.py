"""Shared pytest configuration, isolation fixtures, and markers for tests_e2e/."""
from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
KERNEL_UAPI_HEADER = Path("/usr/lib/modules/7.3.7-3-jarvisos1.0/build/include/uapi/linux/jarvis.h")

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def pytest_configure(config: pytest.Config) -> None:
    """Register E2E tier markers cleanly without pytest warnings."""
    config.addinivalue_line("markers", "tier1: Tier 1 feature coverage checks (F1..F12)")
    config.addinivalue_line("markers", "tier2: Tier 2 boundary & corner-case checks (F1..F12)")
    config.addinivalue_line("markers", "tier3: Tier 3 cross-feature pairwise integration checks")
    config.addinivalue_line("markers", "tier4: Tier 4 real-world end-to-end acceptance workflows")
    config.addinivalue_line("markers", "self_test: Synthetic positive/negative fixture self-validation")


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Return the canonical JARVIS-OS repository root."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def kernel_uapi_header() -> Path:
    """Return the verified host kernel UAPI jarvis.h path."""
    return KERNEL_UAPI_HEADER


@pytest.fixture
def tmp_home(tmp_path: Path) -> Path:
    """Create an isolated temporary HOME hierarchy with standard XDG subdirectories."""
    home = tmp_path / "home"
    for sub in (
        ".config",
        ".local/share",
        ".local/state",
        ".local/bin",
        ".cache",
        "runtime",
        "memory",
    ):
        (home / sub).mkdir(parents=True, exist_ok=True)
    (home / "runtime").chmod(0o700)
    return home


@pytest.fixture
def isolated_env(tmp_home: Path) -> Iterator[dict[str, str]]:
    """Provide a clean environment dictionary isolated from the host user's HOME/XDG state."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env.update(
        {
            "HOME": str(tmp_home),
            "JARVIS_INSTALL_HOME": str(tmp_home),
            "XDG_CONFIG_HOME": str(tmp_home / ".config"),
            "XDG_DATA_HOME": str(tmp_home / ".local/share"),
            "XDG_STATE_HOME": str(tmp_home / ".local/state"),
            "XDG_CACHE_HOME": str(tmp_home / ".cache"),
            "XDG_RUNTIME_DIR": str(tmp_home / "runtime"),
            "JARVIS_MEMORY_PATH": str(tmp_home / "memory"),
        }
    )
    yield env
