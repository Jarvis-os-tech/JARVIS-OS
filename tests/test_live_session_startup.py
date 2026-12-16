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
        "entry": str(ROOT / "shell.qml"),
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
    selected = next((item for item in monitors if item.get("focused")), monitors[0] if monitors else {})
    print(selected.get("name", ""))
elif args[0] == "-cn":
    values = {}
    i = 1
    while i < len(args) and args[i] in ("--arg", "--argjson"):
        option, key, value = args[i:i + 3]
        values[key] = int(value) if option == "--argjson" else value
        i += 3
    print(json.dumps(values))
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
        result = subprocess.run([str(ROOT / "bin/live-setup")], check=False, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr

    assert log.read_text().splitlines() == [
        f"DP-2|--no-duplicate --path {ROOT}/shell.qml",
        f"DP-2|--no-duplicate --path {ROOT}/shell.qml",
    ]
    records = [json.loads(line) for line in marker_log.read_text().splitlines()]
    assert all(record["entry"] == str(ROOT / "shell.qml") for record in records)
    assert all(record["wayland_display"] == "wayland-test" for record in records)
    assert all(record["launcher_pid"] == os.getpid() for record in records)
    assert not (runtime_state / "live-shell.json").exists()
    assert (runtime_state / "live-shell.lock").stat().st_mode & 0o777 == 0o600
    assert (state / "jarvis/widget-session").is_dir()
    assert not (tmp_path / "hyprctl.log").exists()
    assert not (tmp_path / "omarchy.log").exists()
    assert not (tmp_path / "config").exists()
    # An explicit launch on the current desktop must own its own intent, not start a login.
    intent.unlink()
    env.pop("JARVIS_LIVE_SHELL")
    env.pop("JARVIS_DE_LAUNCHER_PID", None)
    result = subprocess.run([str(ROOT / "bin/jarvis-de")], check=False, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines()[-1] == f"DP-2|--no-duplicate --path {ROOT}/shell.qml"
    launched = json.loads(marker_log.read_text().splitlines()[2])
    assert launched["launcher_pid"] != os.getpid()
    assert launched["wayland_display"] == "wayland-test"
    assert not intent.exists() and not (runtime_state / "live-shell.json").exists()

    env["JARVIS_LIVE_SHELL"] = "1"

    rejected = subprocess.run([str(ROOT / "bin/live-setup")], check=False, env=env, capture_output=True, text=True)
    assert rejected.returncode != 0 and "intent marker" in rejected.stderr
    assert not (tmp_path / "hyprctl.log").exists()
    wayland_socket.close()


def test_shell_crash_recovers_only_for_its_own_login(tmp_path):
    runtime, state, wayland, _ = _create_live_authority(tmp_path, include_marker=False)
    qs = tmp_path / "qs"
    qs.write_text("""#!/usr/bin/env bash
test -f "$XDG_RUNTIME_DIR/jarvis/live-shell.json" || exit 11
if [[ ! -e "$HOME/crashed" ]]; then
    touch "$HOME/crashed"
    exit 42
fi
echo recovered
""")
    qs.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path), XDG_RUNTIME_DIR=str(runtime),
               XDG_STATE_HOME=str(tmp_path / "state"), WAYLAND_DISPLAY="wayland-test",
               HYPRLAND_INSTANCE_SIGNATURE="test-session", JARVIS_LIVE_SHELL="1",
               JARVIS_DE_LAUNCHER_PID=str(os.getpid()), PATH=f"{tmp_path}:{os.environ['PATH']}")
    with wayland:
        for desktop, expected in (("Omarchy", 42), ("JARVIS-DE", 0)):
            env["XDG_SESSION_DESKTOP"] = desktop
            result = subprocess.run([str(ROOT / "bin/live-setup")], env=env, capture_output=True,
                                    text=True, timeout=6, check=False)
            assert result.returncode == expected, result.stderr
            assert result.stdout.strip() == ("recovered" if expected == 0 else "")
            assert not (state / "live-shell.json").exists()
            (tmp_path / "crashed").unlink()


