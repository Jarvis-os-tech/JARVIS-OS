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
    data = {
        "entry": str(ROOT / "shell.qml"),
        "wayland_display": "wayland-test",
        "signature": "test-session",
        "owner_pid": launcher_pid,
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
    omarchy_root = tmp_path / "omarchy"
    (omarchy_root / "shell").mkdir(parents=True)
    (omarchy_root / "shell/shell.qml").touch()
    omarchy_shell = binary / "omarchy-shell"
    omarchy_shell.write_text('#!/usr/bin/env bash\nprintf "%s|%s\\n" "${OMARCHY_SHELL_IPC_TIMEOUT:-}" "$*" >>"$OMARCHY_LOG"\n')
    omarchy_shell.chmod(0o755)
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
               XDG_RUNTIME_DIR=str(runtime), WAYLAND_DISPLAY="wayland-test", OMARCHY_PATH=str(omarchy_root),
               PATH=f"{binary}:{os.environ['PATH']}", QS_LOG=str(log), MARKER_LOG=str(marker_log),
               HYPRCTL_LOG=str(tmp_path / "hyprctl.log"), OMARCHY_LOG=str(tmp_path / "omarchy.log"),
               JARVIS_LIVE_SHELL="1", HYPRLAND_INSTANCE_SIGNATURE="isolated-test")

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
    assert all(record["owner_pid"] != os.getpid() for record in records)
    assert not (runtime_state / "live-shell.json").exists()
    assert (runtime_state / "live-shell.lock").stat().st_mode & 0o777 == 0o600
    assert (state / "jarvis/widget-session").is_dir()
    assert not (tmp_path / "hyprctl.log").exists()
    assert not (tmp_path / "omarchy.log").exists()
    assert not (tmp_path / "config").exists()
    wayland_socket.close()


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

    monkeypatch.setattr(backend.shutil, "which", lambda *args, **kwargs: None)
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
        m.setattr(backend.shutil, "which", lambda name, **kwargs: name)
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



def test_post_boot_hook_reuses_session_async_and_supervised(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    calls = tmp_path / "systemd-run.log"
    active = tmp_path / "unit-active"
    systemctl = binary / "systemctl"
    systemctl.write_text('#!/usr/bin/env bash\n[[ -e "$UNIT_ACTIVE" ]]\n')
    systemctl.chmod(0o755)
    systemd_run = binary / "systemd-run"
    systemd_run.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$*" >>"$RUN_LOG"\ntouch "$UNIT_ACTIVE"\n')
    systemd_run.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path / "home"), XDG_RUNTIME_DIR=str(tmp_path / "runtime"),
               XDG_CONFIG_HOME=str(tmp_path / "config"), XDG_STATE_HOME=str(tmp_path / "state"),
               PATH=f"{binary}:{os.environ['PATH']}", RUN_LOG=str(calls), UNIT_ACTIVE=str(active),
               HYPRLAND_INSTANCE_SIGNATURE="isolated-test", WAYLAND_DISPLAY="wayland-test",
               OMARCHY_PATH=str(tmp_path / "omarchy"))
    env.pop("JARVIS_LIVE_SHELL", None)
    hook = str(ROOT / "config/omarchy/hooks/post-boot.d/20-jarvis-shell")

    subprocess.run([hook], env=dict(env, HYPRLAND_INSTANCE_SIGNATURE=""), check=True, capture_output=True, text=True)
    assert not calls.exists()
    for _ in range(2):
        subprocess.run([hook], env=dict(env, XDG_SESSION_DESKTOP="Omarchy"), check=True, capture_output=True, text=True)

    args, = calls.read_text().splitlines()
    assert "--no-block" in args
    assert "--unit=jarvis-live-isolated-test.service" in args
    assert "--property=Restart=on-failure" in args
    assert "--property=StartLimitBurst=3" in args
    assert "--setenv=WAYLAND_DISPLAY=wayland-test" in args
    assert "--setenv=XDG_SESSION_DESKTOP=Omarchy" in args
    assert "--property=PartOf=graphical-session.target" in args
    assert str(ROOT / "bin/live-setup") in args
    assert f"--setenv=OMARCHY_PATH={tmp_path / 'omarchy'}" in args

def test_quickshell_discovery_uses_compatible_list_flags(monkeypatch):
    monkeypatch.delenv("JARVIS_LIVE_SHELL", raising=False)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, json.dumps([
            {"config_path": str(ROOT / "shell.qml")},
        ]), "")

    monkeypatch.setattr(backend.shutil, "which", lambda *args, **kwargs: None)
    monkeypatch.setattr(backend.subprocess, "run", run)
    assert backend.running_standalone_entry() == ROOT / "shell.qml"
    assert calls == [["qs", "list", "--all", "--json"]]


def test_cli_without_compositor_does_not_start_another_session(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    sentinel = binary / "start-hyprland"
    sentinel.write_text('#!/usr/bin/env bash\ntouch "$START_LOG"\n')
    sentinel.chmod(0o755)
    start_log = tmp_path / "starts"
    config = tmp_path / "config"
    env = dict(os.environ, HOME=str(tmp_path / "home"), XDG_CONFIG_HOME=str(config),
               PATH=f"{binary}:{os.environ['PATH']}", START_LOG=str(start_log))
    env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    env.pop("WAYLAND_DISPLAY", None)

    result = subprocess.run([str(ROOT / "bin/de")], env=env, capture_output=True, text=True, check=False)

    assert result.returncode != 0
    assert "existing Omarchy/Hyprland session" in result.stderr
    assert not start_log.exists()
    assert not config.exists()


def test_install_hook_is_idempotent_and_preserves_user_hook(tmp_path):
    config = tmp_path / "config"
    hook = config / "omarchy/hooks/post-boot.d/20-jarvis-shell"
    env = dict(os.environ, HOME=str(tmp_path / "home"), XDG_CONFIG_HOME=str(config))
    args = [str(ROOT / "bin/de"), "--install-hook"]
    for _ in range(2):
        subprocess.run(args, env=env, check=True, capture_output=True, text=True)
    assert hook.resolve() == ROOT / "config/omarchy/hooks/post-boot.d/20-jarvis-shell"
    hook.unlink()
    hook.write_text("user-owned hook\n")

    result = subprocess.run(args, env=env, capture_output=True, text=True, check=False)

    assert result.returncode != 0
    assert hook.read_text() == "user-owned hook\n"


def test_package_does_not_register_a_second_login():
    assert "wayland-sessions" not in (ROOT / "packaging/PKGBUILD").read_text()
    assert not (ROOT / "packaging/jarvis-de.desktop").exists()
