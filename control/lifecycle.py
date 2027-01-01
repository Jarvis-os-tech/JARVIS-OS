"""Local action journal. Store identifiers and outcomes, never arguments or results."""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import Callable
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache

from .outcomes import PENDING, classify_result


class State(StrEnum):
    QUEUED = 'queued'
    PLANNED = 'planned'
    WAITING = 'waiting_for_approval'
    RUNNING = 'running'
    VERIFYING = 'verifying'
    SUCCEEDED = 'succeeded'
    BLOCKED = 'blocked'
    FAILED = 'failed'
    CANCELLED = 'cancelled'


@lru_cache(maxsize=8)
def _store(path):
    from .dag_workflows import WorkflowStore
    return WorkflowStore(path)


def store():
    from .dag_workflows import _state_dir
    return _store(_state_dir() / 'workflows.sqlite')


_current = ContextVar('action', default=None)
workflow_deadline = ContextVar('workflow_deadline', default=None)  # monotonic, local to a step
workflow_cancelled: ContextVar[Callable[[], bool] | None] = ContextVar('workflow_cancelled', default=None)


def current():
    return _current.get()


def correlation_id():
    return current().correlation_id if current() else uuid.uuid4().hex


@dataclass
class TaskEnvelope:
    source: str
    operation: str
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    correlation_id: str = field(default_factory=correlation_id)
    project_scope: str = 'local'
    trigger: str = 'manual'
    deadline: float | None = None
    guardian_epoch: int | None = field(default_factory=lambda: current().guardian_epoch if current() else None)
    state: State | None = None

    def record(self, *states: State):
        if not states:
            return
        if self.state in (State.SUCCEEDED, State.FAILED, State.BLOCKED, State.CANCELLED):
            raise ValueError('Cannot advance a finished action')
        previous: State | None = self.state
        for state in states:
            if state == State.SUCCEEDED and previous != State.VERIFYING:
                raise ValueError('Verification required before success')
            previous = state
        operation = self.operation if re.fullmatch(r'[a-zA-Z0-9_.:-]{1,96}', self.operation) else 'unknown'
        with closing(store()._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.executemany('INSERT INTO action_history(task_id,correlation_id,source,operation,project_scope,'
                           'trigger,deadline,epoch,state,timestamp) VALUES (?,?,?,?,?,?,?,?,?,?)',
                           [(self.task_id, self.correlation_id, self.source, operation, self.project_scope,
                             self.trigger, self.deadline, self.guardian_epoch, state, time.time()) for state in states])
            db.execute('DELETE FROM action_history WHERE sequence <= (SELECT max(sequence)-10000 FROM action_history)')
        self.state = states[-1]

    def finish(self, result):
        outcome = classify_result(result)
        if outcome.detail.startswith('refused:'):
            self.record(State.BLOCKED)
        elif outcome.status in ('needs_confirmation', 'waiting_approval', 'waiting_for_approval',
                                'waiting_confirmation', 'confirmation_required'):
            self.record(State.WAITING)
        elif outcome.status in ('cancelled', 'interrupted', 'stopped'):
            self.record(State.CANCELLED)
        elif outcome.completed:
            self.record(State.VERIFYING, State.SUCCEEDED)
        elif outcome.status in PENDING:
            if outcome.status in ('verifying', 'validating'):
                self.record(State.VERIFYING)
        elif outcome.status in ('failed', 'error', 'partial', 'timed_out'):
            self.record(State.FAILED)
        else:
            self.record(State.BLOCKED)

    @contextmanager
    def bind(self):
        token = _current.set(self)
        try:
            yield self
        except asyncio.CancelledError:
            self.record(State.CANCELLED)
            raise
        except PermissionError:
            self.record(State.BLOCKED)
            raise
        except Exception:
            self.record(State.FAILED)
            raise
        finally:
            _current.reset(token)


def history(correlation_id=None, *, limit=100):
    if not 1 <= limit <= 1000:
        raise ValueError('limit must be 1..1000')
    query = 'SELECT * FROM action_history'
    params = []
    if correlation_id is not None:
        query += ' WHERE correlation_id=?'
        params.append(correlation_id)
    with closing(store()._connect()) as db:
        rows = db.execute(query + ' ORDER BY sequence DESC LIMIT ?', (*params, limit)).fetchall()
    return [dict(row) for row in reversed(rows)]