def test_live_setup_requires_marker_and_graphical_session(tmp_path):
    env = dict(os.environ, HOME=str(tmp_path / "home"), XDG_STATE_HOME=str(tmp_path / "state"),
               XDG_CONFIG_HOME=str(tmp_path / "config"))
    env.pop("JARVIS_LIVE_SHELL", None)
    env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    result = subprocess.run([str(ROOT / "bin/live-setup")], env=env, capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "marker is required" in result.stderr


def test_marked_backend_fails_closed_without_runtime_authority(monkeypatch, tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("JARVIS_LIVE_SHELL", "1")
    monkeypatch.setenv("JARVIS_DE_HUD_ENTRY", str(tmp_path / "not-the-desktop.qml"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))

    try:
        backend.shell_call("status")
    except RuntimeError as error:
        assert "runtime authority is unavailable" in str(error)
    else:
        raise AssertionError("Unavailable live entry unexpectedly routed to a legacy shell")


def test_live_backend_uses_private_marker_and_exact_display(monkeypatch, tmp_path):
    runtime, _, wayland_socket, _ = _create_live_authority(tmp_path)
    entry = ROOT / "shell.qml"
    monkeypatch.setenv("JARVIS_LIVE_SHELL", "1")
    monkeypatch.setenv("JARVIS_DE_HUD_ENTRY", str(entry))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        if command == ["qs", "list", "--all", "--json"]:
            return subprocess.CompletedProcess(command, 0, json.dumps([{"config_path": str(entry)}]), "")
        return subprocess.CompletedProcess(command, 0, '{"ok":true}', "")

    monkeypatch.setattr(backend.shutil, "which", lambda _, path=None: None)
    monkeypatch.setattr(backend.subprocess, "run", run)
    assert backend.shell_call("status") == {"ok": True}
    assert calls[0][0] == ["qs", "list", "--all", "--json"]
    assert calls[1][0] == ["qs", "--path", str(entry), "ipc", "call", "jarvis-hud-preview", "status"]
    assert calls[1][1]["env"]["JARVIS_LIVE_SHELL"] == "1"
    assert calls[1][1]["env"]["WAYLAND_DISPLAY"] == "wayland-test"
    assert "--any-display" not in calls[1][0]
    wayland_socket.close()



def test_live_backend_rejects_missing_malformed_and_stale_authority(monkeypatch, tmp_path):
    cases = (
        ("intent-only", False, None),
        ("malformed", True, "not-json"),
    )
    for name, include_marker, marker_content in cases:
        case = tmp_path / name
        case.mkdir()
        runtime, state, wayland_socket, _ = _create_live_authority(case, include_marker=include_marker)
        if marker_content is not None:
            (state / "live-shell.json").write_text(marker_content)
        monkeypatch.setenv("HOME", str(case / "home"))
        monkeypatch.setenv("XDG_STATE_HOME", str(case / "state"))
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
        monkeypatch.delenv("JARVIS_LIVE_SHELL", raising=False)
        try:
            backend.shell_call("status")
        except RuntimeError as error:
            assert "Live shell runtime authority" in str(error)
        else:
            raise AssertionError(f"{name} authority unexpectedly routed")
        wayland_socket.close()

    stale = tmp_path / "stale"
    stale.mkdir()
    runtime, _, wayland_socket, _ = _create_live_authority(
        stale, marker_data={"owner_pid": 2147483647, "token": "test-session:2147483647"},
    )
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    try:
        backend.shell_call("status")
    except RuntimeError as error:
        assert "invalid or stale" in str(error)
    else:
        raise AssertionError("Stale active marker unexpectedly routed")
    wayland_socket.close()


def test_ordinary_session_keeps_legacy_widget_route(monkeypatch, tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.delenv("JARVIS_LIVE_SHELL", raising=False)
    monkeypatch.delenv("JARVIS_DE_HUD_ENTRY", raising=False)
    with monkeypatch.context() as m:
        m.setattr(backend, "theme_hud_entry", lambda: None)
        m.setattr(backend, "running_standalone_entry", lambda: None)
        m.setattr(backend.shutil, "which", lambda name, path=None: name)
        m.setattr(backend.subprocess, "run", lambda command, **kwargs:
                  subprocess.CompletedProcess(command, 0, '{"ok":true}', ""))
        assert backend.shell_call("status") == {"ok": True}


def test_live_backend_rejects_a_different_caller_display(monkeypatch, tmp_path):
    runtime, _, wayland_socket, _ = _create_live_authority(tmp_path)
    other_socket = socket.socket(socket.AF_UNIX)
    other_socket.bind(str(runtime / "other-wayland"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("WAYLAND_DISPLAY", "other-wayland")
    monkeypatch.delenv("JARVIS_LIVE_SHELL", raising=False)

    try:
        backend.live_session_authority()
    except RuntimeError as error:
        assert "does not match this session" in str(error)
    else:
        raise AssertionError("A different caller display was accepted")
    wayland_socket.close()
    other_socket.close()
def test_generic_widget_cannot_claim_authoritative_task_id():
    try:
        backend.make_widget("text", "spoof", {"text": "not task data"}, widget_id="jarvis_tasks")
    except ValueError as error:
        assert "reserved for task events" in str(error)
    else:
        raise AssertionError("Generic widget claimed the reserved task panel ID")



def test_quickshell_discovery_uses_compatible_list_flags(monkeypatch):
    monkeypatch.delenv("JARVIS_LIVE_SHELL", raising=False)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, json.dumps([
            {"config_path": str(ROOT / "shell.qml")},
        ]), "")

    monkeypatch.setattr(backend.shutil, "which", lambda _: None)
    monkeypatch.setattr(backend.subprocess, "run", run)
    assert backend.running_standalone_entry() == ROOT / "shell.qml"
    assert calls == [["qs", "list", "--all", "--json"]]


def test_session_entry_exports_canonical_live_contract(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    log = tmp_path / "start-env"
    args_log = tmp_path / "start-args"
    start = binary / "start-hyprland"
    start.write_text("""#!/usr/bin/env bash
intent="$XDG_RUNTIME_DIR/jarvis/live-intent"
[[ -f "$intent" && ! -L "$intent" && "$(stat -c %a "$intent")" == 600 ]] || exit 11
printf "%s|%s|%s\\n" "$JARVIS_LIVE_SHELL" "$JARVIS_DE_HUD_ENTRY" "$XDG_SESSION_DESKTOP" >"$START_LOG"
printf "%s|%s|%s\\n" "$JARVIS_DE_ROOT" "$XDG_CURRENT_DESKTOP" "$XDG_SESSION_TYPE" >>"$START_LOG"
printf '%s\\n' "$@" >"$START_ARGS"
""")
    start.chmod(0o755)
    config = tmp_path / "config"
    (config / "omarchy").mkdir(parents=True)
    (config / "omarchy/shell.json").write_text('{"plugins": []}\n')
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    env = dict(os.environ, HOME=str(tmp_path / "home"), XDG_CONFIG_HOME=str(config),
               XDG_STATE_HOME=str(tmp_path / "state"), XDG_RUNTIME_DIR=str(runtime),
               PATH=f"{binary}:{os.environ['PATH']}", START_LOG=str(log), START_ARGS=str(args_log))
    env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    env.pop("JARVIS_LIVE_SHELL", None)

    subprocess.run([str(ROOT / "bin/de")], env=env, check=True, capture_output=True, text=True)

    assert log.read_text().splitlines() == [
        f"1|{ROOT}/shell.qml|JARVIS-DE",
        f"{ROOT}|Hyprland|wayland",
    ]
    assert args_log.read_text().splitlines() == [
        "--", "-c", str(ROOT / "display_server/hypr/jarvis-desktop.lua"),
    ]
    assert (config / "omarchy/shell.json").read_text() == '{"plugins": []}\n'
    assert not (runtime / "jarvis/live-intent").exists()


def test_session_entry_serializes_concurrent_startups(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    start_log = tmp_path / "starts"
    start = binary / "start-hyprland"
    start.write_text('#!/usr/bin/env bash\necho started >>"$START_LOG"\nsleep 1\n')
    start.chmod(0o755)
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    env = dict(os.environ, HOME=str(tmp_path / "home"), XDG_CONFIG_HOME=str(tmp_path / "config"),
               XDG_RUNTIME_DIR=str(runtime), PATH=f"{binary}:{os.environ['PATH']}",
               START_LOG=str(start_log))
    env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    env.pop("JARVIS_LIVE_SHELL", None)

    processes = [subprocess.Popen([str(ROOT / "bin/de")], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for _ in range(2)]
    results = [process.communicate(timeout=5) + (process.returncode,) for process in processes]

    assert sum(code == 0 for _, _, code in results) == 1
    assert start_log.read_text().splitlines() == ["started"]
    assert not (runtime / "jarvis/live-intent").exists()


def test_existing_hyprland_launch_does_not_silently_skip_live_shell(tmp_path):
    env = dict(os.environ, HOME=str(tmp_path / "home"), XDG_CONFIG_HOME=str(tmp_path / "config"),
               XDG_STATE_HOME=str(tmp_path / "state"), HYPRLAND_INSTANCE_SIGNATURE="existing-session",
               XDG_SESSION_DESKTOP="Omarchy")
    env.pop("JARVIS_LIVE_SHELL", None)
    env.pop("JARVIS_DE_HUD_ENTRY", None)
    env.pop("XDG_RUNTIME_DIR", None)

    result = subprocess.run([str(ROOT / "bin/de")], env=env, capture_output=True, text=True, check=False)

    assert result.returncode != 0
    assert "XDG_RUNTIME_DIR must be a private directory" in result.stderr
    assert not (tmp_path / "config").exists()