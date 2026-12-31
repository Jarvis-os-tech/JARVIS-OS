import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(("voice_state", "expect_voice_check"), [
    ("enabled", True), ("disabled", False), ("masked", False), ("masked-runtime", False),
    ("", True), ("not-found", True),
])
def test_session_check_obeys_explicit_voice_disable(tmp_path, voice_state, expect_voice_check):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    calls = tmp_path / "calls"
    systemctl = fake_bin / "systemctl"
    systemctl.write_text(
        "#!/usr/bin/env bash\n"
        "case \"$2\" in\n"
        "  is-enabled) printf '%s\\n' \"$VOICE_STATE\"; [[ \"$VOICE_STATE\" == enabled ]] ;;\n"
        "  is-active) printf '%s\\n' \"${@: -1}\" >> \"$CALL_LOG\" ;;\n"
        "  *) exit 2 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    systemctl.chmod(0o755)
    env = dict(os.environ, PATH=str(fake_bin) + os.pathsep + os.environ["PATH"],
               VOICE_STATE=voice_state, CALL_LOG=str(calls))

    result = subprocess.run(
        ["bash", str(Path(__file__).resolve().parents[1] / "bin/jarvis-session"), "check"],
        env=env, capture_output=True, text=True, timeout=3, check=False,
    )

    assert result.returncode == 0, result.stderr
    checked = calls.read_text(encoding="utf-8").splitlines()
    assert ("jarvis-voice.service" in checked) is expect_voice_check
    assert "jarvis-widgets.service" in checked
