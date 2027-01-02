"""Deliver control results without interrupting speech or running result text."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sqlite3
import stat
import subprocess
from contextlib import closing
from datetime import UTC, datetime

from control import guardian
from foundation.timezones import default_timezone
from memory.proactive import QuietHours, default_root
from memory.proactive.routine import ACTIVITIES, PROTECTED, Routine, routine_settings

from .progress import ProgressUpdates, announce_progress

log = logging.getLogger('voice_layer')


def _can_interrupt(now: datetime) -> bool:
    quiet = os.getenv('JARVIS_PROACTIVE_QUIET_HOURS')
    if quiet and QuietHours.parse(quiet, os.getenv('JARVIS_PROACTIVE_TIMEZONE') or default_timezone()).contains(now):
        return False
    if os.getenv('RESOURCE_PROFILE', '').strip().casefold() in ('gaming', 'recording'):
        return False

    # Do not create, migrate or publish memory state just to check admission.
    path = default_root().absolute() / 'proactive.db'
    try:
        info = path.lstat()
    except FileNotFoundError:
        return True  # No routine configured.
    root = path.parent.lstat()
    if (not stat.S_ISDIR(root.st_mode) or not stat.S_ISREG(info.st_mode)
            or any(s.st_uid != os.getuid() or s.st_mode & 0o077 for s in (root, info))):
        return False
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=.1)) as db:
        has_routine = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='routine'"
        ).fetchone()
        if not has_routine:
            return True  # Uninitialized routine; no owner policy to enforce.
        row = db.execute(
            'SELECT activity, settings FROM routine JOIN control USING (id) '
            'WHERE id=1 AND paused=0 AND stop_all=0'
        ).fetchone()
    if not row or row[0] not in ACTIVITIES or row[0] in PROTECTED:
        return False
    routine = Routine.parse(routine_settings(json.loads(row[1])))
    return not routine.personal.contains(now)


def _admit_proactive() -> bool:
    try:
        if not _can_interrupt(datetime.now(UTC)):
            return False
        guardian.check_action('proactive_announcement', {})
        return True
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, RecursionError):
        # A damaged or unavailable policy must not disclose an alert.
        return False


async def proactive_allowed() -> bool:
    """Check current owner activity and Guardian off the audio loop, at dispatch."""
    return await asyncio.to_thread(_admit_proactive)


def desktop_notification(text: str) -> bool:
    if not shutil.which('notify-send'):
        return False
    try:
        result = subprocess.run(
            ['notify-send', '-a', 'JARVIS', '-u', 'normal', '--',
             'JARVIS background result', text[:2400]],
            capture_output=True, timeout=3, check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


async def deliver_once(voice, control, notify=desktop_notification) -> None:
    events = await control.background_events()
    for event in events:
        # Muting, disconnection and private standby never start a cloud session.
        offline = (not voice.connected or voice.muted or voice.standby_active
                   or voice.standby.engaged)
        if offline:
            if not control.config.notify or not await proactive_allowed():
                return
            delivered = await asyncio.to_thread(notify, event['text'])
        else:
            delivered = await voice.announce_background(event['text'])
        if not delivered:
            return  # Leave the result pending for an idle turn or a later retry.
        await control.acknowledge_event(event['id'])
        if not offline:
            return  # One spoken announcement at a time.


async def monitor(voice, control, interval=2.0) -> None:
    if control is None:
        return
    progress = ProgressUpdates()
    while True:
        await asyncio.sleep(interval)
        try:
            await deliver_once(voice, control)
            await announce_progress(voice, control, progress)
        except Exception:
            # A missing supervisor/notification bus must not disconnect audio.
            log.warning('Background result delivery failed', exc_info=True)
