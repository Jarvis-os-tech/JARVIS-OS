import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "system_monitor.py"


def test_monitor_uses_proactive_battery_settings_unless_config_explicit(tmp_path, monkeypatch):
    from scripts.system_monitor import load_config
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "jarvis").mkdir()
    (tmp_path / "jarvis/proactive.toml").write_text("battery_low_threshold = 16\nbattery_critical_threshold = 6\n")
    resources = load_config()["resources"]
    assert (resources["battery_low_percent"], resources["battery_critical_percent"]) == (16, 6)
    config = tmp_path / "monitor.json"
    config.write_text('{"resources":{"battery_low_percent":30}}')
    assert load_config(str(config))["resources"]["battery_low_percent"] == 30


def test_cli_help():
    res = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "--once" in res.stdout
    assert "--daemon" in res.stdout
    assert "--test-audio" in res.stdout
    assert "--test-voice" in res.stdout
    assert "--config" in res.stdout


def test_cli_test_audio_argument():
    # Run --test-audio with mock/quiet or just verify it accepts argument and enumerates sounds
    res = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--test-audio", "--quiet-audio"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "Testing alert sounds" in res.stdout
    assert "network_down" in res.stdout
    assert "recovery" in res.stdout


def test_cli_once_json_output(tmp_path):
    # Create minimal test config
    config_file = tmp_path / "test_config.json"
    config_file.write_text(
        json.dumps(
            {
                "network": {
                    "dns_targets": ["127.0.0.1"],
                    "wan_urls": [],
                    "check_gateway": False,
                },
                "servers": {"tcp": [], "http": []},
                "resources": {
                    "cpu_threshold_percent": 99.0,
                    "memory_threshold_percent": 99.0,
                    "disk_threshold_percent": 99.0,
                    "disks": ["/"],
                    "thermal_threshold_celsius": 120.0,
                },
                "services": {"user": [], "system": []},
            }
        )
    )

    res = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--once",
            "--json",
            "--quiet-audio",
            "--quiet-notify",
            "--config",
            str(config_file),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert res.returncode in (0, 1)
    payload = json.loads(res.stdout)
    assert "timestamp" in payload
    assert "summary" in payload
    assert "results" in payload
    assert isinstance(payload["results"], list)
def test_daemon_sigterm_exits_during_active_check(tmp_path):
    ready = tmp_path / "check-started"
    code = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from scripts import system_monitor as monitor\n"
        "monitor.load_config = lambda _: {}\n"
        f"monitor.run_checks = lambda _: (Path({str(ready)!r}).touch(), time.sleep(30))[1]\n"
        "sys.argv = ['system_monitor.py', '--daemon', '--quiet-audio', '--quiet-notify']\n"
        "monitor.main()\n"
    )
    env = os.environ.copy()
    for name in ("HOME", "TMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        path = tmp_path / name.lower().replace("xdg_", "")
        path.mkdir(exist_ok=True)
        env[name] = str(path)

    process = subprocess.Popen(
        [sys.executable, "-c", code],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.exists()
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=1) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
