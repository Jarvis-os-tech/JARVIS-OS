import json
import os
import socket
import subprocess
from pathlib import Path

from widgets import backend
ROOT = Path(__file__).resolve().parents[1]


def _create_live_authority(tmp_path, *, include_marker=True, marker_data=None):
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    wayland_socket = socket.socket(socket.AF_UNIX)
    wayland_socket.bind(str(runtime / "wayland-test"))
    state = runtime / "jarvis"
    state.mkdir(mode=0o700)
    launcher_pid = os.getpid()
    (state / "live-intent").write_text(f"{launcher_pid}\n")
    (state / "live-intent").chmod(0o600)
    data = {
        "entry": str(ROOT / "bin/de"),
        "wayland_display": "wayland-test",
        "signature": "test-session",
        "owner_pid": launcher_pid,
        "launcher_pid": launcher_pid,
        "token": f"test-session:{launcher_pid}",
    }
    if marker_data:
        data.update(marker_data)
    if include_marker:
        marker = state / "live-shell.json"
        marker.write_text(json.dumps(data))
        marker.chmod(0o600)
    return runtime, state, wayland_socket, data


def test_live_setup_launches_only_canonical_desktop_idempotently(tmp_path):
    home = tmp_path / "home"
    state = tmp_path / "state"
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    socket_path = runtime / "wayland-test"
    wayland_socket = socket.socket(socket.AF_UNIX)
    wayland_socket.bind(str(socket_path))
    runtime_state = runtime / "jarvis"
    runtime_state.mkdir(mode=0o700)
    intent = runtime_state / "live-intent"
    intent.write_text(f"{os.getpid()}\n")
    intent.chmod(0o600)
    binary = tmp_path / "bin"
    binary.mkdir(parents=True)
    log = tmp_path / "qs.log"
    marker_log = tmp_path / "markers.jsonl"
    qs = binary / "qs"
    qs.write_text("""#!/usr/bin/env bash
marker="$XDG_RUNTIME_DIR/jarvis/live-shell.json"
[[ -f "$marker" && ! -L "$marker" && "$(stat -c %a "$marker")" == 600 ]] || exit 10
cat "$marker" >>"$MARKER_LOG"
printf "%s|%s\\n" "${JARVIS_PRIMARY_OUTPUT:-}" "$*" >>"$QS_LOG"
""")
    qs.chmod(0o755)
    hyprctl = binary / "hyprctl"
    hyprctl.write_text("""#!/usr/bin/env bash
if [[ "$1" == keyword ]]; then
    printf "%s\\n" "$*" >>"$HYPRCTL_LOG"
else
    printf '%s\\n' '[{"name":"DP-1","focused":false},{"name":"DP-2","focused":true}]'
fi
""")
    hyprctl.chmod(0o755)
    jq = binary / "jq"
    jq.write_text("""#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if args[0] == "-r":
    monitors = json.load(sys.stdin)
elif args[0] == "-w":
    print(json.dumps(json.load(sys.stdin)))
elif args[0] == "-c":
    print(json.dumps(json.load(sys.stdin)))
elif args[0] == "-d":
    for m in json.load(sys.stdin):
        print(m.get("name", ""))
elif args[0] == "-e":
    i = args.index("--arg")
    token = args[i + 2]
    with open(args[-1]) as marker:
        sys.exit(0 if json.load(marker).get("token") == token else 1)
else:
    sys.exit(2)
""")
    jq.chmod(0o755)
    env = dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(state), XDG_CONFIG_HOME=str(tmp_path / "config"),
               XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY="wayland-test",
               PATH=f"{binary}:{os.environ['PATH']}", QS_LOG=str(log), MARKER_LOG=str(marker_log),
               HYPRCTL_LOG=str(tmp_path / "hyprctl.log"), JARVIS_LIVE_SHELL="1",
               HYPRLAND_INSTANCE_SIGNATURE="isolated-test")
    env.pop("OMARCHY_PATH", None)

    for _ in range(2):
        result = subprocess.run([str(ROOT / "bin/de")], check=False, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr

    assert log.read_text().splitlines() == [
        f"DP-2|--no-duplicate --path {ROOT / 'bin/de'}",
        f"DP-2|--no-duplicate --path {ROOT / 'bin/de'}",
    ]
    records = [json.loads(line) for line in marker_log.read_text().splitlines()]

    assert all(record["entry"] == str(ROOT / "bin/de") for record in records)

    assert log.read_text().splitlines()[-1] == f"DP-2|--no-duplicate --path {ROOT / 'bin/de'}"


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