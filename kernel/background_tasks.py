"""Unified Asynchronous Background Task Manager for JARVIS OS.

Enables concurrent task execution while maintaining an unblocked, responsive
voice conversation loop. Long-running operations, delegated tasks, and tools
detached during user speech execute in the background and report events
through the background announcement bus.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import sqlite3
import time
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from control.outcomes import PENDING, classify_result

log = logging.getLogger("jarvis.background_tasks")

MAX_RETAINED_TASKS = 64
MAX_PENDING_NOTICES = 128
MAX_ACTIVE_TASKS = 16
MAX_OUTPUT_BUFFER = 16000
MAX_PROGRESS_LENGTH = 500


def _validate_timeout(timeout: float | None, *, allow_none: bool = True) -> float | None:
    if timeout is None:
        if allow_none:
            return None
        raise ValueError("timeout must be a non-negative finite number")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise TypeError("timeout must be a non-negative finite number")
    try:
        value = float(timeout)
    except OverflowError as error:
        raise ValueError("timeout must be a non-negative finite number") from error
    if not math.isfinite(value) or value < 0:
        raise ValueError("timeout must be a non-negative finite number")
    return value


@dataclass
class BackgroundTask:
    id: str
    name: str
    description: str
    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    progress: str = ""
    progress_percent: float | None = None
    latest_output: str = ""
    result: Any | None = None
    error: str | None = None
    detached: bool = False
    notified: bool = False
    _asyncio_task: asyncio.Task | None = field(default=None, repr=False)
    _started_mono: float | None = field(default=None, repr=False)
    _completed_mono: float | None = field(default=None, repr=False)

    @property
    def elapsed_seconds(self) -> float:
        if self._started_mono is not None:
            end = self._completed_mono if self._completed_mono is not None else time.monotonic()
            return max(0.0, end - self._started_mono)
        if self.started_at is None:
            return 0.0
        end = self.completed_at if self.completed_at is not None else time.time()
        return max(0.0, end - self.started_at)

    def summary(self) -> str:
        if self.status == "completed":
            if isinstance(self.result, dict):
                msg = self.result.get("summary") or self.result.get("message") or self.result.get("text")
                if msg:
                    return str(msg)[:300]
            elif isinstance(self.result, str) and self.result.strip():
                return self.result.strip()[:300]
            return f"Completed in {self.elapsed_seconds:.1f}s."
        elif self.status == "failed":
            return f"Failed: {self.error or 'Unknown error'}."
        elif self.status == "cancelled":
            return "Task was cancelled."
        elif self.status == "pending":
            return "The tool reported pending work; its completion is not confirmed."
        elif self.status not in ("queued", "running"):
            return f"Completion not confirmed: {self.error or self.status}."
        elif self.status == "running":
            prog = f" ({self.progress})" if self.progress else ""
            return f"Running for {self.elapsed_seconds:.1f}s{prog}."
        return "Queued."

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "tool": self.tool,
            "arguments": self.arguments,
            "status": self.status,
            "completed": self.status == "completed",
            "created_at": datetime.fromtimestamp(self.created_at, tz=UTC).isoformat(),
            "started_at": datetime.fromtimestamp(self.started_at, tz=UTC).isoformat() if self.started_at else None,
            "completed_at": datetime.fromtimestamp(self.completed_at, tz=UTC).isoformat() if self.completed_at else None,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
            "progress": self.progress,
            "progress_percent": self.progress_percent,
            "latest_output": self.latest_output[-1000:],
            "result": self.result,
            "error": self.error,
            "detached": self.detached,
            "notified": self.notified,
            "summary": self.summary(),
        }


class BackgroundTaskManager:
    """Manages independent background tasks running concurrently with LiveVoice."""

    def __init__(
        self,
        max_retained: int = MAX_RETAINED_TASKS,
        *,
        max_active: int | None = None,
        notice_path: Path | None = None,
    ):
        if max_active is not None and (isinstance(max_active, bool) or not isinstance(max_active, int) or max_active < 1):
            raise ValueError('max_active must be a positive integer')
        self._tasks: dict[str, BackgroundTask] = {}
        self._closed = False
        self._shutting_down = False
        if notice_path is not None:
            notice_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = notice_path.parent.lstat()
            if (notice_path.parent.is_symlink() or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or notice_path.is_symlink()):
                raise PermissionError('Background notices require a private, user-owned directory')
            fd = os.open(notice_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        self._notices = sqlite3.connect(notice_path or ':memory:', timeout=2.0, isolation_level=None)
        if notice_path is not None:
            notice_path.chmod(0o600)
            self._notices.execute('PRAGMA journal_mode=WAL')
        self._notices.execute('CREATE TABLE IF NOT EXISTS notices (task_id TEXT PRIMARY KEY, status TEXT, created REAL)')
        self._notices.execute('CREATE TABLE IF NOT EXISTS receipts (receipt_id TEXT PRIMARY KEY, task_id TEXT, created REAL)')
        self._max_retained = max_retained
        self._max_active = max_active

    def claim_receipt(self, receipt_id: str, task_id: str = '') -> bool:
        """Atomically claim a single-use task/input receipt; returns False on replay."""
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return False
        cur = self._notices.execute(
            'INSERT OR IGNORE INTO receipts (receipt_id, task_id, created) VALUES (?, ?, ?)',
            (receipt_id.strip(), str(task_id), time.time()),
        )
        return cur.rowcount == 1

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._shutting_down = True
        self._notices.close()

    async def shutdown(self, timeout: float = 5.0) -> list[str]:
        """Cancel active tasks, await them within a monotonic deadline, then close notices.

        Returns task IDs that did not finish before the deadline.
        """
        timeout_value = _validate_timeout(timeout, allow_none=False)
        assert timeout_value is not None
        timeout = timeout_value
        self._shutting_down = True
        deadline = time.monotonic() + timeout
        pending_map = {
            t._asyncio_task: t.id
            for t in tuple(self._tasks.values())
            if t._asyncio_task is not None and not t._asyncio_task.done()
        }
        pending = set(pending_map)
        for async_task in pending:
            async_task.cancel()
        try:
            while pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                done, pending = await asyncio.wait(pending, timeout=remaining)
                for fut in done:
                    if not fut.cancelled():
                        fut.exception()
            if pending_map or any(t.completed_at is None for t in self._tasks.values()):
                # Let already-completed adopted-task done_callbacks run before closing _notices.
                await asyncio.sleep(0)
            if pending:
                log.warning(
                    "BackgroundTaskManager shutdown timed out with %d task(s) still pending",
                    len(pending),
                )
            return [pending_map[fut] for fut in pending]
        finally:
            self.close()

    def _active_count(self) -> int:
        return sum(t.completed_at is None for t in self._tasks.values())

    def _effective_max_active(self) -> int:
        return MAX_ACTIVE_TASKS if self._max_active is None else self._max_active

    def _check_admission(self) -> None:
        if self._closed or self._shutting_down:
            raise RuntimeError('Background task manager is closed')
        active = self._active_count()
        max_active = self._effective_max_active()
        if active >= max_active:
            raise RuntimeError(
                f'Background active task limit ({max_active}) reached; wait for running tasks to finish'
            )
        pending, = self._notices.execute('SELECT count(*) FROM notices').fetchone()
        if pending + active >= MAX_PENDING_NOTICES:
            raise RuntimeError('Background notices are full; review pending results before starting more work')

    def can_detach(self) -> bool:
        if self._closed or self._shutting_down:
            return False
        # Reserve space for every running task before starting more work.
        active = self._active_count()
        if active >= self._effective_max_active():
            return False
        pending, = self._notices.execute('SELECT count(*) FROM notices').fetchone()
        return pending + active < MAX_PENDING_NOTICES

    def submit(
        self,
        name: str,
        description: str,
        target: Callable[..., Coroutine[Any, Any, Any]],
        *args: Any,
        tool: str = "",
        arguments: dict[str, Any] | None = None,
        detached: bool = False,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> BackgroundTask:
        """Submit a coroutine target to execute concurrently in the background."""
        timeout = _validate_timeout(timeout, allow_none=True)
        from control.guardian import check_action
        generation = check_action(tool or 'background_task', arguments or {})
        self._check_admission()
        task_id = f"task-{uuid.uuid4().hex}"
        task = BackgroundTask(
            id=task_id,
            name=name or tool or "background_task",
            description=description or f"Task {name or tool}",
            tool=tool,
            arguments=arguments or {},
            detached=detached,
        )
        self._tasks[task_id] = task

        async_task = asyncio.create_task(
            self._run_task(task, target, generation, timeout, *args, **kwargs),
            name=f"jarvis-bg-{task_id}",
        )
        task._asyncio_task = async_task

        self._prune_old_tasks()
        log.info("Started background task %s: '%s'", task_id, task.description)
        return task

    def submit_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None,
        execute_fn: Callable[[str, dict[str, Any] | None], Coroutine[Any, Any, Any]],
        description: str | None = None,
        detached: bool = False,
        timeout: float | None = None,
    ) -> BackgroundTask:
        """Submit an arbitrary tool execution to run in the background."""
        desc = description or self._format_tool_description(name, arguments)
        return self.submit(
            name=name,
            description=desc,
            target=execute_fn,
            name_arg=name,
            arguments_arg=arguments or {},
            tool=name,
            arguments=arguments or {},
            detached=detached,
            timeout=timeout,
        )

    def register_in_flight(
        self,
        name: str,
        arguments: dict[str, Any] | None,
        running_task: asyncio.Task,
        description: str | None = None,
    ) -> BackgroundTask:
        """Adopt an already-running asyncio.Task and detach it to the background."""
        self._check_admission()
        task_id = f"task-{uuid.uuid4().hex}"
        desc = description or self._format_tool_description(name, arguments)
        task = BackgroundTask(
            id=task_id,
            name=name,
            description=desc,
            tool=name,
            arguments=arguments or {},
            status="running",
            started_at=time.time(),
            _started_mono=time.monotonic(),
            detached=True,
            _asyncio_task=running_task,
        )
        self._tasks[task_id] = task
        self._prune_old_tasks()

        # Attach completion callback
        def completed(future: asyncio.Future[Any]) -> None:
            self._handle_adopted_completion(task, future)

        running_task.add_done_callback(completed)
        log.info("Adopted and detached in-flight tool %s to background task %s: '%s'", name, task_id, desc)
        return task

    def _handle_adopted_completion(self, task: BackgroundTask, fut: asyncio.Future) -> None:
        if task.completed_at is None:
            task.completed_at = time.time()
        if task._completed_mono is None:
            task._completed_mono = time.monotonic()
        if fut.cancelled():
            task.status = "cancelled"
            log.info("Detached background task %s was cancelled", task.id)
        elif fut.exception() is not None:
            task.status = "failed"
            task.error = str(fut.exception())
            log.warning("Detached background task %s failed: %s", task.id, task.error)
        else:
            self._record_result(task, fut.result())

        self._enqueue_notification(task)

    @staticmethod
    def _record_result(task: BackgroundTask, result: Any) -> None:
        task.result = result
        if task.tool or isinstance(result, (str, dict)):
            outcome = classify_result(result)
            if not outcome.completed:
                # A downstream job can remain pending after our local runner exits.
                task.status = "pending" if outcome.status in PENDING else outcome.status
                if not outcome.ok:
                    task.error = outcome.detail or outcome.status
                return
        task.status = "completed"

    async def _run_task(
        self,
        task: BackgroundTask,
        target: Callable[..., Coroutine[Any, Any, Any]],
        generation: int,
        timeout: float | None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        task.status = "running"
        task.started_at = time.time()
        task._started_mono = time.monotonic()
        try:
            from control.guardian import check_action, interruptible
            from control.lifecycle import State, TaskEnvelope
            action = TaskEnvelope('background', task.tool or 'task', task_id=task.id,
                                  guardian_epoch=generation, trigger='background')
            with action.bind():
                action.record(State.QUEUED, State.PLANNED)
                check_action(task.tool or 'background_task', task.arguments, epoch=generation)
                action.record(State.RUNNING)
                async with interruptible(generation):
                    if "name_arg" in kwargs and "arguments_arg" in kwargs:
                        name_arg = kwargs.pop("name_arg")
                        arguments_arg = kwargs.pop("arguments_arg")
                        coro = target(name_arg, arguments_arg, *args, **kwargs)
                    else:
                        coro = target(*args, **kwargs)
                    if timeout is not None:
                        async with asyncio.timeout(timeout):
                            result = await coro
                    else:
                        result = await coro
                action.finish(result)
            self._record_result(task, result)
        except asyncio.CancelledError:
            task.status = "cancelled"
            log.info("Background task %s (%s) was cancelled", task.id, task.name)
            raise
        except TimeoutError as exc:
            task.status = "failed"
            task.error = str(exc) or f"Timed out after {timeout}s"
            log.warning("Background task %s (%s) timed out after %.2fs", task.id, task.name, task.elapsed_seconds)
        except Exception as exc:  # noqa: BLE001  # Arbitrary task callbacks must not stop the worker; record the failure.
            task.status = "failed"
            task.error = str(exc)
            log.warning("Background task %s (%s) failed after %.2fs: %s", task.id, task.name, task.elapsed_seconds, exc)
        finally:
            if task.completed_at is None:
                task.completed_at = time.time()
            if task._completed_mono is None:
                task._completed_mono = time.monotonic()
            self._enqueue_notification(task)

    def _enqueue_notification(self, task: BackgroundTask) -> None:
        if task.notified or self._closed:
            return
        try:
            # Never persist tool arguments, descriptions or results. A restart
            # can announce the outcome without replaying private conversation.
            self._notices.execute('INSERT OR IGNORE INTO notices VALUES (?, ?, ?)',
                                  (task.id, task.status, task.completed_at))
        except sqlite3.ProgrammingError:
            log.debug("Skipped notice for %s: notice store already closed", task.id)
            return
        self._prune_old_tasks()

    def _format_tool_description(self, name: str, args: dict[str, Any] | None) -> str:
        args = args or {}
        if name in ("start_hermes_goal", "start_agent_goal", "create_task_agent"):
            task_txt = args.get("task") or args.get("goal") or args.get("description") or ""
            return f"Agent goal: {task_txt}" if task_txt else f"Agent delegation ({name})"
        elif name == "start_task":
            desc = args.get("description") or "Multi-step filesystem task"
            return str(desc)
        elif name == "task_submit":
            goal = args.get("goal") or "Coding and execution task"
            return str(goal)[:100]
        elif name in ("execute_system_command", "run_in_terminal", "shell"):
            cmd = args.get("command") or args.get("cmd") or ""
            return f"System command: {cmd}" if cmd else "System command execution"
        elif name.startswith("api_anything_"):
            return f"API operation: {name.removeprefix('api_anything_')}"
        elif name in ("web_search", "internet_search"):
            q = args.get("query") or ""
            return f"Web search for: {q}" if q else "Web search"
        elif name == "execute_domain_tool":
            domain = args.get("domain", "")
            tname = args.get("tool_name", "")
            return f"{domain}.{tname} execution"
        return f"{name.replace('_', ' ').capitalize()} task"

    def update_progress(self, task_id: str, progress: str, percent: float | None = None, output_chunk: str = "") -> bool:
        task = self._tasks.get(task_id)
        if not task or task.status not in ("queued", "running"):
            return False
        if progress:
            task.progress = str(progress)[:MAX_PROGRESS_LENGTH]
        if percent is not None:
            task.progress_percent = max(0.0, min(100.0, float(percent)))
        if output_chunk:
            task.latest_output = (task.latest_output + output_chunk)[-MAX_OUTPUT_BUFFER:]
        return True

    def cancel(self, task_id: str) -> bool:
        """Cancel a running background task."""
        task = self._tasks.get(task_id)
        if not task or task.status not in ("queued", "running"):
            return False
        task.status = "cancelled"
        if task._asyncio_task and not task._asyncio_task.done():
            task._asyncio_task.cancel()
        if task.completed_at is None:
            task.completed_at = time.time()
        if task._completed_mono is None:
            task._completed_mono = time.monotonic()
        self._enqueue_notification(task)
        log.info("Cancelled background task %s", task_id)
        return True

    def status(self, task_id: str) -> dict[str, Any] | None:
        task = self._tasks.get(task_id)
        return task.to_dict() if task else None

    def list_tasks(self, status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        tasks = list(self._tasks.values())
        if status:
            tasks = [t for t in tasks if t.status == status]
        tasks.sort(key=lambda t: t.created_at, reverse=True)
        return [t.to_dict() for t in tasks[:limit]]

    def active_tasks(self) -> list[BackgroundTask]:
        return [t for t in self._tasks.values() if t.status in ("queued", "running")]

    def get_active_summary(self) -> str:
        """Human-readable summary of running tasks for prompt injection or spoken awareness."""
        active = self.active_tasks()
        if not active:
            return ""
        if len(active) == 1:
            t = active[0]
            prog = f", progress: {t.progress}" if t.progress else ""
            return f'1 active background task: "{t.description}" (ID: {t.id}, {t.status} for {t.elapsed_seconds:.0f}s{prog})'
        parts = [f'"{t.description}" ({t.id}, {t.elapsed_seconds:.0f}s)' for t in active[:3]]
        extra = f" and {len(active) - 3} more" if len(active) > 3 else ""
        return f"{len(active)} active background tasks: {', '.join(parts)}{extra}"

    def events(self) -> list[dict[str, Any]]:
        """Return pending unacknowledged completion events for spoken delivery."""
        notices = []
        for task_id, status, timestamp in self._notices.execute(
                'SELECT task_id, status, created FROM notices ORDER BY rowid LIMIT 10'):
            task = self._tasks.get(task_id)
            text = (f'Background task "{task.description}" {status}. {task.summary()}' if task
                    else f'Background task {task_id} reported status: {status}.')
            notices.append({'id': f'bg-task:{task_id}', 'task_id': task_id, 'text': text, 'timestamp': timestamp})
        return notices

    def acknowledge_event(self, notice_id: str) -> bool:
        if not notice_id.startswith('bg-task:'):
            return False
        task_id = notice_id.removeprefix('bg-task:')
        if not self._notices.execute('DELETE FROM notices WHERE task_id=?', (task_id,)).rowcount:
            return False
        if task_id in self._tasks:
            self._tasks[task_id].notified = True
        return True

    def _prune_old_tasks(self) -> None:
        finished = [t for t in self._tasks.values() if t.completed_at is not None]
        if len(finished) > self._max_retained:
            finished.sort(key=lambda t: t.completed_at or t.created_at)
            for t in finished[: len(finished) - self._max_retained]:
                self._tasks.pop(t.id, None)


# Global singleton instance
_GLOBAL_MANAGER: BackgroundTaskManager | None = None


def get_background_task_manager() -> BackgroundTaskManager:
    global _GLOBAL_MANAGER
    if _GLOBAL_MANAGER is None:
        state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
        _GLOBAL_MANAGER = BackgroundTaskManager(notice_path=state / 'jarvis/background/notices.sqlite3')
    return _GLOBAL_MANAGER


def reset_background_task_manager() -> BackgroundTaskManager:
    global _GLOBAL_MANAGER
    _GLOBAL_MANAGER = BackgroundTaskManager()
    return _GLOBAL_MANAGER
