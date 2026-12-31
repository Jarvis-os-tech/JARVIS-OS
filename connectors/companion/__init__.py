"""Single-owner companion. Only ready inbox summaries and mark-read receipts cross the link."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import secrets
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from connectors.credentials import secure_write
from control import guardian
from control.security import redact_text
from memory.policy import screen_event

LIMIT = 50
Key = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Keys = Annotated[list[Key], Field(max_length=LIMIT)]
Result = Literal['read', 'conflict', 'blocked']



class Message(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Ack(Message):
    key: Key


class Card(Message):
    title: str = Field(max_length=160)
    due: FiniteFloat
    expires: FiniteFloat | None
    urgent: bool


class Cursor(Message):
    revision: int
    known: Keys
    pending: Keys


class Update(Message):
    revision: int
    keys: Keys
    changed: dict[Key, Card] = Field(max_length=LIMIT)
    results: dict[Key, Result] = Field(max_length=LIMIT)


class Conflict(ValueError):
    pass


def private(path: Path, kind=stat.S_ISREG) -> None:
    info = path.lstat()
    if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError('Companion state and credentials must be private and owner-controlled')


class Mailbox:
    """Serialize read-modify-replace across requests, including after a restart."""

    def __init__(self, root: Path, *, clock=time.time):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        private(root, stat.S_ISDIR)
        self.root = root
        self.path = root / 'inbox.json'
        self.clock = clock

    @contextmanager
    def locked(self):
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if self.path.exists():
                private(self.path)
                yield json.loads(self.path.read_bytes())
            else:
                yield {'revision': 0, 'heartbeat': None, 'cards': {}, 'actions': {}}
        finally:
            os.close(fd)

    def save(self, state: dict) -> None:
        secure_write(self.path, json.dumps(state, allow_nan=False))

    def cursor(self) -> Cursor:
        with self.locked() as state:
            return Cursor(revision=state['revision'], known=list(state['cards']),
                          pending=[k for k, v in state['actions'].items() if v == 'queued'])

    def apply(self, update: Update) -> None:
        with self.locked() as state:
            if update.revision != state['revision']:
                raise Conflict('Fetch a fresh cursor')
            actions = state['actions']
            if any(actions.get(k) != 'queued' for k in update.results):
                raise Conflict('Unknown acknowledgement')
            cards = state['cards'] | update.model_dump()['changed']
            if any(k not in cards for k in update.keys):
                raise Conflict('Missing summary')
            actions.update(update.results)
            # Keep every outstanding intent, but only a short history of outcomes.
            history = [k for k, v in actions.items() if v != 'queued']
            for key in history[:-LIMIT]:
                del actions[key]
            self.save({'revision': update.revision + 1, 'heartbeat': self.clock(),
                       'cards': {k: cards[k] for k in update.keys}, 'actions': actions})

    def queue(self, ack: Ack) -> str:
        with self.locked() as state:
            actions = state['actions']
            if ack.key in actions:
                return actions[ack.key]
            card = state['cards'].get(ack.key)
            if not card or expired(card, now=self.clock()) or list(actions.values()).count('queued') >= LIMIT:
                raise Conflict('Refresh inbox')
            guardian.check_action('companion_ack', ack.model_dump())
            actions[ack.key] = 'queued'
            self.save(state)
            return 'queued'

    def view(self) -> dict:
        with self.locked() as state:
            return {'heartbeat': state['heartbeat'], 'actions': state['actions'],
                    'cards': {k: v for k, v in state['cards'].items() if not expired(v, now=self.clock())}}


def expired(card: dict, *, now: float | None = None) -> bool:
    return card['expires'] is not None and card['expires'] <= (time.time() if now is None else now)


def desktop_update(runtime, cursor: Cursor) -> Update:
    """Revalidate the exact ready version and commit the read and its receipt together."""

    results = {}
    cards = {}
    with runtime.store.connect(write=bool(cursor.pending)) as db:
        epoch = guardian.check_action('memory_status', {})
        control = db.execute('SELECT paused, stop_all, revision, activity FROM control CROSS JOIN routine').fetchone()
        allowed = not (control['paused'] or control['stop_all'] or control['activity'] == 'privacy')
        targets = {}
        if allowed:
            rows = db.execute("SELECT id, title, due_at, expires_at, urgency, updated_at FROM cards "
                              "WHERE status='ready' AND (expires_at IS NULL OR expires_at>?) "
                              "ORDER BY due_at, id LIMIT ?", (runtime.clock(), LIMIT))
            for row in rows:
                title = row['title']
                if (screen_event({'title': title}) != 'ordinary' or redact_text(title) != title
                        or any(len(word) >= 40 and word.isascii() for word in title.split())):
                    title = 'Private item — review on desktop'
                # The opaque revision also invalidates old requests on stop/resume or snooze.
                version = json.dumps([epoch, control['revision'], *row, title])
                key = hashlib.sha256(version.encode()).hexdigest()
                targets[key] = row['id']
                cards[key] = Card(title=title[:160], due=row['due_at'], expires=row['expires_at'],
                                  urgent=row['urgency'] == 'high')
        for key in cursor.pending:
            if db.execute("SELECT 1 FROM ledger WHERE kind='companion_read' AND detail=? LIMIT 1", (key,)).fetchone():
                results[key] = 'read'
                continue
            if not allowed or key not in targets:
                results[key] = 'conflict' if allowed else 'blocked'
                continue
            try:
                guardian.check_action('companion_ack', {'key': key}, epoch=epoch)
            except PermissionError:
                results[key] = 'blocked'
                continue
            # Runtime.ack opens another transaction; use its Store to avoid a check/write race.
            db.execute("UPDATE cards SET status='read', updated_at=? WHERE id=?", (runtime.clock(), targets[key]))
            runtime.store.ledger(db, 'companion_read', key)
            results[key] = 'read'
            del cards[key]
    if 'read' in results.values():
        runtime.publish()
    return Update(revision=cursor.revision, keys=list(cards), results=results,
                  changed={k: v for k, v in cards.items() if k not in cursor.known})
