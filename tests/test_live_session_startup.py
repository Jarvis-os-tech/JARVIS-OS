import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_live_setup_launches_only_canonical_desktop_idempotently(tmp_path):
    home = tmp_path / "home"
    state = tmp_path / "state"
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    binary = tmp_path / "bin"
    binary.mkdir(parents=True)
    shell_calls = tmp_path / "shell-calls.log"
    omarchy_shell = binary / "omarchy-shell"
    omarchy_shell.write_text("""#!/usr/bin/env bash
printf '%s\\n' "$*" >>"$SHELL_CALLS"
if [[ "$1" == "shell" && "$2" == "reloadPlugins" ]]; then exit 0; fi
if [[ "$1" == "jarvis-canvas" && "$2" == "status" ]]; then
    printf '{"ok":true,"engine":"jarvis-native-v1","release":"%s/widgets"}\\n' "$JARVIS_TEST_ROOT"
    exit 0
fi
exit 2
""")
    omarchy_shell.chmod(0o755)
    env = dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(state), XDG_CONFIG_HOME=str(tmp_path / "config"),
               XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY="wayland-test",
               PATH=f"{binary}:{os.environ['PATH']}", JARVIS_LIVE_SHELL="1",
               JARVIS_TEST_ROOT=str(ROOT), SHELL_CALLS=str(shell_calls),
               HYPRLAND_INSTANCE_SIGNATURE="isolated-test")
    env.pop("OMARCHY_PATH", None)
    shell_config = tmp_path / "config/omarchy/shell.json"
    shell_config.parent.mkdir(parents=True)
    shell_config.write_text('{"version": 1, "plugins": []}\n')
    setup = subprocess.run([str(ROOT / "bin/theme-setup")], check=False, env=env, capture_output=True, text=True)
    assert setup.returncode == 0, setup.stderr

    for _ in range(2):
        result = subprocess.run([str(ROOT / "bin/de")], check=False, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr

    plugin = tmp_path / "config/omarchy/plugins/jarvis.widgets"
    assert (plugin / "release").read_text() == str(ROOT / "widgets")
    assert (plugin / "widgets/Widgets.qml").is_file()
    calls = shell_calls.read_text().splitlines()
    assert calls.count("shell reloadPlugins") == 3  # 1 setup + 2 deploys
    assert "jarvis-canvas status" in calls


def test_launchers_only_address_running_shell(tmp_path):
    shell = tmp_path / "omarchy-shell"
    shell.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n'
                     'if [ "$2" = status ]; then echo "$REPLY"; fi\n')
    shell.chmod(0o755)
    reply = {"ok": True, "engine": "jarvis-native-v1", "release": str(ROOT / "widgets")}
    env = dict(os.environ, HOME=str(tmp_path), PATH=f"{tmp_path}:/usr/bin", REPLY=json.dumps(reply))
    for args in (["jarvis-de"], ["jarvis-shell", "--check"], ["jarvis-de", "--commands"]):
        subprocess.run([ROOT / "bin" / args[0], *args[1:]], env=env, timeout=4, check=True)
    assert (tmp_path / "calls").read_text().splitlines() == [
        "shell reloadPlugins", "jarvis-canvas status", "jarvis-canvas status", "jarvis-canvas control input"]
