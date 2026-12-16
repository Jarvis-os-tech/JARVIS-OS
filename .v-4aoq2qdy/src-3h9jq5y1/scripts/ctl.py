#!/usr/bin/env python3
"""jarvisctl / voicectl CLI control plane for JARVIS-OS daemon."""
import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path


async def _run_command(command: list[str], *, capture_output: bool = False) -> subprocess.CompletedProcess:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE if capture_output else None,
        stderr=asyncio.subprocess.PIPE if capture_output else None,
    )
    stdout, stderr = await process.communicate()
    return subprocess.CompletedProcess(
        command, process.returncode,
        stdout.decode() if stdout is not None else None,
        stderr.decode() if stderr is not None else None,
    )


def default_socket_path() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    control_sock = Path(runtime_dir) / "jarvis" / "control.sock"
    legacy_sock = Path(runtime_dir) / "jarvis.sock"
    if not control_sock.exists() and legacy_sock.exists():
        return legacy_sock
    return control_sock


def configure_hypr_autostart(enable: bool, autostart_path: Path | None = None) -> bool:
    """Enable or disable JARVIS service autostart in ~/.config/hypr/autostart.lua."""
    if autostart_path is None:
        autostart_path = Path.home() / ".config" / "hypr" / "autostart.lua"
    if not autostart_path.exists():
        if enable:
            try:
                autostart_path.parent.mkdir(parents=True, exist_ok=True)
                autostart_path.write_text('o.launch_on_start("systemctl --user start jarvis-voice.service")\n', encoding="utf-8")
                return True
            except OSError:
                return False
        return True

    try:
        content = autostart_path.read_text(encoding="utf-8")
        line_active = 'o.launch_on_start("systemctl --user start jarvis-voice.service")'
        line_commented = '-- o.launch_on_start("systemctl --user start jarvis-voice.service")'

        if enable:
            if line_commented in content:
                content = content.replace(line_commented, line_active)
            elif line_active not in content:
                content += f"\n{line_active}\n"
        else:
            if line_active in content:
                content = content.replace(line_active, line_commented)

        autostart_path.write_text(content, encoding="utf-8")
        return True
    except OSError:
        return False


async def send_command(socket_path: Path, cmd_payload: dict) -> dict:
    if not socket_path.exists():
        raise FileNotFoundError(f"Daemon not running (socket {socket_path} does not exist)")
    try:
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
    except (ConnectionRefusedError, FileNotFoundError, OSError) as exc:
        raise ConnectionError(f"Daemon not running: {exc}") from exc

    try:
        msg = json.dumps(cmd_payload) + "\n"
        writer.write(msg.encode("utf-8"))
        await writer.drain()
        line = await reader.readline()
        if not line:
            raise ConnectionError("Daemon closed connection without response")
        return json.loads(line.decode("utf-8").strip())
    finally:
        writer.close()
        await writer.wait_closed()


async def subscribe_stream(socket_path: Path, max_events: int | None = None) -> int:
    if not socket_path.exists():
        sys.stderr.write(f"Error: JARVIS daemon not running (socket {socket_path} does not exist)\n")
        return 1
    try:
        reader, writer = await asyncio.open_unix_connection(str(socket_path))
    except (ConnectionRefusedError, FileNotFoundError, OSError) as exc:
        sys.stderr.write(f"Error: JARVIS daemon not running: {exc}\n")
        return 1

    count = 0
    try:
        writer.write((json.dumps({"command": "subscribe"}) + "\n").encode("utf-8"))
        await writer.drain()
        while True:
            line = await reader.readline()
            if not line:
                break
            print(line.decode("utf-8").strip(), flush=True)
            count += 1
            if max_events is not None and count >= max_events:
                break
        return 0
    except (asyncio.CancelledError, KeyboardInterrupt):
        return 0
    finally:
        writer.close()
        await writer.wait_closed()


