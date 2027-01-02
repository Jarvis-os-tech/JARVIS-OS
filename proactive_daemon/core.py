"""Proactive Daemon Core - event-driven proactive assistant.

Runs continuously, reacting to system resource changes via SystemWatch and
periodically ticking ProactiveRuntime. Control commands arrive over a
mode-0600 UNIX socket authenticated by SO_PEERCRED.
"""
import asyncio
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from kernel.ipc import same_user_peer, start_control_server, unlink_owned_socket
from kernel.proactive.planner import AutonomousPlanner  # noqa: F401  # Runtime dependency wiring
from kernel.proactive.policy import ProactivePolicy  # noqa: F401
from kernel.proactive.runtime import ProactiveRuntime
from kernel.proactive.system_watch import sample_system
from kernel.workers import BoundedWorker  # noqa: F401
from proactive_daemon.config import ProactiveConfig, default_state_dir, load_config

log = logging.getLogger('proactive_daemon')


class ProactiveDaemon:
    """Long-running proactive daemon with event-driven architecture."""

    def __init__(self, state_dir: Path, config: ProactiveConfig | None = None,
                 shutdown_event: asyncio.Event | None = None):
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.config = config or load_config()
        self.runtime: ProactiveRuntime | None = None
        self._shutdown = shutdown_event or asyncio.Event()
        self._tick_task: asyncio.Task | None = None
        self._system_watch_task: asyncio.Task | None = None
        self._ipc_server: asyncio.AbstractServer | None = None

    async def initialize(self):
        """Initialize the proactive runtime and all subsystems."""
        log.info("Initializing Proactive Daemon...")

        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.runtime = ProactiveRuntime(self.state_dir, orchestrator=None)
        self.system_watch = self.config.system_watch()

        self.runtime.bus.subscribe('battery_low', self._on_battery_alert)
        self.runtime.bus.subscribe('battery_critical', self._on_battery_alert)
        self.runtime.bus.subscribe('battery_full', self._on_battery_alert)
        self.runtime.bus.subscribe('reminder_due', self._on_reminder)
        self.runtime.bus.subscribe('schedule_event', self._on_schedule)
        self.runtime.bus.subscribe('study_progress', self._on_study_progress)
        self.runtime.bus.subscribe('system_alert', self._on_system_alert)

        await self._start_ipc_server()
        log.info("Proactive Daemon initialized")

    async def _start_ipc_server(self):
        """Start the IPC control server for external commands."""
        self.config.socket_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

        async def handle_client(reader, writer):
            if not same_user_peer(writer):
                log.debug("IPC: peer auth failed")
                writer.close()
                return

            try:
                line = await reader.readline()
                if not line:
                    return
                req = json.loads(line.decode("utf-8").strip())
                if not isinstance(req, dict):
                    await self._reply(writer, {"status": "error", "error": "Request must be an object"})
                    return

                cmd = req.get("command")
                if cmd == "status":
                    await self._reply(writer, {"status": "ok", **self._get_status()})
                elif cmd == "tick":
                    result = await self.runtime.tick()
                    await self._reply(writer, {"status": "ok", "result": result})
                elif cmd == "shutdown":
                    await self._reply(writer, {"status": "ok", "message": "Shutting down"})
                    self.shutdown()
                else:
                    await self._reply(writer, {"status": "error", "error": f"Unknown command: {cmd}"})
            except (OSError, UnicodeDecodeError, ValueError) as error:
                log.debug("Ignoring malformed or disconnected IPC client: %s", error)
            finally:
                try:
                    writer.close()
                    await writer.wait_closed()
                except (OSError, RuntimeError):
                    pass

        self._ipc_server = await start_control_server(
            handle_client,
            self.config.socket_path,
        )
        log.info("Proactive IPC Server listening on %s (mode 0600)", self.config.socket_path)

    @staticmethod
    async def _reply(writer, payload: dict) -> None:
        writer.write((json.dumps(payload) + "\n").encode("utf-8"))
        await writer.drain()

    # EventBus invokes listeners synchronously; keep these handlers sync.
    def _on_battery_alert(self, event):
        log.info("Battery alert: %s", event.payload)

    def _on_reminder(self, event):
        log.info("Reminder: %s", event.payload)

    def _on_schedule(self, event):
        log.info("Schedule: %s", event.payload)

    def _on_study_progress(self, event):
        log.info("Study progress: %s", event.payload)

    def _on_system_alert(self, event):
        log.info("System alert: %s", event.payload)

    async def _run_tick_loop(self):
        """Main proactive tick loop - runs continuously."""
        interval = self.config.tick_interval_seconds
        while not self._shutdown.is_set():
            try:
                start = time.monotonic()
                result = await self.runtime.tick()
                elapsed = time.monotonic() - start
                if result.get('results'):
                    log.info("Tick completed in %.2fs: %d results", elapsed, len(result['results']))
                await asyncio.sleep(max(0, interval - elapsed))
            except asyncio.CancelledError:
                break
            except Exception:
                log.exception("Tick error")
                await asyncio.sleep(5)

    async def _run_system_watch(self):
        """Run system resource monitoring with hysteresis."""
        interval = self.config.system_watch_interval_seconds
        while not self._shutdown.is_set():
            try:
                snapshot = sample_system()
                alerts = self.system_watch.observe(snapshot, time.monotonic())
                for alert in alerts:
                    self.runtime.bus.publish(alert.get('event', 'system_alert'), alert)
                    log.info("System alert: %s", alert['text'])
            except asyncio.CancelledError:
                break
            except Exception:
                log.exception("System watch error")
            await asyncio.sleep(interval)

    async def run(self):
        """Main daemon entry point."""
        log.info("Starting Proactive Daemon...")
        await self.initialize()

        self._tick_task = asyncio.create_task(self._run_tick_loop())
        self._system_watch_task = asyncio.create_task(self._run_system_watch())
        await self._shutdown.wait()
        await self.close()

    async def close(self):
        """Cancel background tasks and release the control socket."""
        for task in (self._tick_task, self._system_watch_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        if self._ipc_server is not None:
            identity = None
            try:
                node = self.config.socket_path.lstat()
                identity = (node.st_dev, node.st_ino)
            except FileNotFoundError:
                pass
            self._ipc_server.close()
            await self._ipc_server.wait_closed()
            if identity is not None:
                unlink_owned_socket(self.config.socket_path, identity)
            self._ipc_server = None
        log.info("Proactive Daemon stopped.")

    def _get_status(self) -> dict:
        """Get current daemon status for IPC."""
        return {
            "running": not self._shutdown.is_set(),
            "tick_interval": self.config.tick_interval_seconds,
            "system_watch_interval": self.config.system_watch_interval_seconds,
            "socket_path": str(self.config.socket_path),
        }

    def shutdown(self):
        """Signal shutdown."""
        self._shutdown.set()


async def run_with_shutdown(daemon: ProactiveDaemon, shutdown_event: asyncio.Event):
    await daemon.initialize()
    tick_task = asyncio.create_task(daemon._run_tick_loop())
    system_watch_task = asyncio.create_task(daemon._run_system_watch())
    try:
        await shutdown_event.wait()
    finally:
        daemon.shutdown()
        for task in (tick_task, system_watch_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await daemon.close()


async def main_entry():
    """Main entry point."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
        datefmt='%H:%M:%S'
    )
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()
    daemon = ProactiveDaemon(default_state_dir(), shutdown_event=shutdown_event)
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, shutdown_event.set)
        except NotImplementedError:
            pass
    await run_with_shutdown(daemon, shutdown_event)


def cli_main(args=None):
    try:
        asyncio.run(main_entry())
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    cli_main()
