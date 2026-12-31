"""One local stop fence for UI, voice, tools, queued work and workers."""
import asyncio
import os
import sqlite3
from contextlib import asynccontextmanager

from . import lifecycle

_RECOVERY = {'cancel_last', 'cancel_system_action', 'task_cancel', 'cancel_task', 'enter_standby'}
_READS = {'system_query', 'hypr_query', 'list_windows', 'list_workspaces', 'get_desktop_context',
          'memory_status', 'memory_recall', 'task_status', 'task_list', 'list_tasks', 'get_jarvis_mode',
          'capability_catalog', 'discover_domain_tools', 'framework_list', 'framework_schema'}


def mode():
    value = os.environ.get('AUTONOMY_MODE', 'Balanced').strip().casefold()
    return value if value in ('balanced', 'autonomous') else 'observer'


def check_action(name, args, *, epoch=None):
    stopped, generation = lifecycle.store().policy()
    if name in _RECOVERY:
        return generation
    parent = lifecycle.current()
    if stopped or (epoch is not None and epoch != generation) or (
            parent and parent.guardian_epoch is not None and parent.guardian_epoch != generation):
        raise PermissionError('emergency_stop: previous authorization is no longer valid')
    if mode() == 'observer':
        from .system_control import ACTIONS
        action = args.get('action')
        if name == 'capability_run':
            from .capability_registry import needs_review
            if not needs_review(args.get('capability')):
                return generation
        if not (name in _READS or
                name == 'system_control' and action in ACTIONS and (action.endswith('_get') or action == 'media_status') or
                name == 'workflow_dag' and action in ('list', 'history', 'status', 'plan', 'review')):
            raise PermissionError('Observer mode: action not permitted')
    return generation


@asynccontextmanager
async def interruptible(generation):
    """Watch only while work runs; a fast stop/resume still invalidates it."""
    owner = asyncio.current_task()

    async def watch():
        while True:
            await asyncio.sleep(0.1)
            try:
                if await asyncio.to_thread(lifecycle.store().policy) == (False, generation):
                    continue
            except (OSError, RuntimeError, sqlite3.Error):
                pass
            owner.cancel()
            return

    watcher = asyncio.create_task(watch())
    try:
        yield
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