async def run_async(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="jarvisctl",
        description="Control and inspect the JARVIS-OS continuous voice daemon",
    )
    parser.add_argument(
        "--socket",
        type=Path,
        default=default_socket_path(),
        help="Path to JARVIS UNIX domain socket",
    )

    subparsers = parser.add_subparsers(dest="subcommand", help="Command to run")

    # status
    p_status = subparsers.add_parser("status", help="Query daemon status")
    p_status.add_argument("--json", action="store_true", help="Output raw JSON")

    # toggle / mute
    subparsers.add_parser("toggle", help="Toggle mute state")
    subparsers.add_parser("mute", help="Mute JARVIS")
    subparsers.add_parser("unmute", help="Unmute JARVIS")

    # interrupt
    subparsers.add_parser("interrupt", help="Interrupt active AI speech")

    # start / stop / restart / enable / disable systemd service
    subparsers.add_parser("start", help="Start jarvis-voice systemd service")
    subparsers.add_parser("stop", help="Stop jarvis-voice systemd service")
    subparsers.add_parser("restart", help="Restart jarvis-voice systemd service")
    subparsers.add_parser("enable", help="Enable and start jarvis-voice systemd service and autostart")
    subparsers.add_parser("disable", help="Disable and stop jarvis-voice systemd service and autostart")

    # mode
    p_mode = subparsers.add_parser("mode", help="Query or switch JARVIS operating mode (production/test)")
    p_mode.add_argument("mode", nargs="?", choices=["production", "test", "status", "promote", "sync"], default="status",
                        help="Target mode: production (main), test (dev), status, promote, or sync")
    p_mode.add_argument("--no-restart", action="store_true", help="Do not restart systemd service")
    p_mode.add_argument("--no-sync", action="store_true", help="Do not sync git branch")

    # subscribe
    p_sub = subparsers.add_parser("subscribe", help="Stream the initial state and live updates until disconnect")
    p_sub.add_argument("--max-events", type=int, default=None, help="Stop after N events, including the initial state")

    # heal
    p_heal = subparsers.add_parser("heal", help="Scan and automatically heal JARVIS OS services, audio, and runtime anomalies")
    p_heal.add_argument("--json", action="store_true", help="Output healing report as JSON")

    # systemctl
    p_systemctl = subparsers.add_parser("systemctl", help="Inspect or control JARVIS OS systemd services")
    p_systemctl.add_argument("service_or_action", help="Service name (jarvis, healer, hyprland) or systemctl action (status, start, stop, restart)")
    p_systemctl.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional systemctl arguments (e.g. action or service name)")

    args = parser.parse_args(argv)
    if not args.subcommand:
        parser.print_help()
        return 0

    if args.subcommand == "systemctl":
        services_map = {
            "jarvis": "jarvis-voice.service",
            "jarvis-voice": "jarvis-voice.service",
            "healer": "omarchy-healer.service",
            "omarchy-healer": "omarchy-healer.service",
            "hyprland": "hyprland.service",
            "voice": "jarvis-voice.service",
        }
        known_actions = {"start", "stop", "restart", "status", "enable", "disable", "reload", "is-active", "is-enabled"}

        first = args.service_or_action
        rest = list(args.extra_args or [])

        # Case 1: jarvisctl systemctl jarvis [action]
        if first in services_map:
            service_unit = services_map[first]
            action = rest[0] if rest and rest[0] in known_actions else (rest[0] if rest else "status")
            extra = rest[1:] if rest and rest[0] == action else rest
            cmd = ["systemctl", "--user", action, service_unit] + extra
        # Case 2: jarvisctl systemctl status jarvis
        elif first in known_actions:
            action = first
            target = rest[0] if rest else "jarvis"
            service_unit = services_map.get(target, target if target.endswith(".service") else f"{target}.service")
            extra = rest[1:]
            cmd = ["systemctl", "--user", action, service_unit] + extra
        else:
            cmd = ["systemctl", "--user", first] + rest

        proc = await _run_command(cmd)
        return proc.returncode

    if args.subcommand == "heal":
        try:
            from kernel.self_healer import AutoHealer
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from kernel.self_healer import AutoHealer

        results = AutoHealer.scan_and_heal()
        if getattr(args, "json", False):
            print(json.dumps([r.to_dict() for r in results], indent=2))
        else:
            print("=== JARVIS OS Autonomous Self-Healing Report ===")
            if not results:
                print("✓ All subsystems healthy; no anomalies detected.")
            else:
                for r in results:
                    mark = "✓" if r.success else "✗"
                    print(f"[{mark}] [{r.subsystem.upper()}] {r.issue} -> {r.action_taken}")
                    if r.details:
                        print(f"    Details: {r.details}")
        return 0

    if args.subcommand in ("start", "stop", "restart", "enable", "disable"):
        action = args.subcommand
        if action == "enable":
            await _run_command(["systemctl", "--user", "enable", "jarvis-voice.service"], capture_output=True)
            proc = await _run_command(
                ["systemctl", "--user", "start", "jarvis-voice.service"],
                capture_output=True,
            )
            configure_hypr_autostart(enable=True)
            if proc.returncode != 0:
                sys.stderr.write(f"Failed to start jarvis-voice.service: {proc.stderr}\n")
                return proc.returncode
            print("JARVIS service enabled and started (autostart configured).")
            return 0
        elif action == "disable":
            proc = await _run_command(
                ["systemctl", "--user", "stop", "jarvis-voice.service"],
                capture_output=True,
            )
            await _run_command(["systemctl", "--user", "disable", "jarvis-voice.service"], capture_output=True)
            configure_hypr_autostart(enable=False)
            print("JARVIS service disabled and stopped (autostart removed).")
            return 0
        else:
            proc = await _run_command(
                ["systemctl", "--user", action, "jarvis-voice.service"],
                capture_output=True,
            )
            if proc.returncode != 0:
                sys.stderr.write(f"Failed to {action} jarvis-voice.service: {proc.stderr}\n")
                return proc.returncode
            past = "stopped" if action == "stop" else f"{action}ed"
            print(f"Service jarvis-voice.service {past}.")
            return 0

    if args.subcommand == "mode":
        try:
            from scripts.jarvis_mode import current_mode, switch_mode, sync_branch
        except ImportError:
            try:
                from jarvis_mode import current_mode, switch_mode, sync_branch
            except ImportError:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                from jarvis_mode import current_mode, switch_mode, sync_branch

        try:
            if args.mode == "promote":
                result = switch_mode("production", restart=not args.no_restart)
                print(f"JARVIS promoted to production: branch {result['branch']}, root {result['root']}")
                return 0
            elif args.mode == "sync":
                cur = current_mode()
                root = Path(cur["root"])
                res = sync_branch(root, cur["branch"])
                print(f"JARVIS sync ({cur['mode']}): {res.get('status')} - {res.get('message', res.get('output', ''))}")
                return 0
            else:
                result = switch_mode(args.mode, sync=not getattr(args, 'no_sync', False),
                                     restart=not args.no_restart)
        except (RuntimeError, ValueError) as exc:
            sys.stderr.write(f"Error: {exc}\n")
            return 1

        if args.mode == "status":
            active_str = "running (PID {})".format(result['pid']) if result.get('service_active') and result.get('pid') else (
                "active" if result.get('service_active') else "inactive"
            )
            print(f"JARVIS mode: {result['mode']} (branch {result['branch']})\n  Root:    {result['root']}\n  Service: {active_str}")
        else:
            print(
                f"JARVIS mode: {result['mode']} "
                f"(branch {result['branch']}, {result['root']})"
            )
        return 0

    if args.subcommand == "subscribe":
        return await subscribe_stream(args.socket, max_events=args.max_events)

    cmd_map = {
        "status": {"command": "status"},
        "toggle": {"command": "toggle_mute"},
        "mute": {"command": "set_mute", "muted": True},
        "unmute": {"command": "set_mute", "muted": False},
        "interrupt": {"command": "interrupt"},
    }

    try:
        resp = await send_command(args.socket, cmd_map[args.subcommand])
    except (FileNotFoundError, ConnectionError) as exc:
        sys.stderr.write(f"Error: JARVIS daemon not running ({exc})\n")
        return 1
    except (OSError, ValueError, TypeError) as exc:
        sys.stderr.write(f"Error communicating with daemon: {exc}\n")
        return 1

    if resp.get("status") in ("error", "unavailable"):
        sys.stderr.write(f"Error: {resp.get('error', 'Daemon rejected the command')}\n")
        return 1

    if args.subcommand == "status":
        if getattr(args, "json", False):
            print(json.dumps(resp, indent=2))
        else:
            print("JARVIS-OS Daemon Status:")
            print(f"  Status:      {resp.get('status', 'unknown')}")
            print(f"  State:       {resp.get('state', 'unknown')}")
            print(f"  Muted:       {resp.get('muted', False)}")
            print(f"  Model:       {resp.get('model', 'unknown')}")
            print(f"  Active Jobs: {resp.get('active_jobs', 0)}")
    elif args.subcommand in ("toggle", "mute", "unmute"):
        muted = resp.get("muted")
        print(f"Muted: {muted}")
    elif args.subcommand == "interrupt":
        print("Interrupted active generation.")

    return 0


def main():
    sys.exit(asyncio.run(run_async(sys.argv[1:])))


if __name__ == "__main__":
    main()
