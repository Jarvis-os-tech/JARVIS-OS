"""In-process, bounded multi-step jobs for approved desktop skills."""
from __future__ import annotations

import asyncio
import copy
import time
import uuid
from datetime import datetime

from contracts.phase1_contracts import admit_task_plan, decode_plan, read_only_step
from control.execution_policy import requires_confirmation
from control.nlu import task_allows_awareness
from control.outcomes import classify_result

FILE_TASK_TOOLS = frozenset({
    'make_directory', 'write_file', 'append_file', 'edit_file',
    'copy_path', 'move_path', 'trash_path',
})
TASK_CONTROL_TOOLS = frozenset({'start_task', 'task_status', 'list_tasks', 'cancel_task'})
MAX_STEPS = 30
MAX_JOBS = 20
MAX_EVENTS = 32


class TaskPlanError(ValueError):
    """A task request is invalid or cannot be completed."""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _contract_deadline(contract: dict) -> float:
    deadline = contract['task']['deadline']
    for section, field in (('observations', 'expiry'), ('claims', 'expiry'), ('intents', 'expires_at')):
        for record in contract.get(section, ()):
            if record.get(field) is not None:
                deadline = min(deadline, record[field])
    return deadline


def _contract_time_left(job: dict) -> float:
    return min(job['contract_deadline'] - time.time(), job['budget_deadline'] - time.monotonic())


class TaskRunner:
    def __init__(self, execute, validate, *, scope="user"):
        self._execute = execute
        self._validate = validate
        self._scope = scope
        self._jobs: dict[str, dict] = {}
        self._workers: dict[str, asyncio.Task] = {}
        self._cancel_requested: set[str] = set()
        self.events: asyncio.Queue[dict] = asyncio.Queue(maxsize=MAX_EVENTS)

    def start(self, description: str, plan_json: str) -> dict:
        if not isinstance(description, str) or not 1 <= len(description.strip()) <= 200:
            raise TaskPlanError('task description must be 1 to 200 characters')
        if not isinstance(plan_json, str) or len(plan_json) > 30000:
            raise TaskPlanError('task plan is too large')
        try:
            plan = decode_plan(plan_json)
        except ValueError:
            raise TaskPlanError('task plan must be a JSON array or validated contract envelope') from None
        contract = None
        if isinstance(plan, dict):
            try:
                contract = admit_task_plan(plan, expected_scope=self._scope)
            except ValueError as error:
                raise TaskPlanError(str(error)) from None
            budget_deadline = time.monotonic() + contract['task']['budgets']['time_seconds']
            plan = contract['steps']
        if not isinstance(plan, list) or not 1 <= len(plan) <= MAX_STEPS:
            raise TaskPlanError(f'task plan must have 1 to {MAX_STEPS} steps')
        steps = []
        for index, step in enumerate(plan, start=1):
            if not isinstance(step, dict) or set(step) != {'tool', 'args'}:
                raise TaskPlanError(f'step {index} must contain tool and args')
            tool, args = step['tool'], step['args']
            if not isinstance(tool, str):
                raise TaskPlanError(f'step {index} uses an unavailable tool or invalid arguments')
            required_paths = {
                'make_directory': ('path',),
                'write_file': ('path',),
                'append_file': ('path',),
                'edit_file': ('path',),
                'copy_path': ('source', 'destination'),
                'move_path': ('source', 'destination'),
                'trash_path': ('path',),
            }.get(tool, ())
            if (tool in TASK_CONTROL_TOOLS
                    or not isinstance(args, dict)
                    or any(not isinstance(args.get(key), str) or not args[key].strip()
                           for key in required_paths)
                    or requires_confirmation(tool, args)
                    or not task_allows_awareness(tool, args)
                    or not self._validate(tool, args)):
                raise TaskPlanError(f'step {index} uses an unavailable tool or invalid arguments')
            steps.append({'tool': tool, 'args': copy.deepcopy(args), 'status': 'pending'})
        if len(self._jobs) >= MAX_JOBS:
            finished = next((key for key, job in self._jobs.items()
                             if job['status'] in ('completed', 'failed', 'cancelled')), None)
            if finished is None:
                raise TaskPlanError('too many active or retained tasks')
            del self._jobs[finished]
        task_id = uuid.uuid4().hex[:12]
        job = {'id': task_id, 'description': description.strip(), 'status': 'queued',
               'created_at': _now(), 'updated_at': _now(), 'completed_steps': 0,
               'total_steps': len(steps), 'steps': steps}
        if contract is not None:
            job['contract_deadline'] = _contract_deadline(contract)
            job['budget_deadline'] = budget_deadline
        self._jobs[task_id] = job
        worker = asyncio.create_task(self._run(task_id))
        self._workers[task_id] = worker
        worker.add_done_callback(lambda done: self._workers.pop(task_id, None))
        return self.status(task_id)

    async def _run(self, task_id: str) -> None:
        job = self._jobs[task_id]
        job['status'] = 'running'
        job['updated_at'] = _now()
        try:
            for step in job['steps']:
                if task_id in self._cancel_requested:
                    job['status'] = 'cancelled'
                    break
                step['status'] = 'running'
                job['updated_at'] = _now()
                try:
                    if not task_allows_awareness(step['tool'], step['args']):
                        raise TaskPlanError('Workspace contents cannot be read by background tasks')
                    if (requires_confirmation(step['tool'], step['args'])
                            or not self._validate(step['tool'], step['args'])):
                        raise TaskPlanError('Task step is no longer permitted')
                    if 'contract_deadline' in job:
                        if not read_only_step(step['tool'], step['args']):
                            raise TaskPlanError('Contract step is no longer permitted')
                        remaining = _contract_time_left(job)
                        if remaining <= 0:
                            raise TaskPlanError('Contract task expired')
                        async with asyncio.timeout(remaining) as timer:
                            result = await self._execute(step['tool'], step['args'])
                        # A read may suppress cancellation or block the loop past its deadline.
                        if timer.expired() or _contract_time_left(job) <= 0:
                            raise TaskPlanError('Contract task expired')
                    else:
                        result = await self._execute(step['tool'], step['args'])
                    outcome = classify_result(result)
                    if not outcome.completed:
                        step['result'] = result
                        raise TaskPlanError(outcome.detail or 'Action is incomplete; inspect the result before retrying')
                    if step['tool'] in FILE_TASK_TOOLS:
                        await self._verify_step_ground_truth(step['tool'], step['args'])
                    if task_id in self._cancel_requested:
                        step['status'] = 'completed'
                        step['result'] = result
                        job['completed_steps'] += 1
                        job['status'] = 'cancelled'
                        break
                except Exception as error:  # noqa: BLE001 - every registered tool failure must fail the task.
                    step['status'] = 'failed'
                    step['error'] = str(error)[:300]
                    job['status'] = 'failed'
                    break
                step['status'] = 'completed'
                step['result'] = result
                job['completed_steps'] += 1
                job['updated_at'] = _now()
            else:
                job['status'] = 'completed'
        except asyncio.CancelledError:
            job['status'] = 'cancelled'
            raise
        finally:
            job['updated_at'] = _now()
            self._cancel_requested.discard(task_id)
            event = {
                'kind': 'task',
                'id': job['id'],
                'description': job['description'],
                'status': job['status'],
                'completed_steps': job['completed_steps'],
                'total_steps': job['total_steps'],
                'updated_at': job['updated_at'],
            }
            if job['status'] == 'failed':
                failed_step = next((s for s in job['steps'] if s.get('status') == 'failed'), None)
                if failed_step and failed_step.get('error'):
                    event['error'] = failed_step['error']
            if self.events.full():
                self.events.get_nowait()
            self.events.put_nowait(event)

    async def _verify_step_ground_truth(self, tool: str, args: dict) -> None:
        """Deterministically verify physical ground truth on disk after step execution."""
        def _verify_disk():
            from filesystem.filesystem import path_for
            if tool in ('write_file', 'append_file', 'edit_file'):
                raw_path = args.get('path', '')
                if raw_path:
                    path = path_for(raw_path)
                    # Empty content is valid for writes, appends, and edits.
                    if not path.is_file():
                        raise TaskPlanError(f'Ground-truth verification failed: file {raw_path} not found')
            elif tool == 'make_directory':
                raw_path = args.get('path', '')
                if raw_path:
                    path = path_for(raw_path)
                    if not path.is_dir():
                        raise TaskPlanError(f'Ground-truth verification failed: directory {raw_path} does not exist')
            elif tool == 'copy_path':
                raw_dst = args.get('destination', '')
                if raw_dst:
                    dst = path_for(raw_dst)
                    if not dst.exists() and not dst.is_symlink():
                        raise TaskPlanError(f'Ground-truth verification failed: copy destination {raw_dst} does not exist')
            elif tool == 'move_path':
                raw_dst = args.get('destination', '')
                if raw_dst:
                    dst = path_for(raw_dst)
                    if not dst.exists() and not dst.is_symlink():
                        raise TaskPlanError(f'Ground-truth verification failed: move destination {raw_dst} does not exist')
            elif tool == 'trash_path':
                raw_path = args.get('path', '')
                if raw_path:
                    path = path_for(raw_path)
                    if path.exists() or path.is_symlink():
                        raise TaskPlanError(f'Ground-truth verification failed: path {raw_path} still exists after trash')

        await asyncio.to_thread(_verify_disk)

    async def close(self) -> None:
        """Cancel all active task workers and wait for them to finish."""
        workers = list(self._workers.values())
        for worker in workers:
            if not worker.done():
                worker.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)
        self._workers.clear()

    def status(self, task_id: str) -> dict:
        job = self._jobs.get(task_id)
        if job is None:
            raise TaskPlanError('task not found')
        return {'id': job['id'], 'description': job['description'], 'status': job['status'],
                'created_at': job['created_at'], 'updated_at': job['updated_at'],
                'completed_steps': job['completed_steps'], 'total_steps': job['total_steps'],
                'steps': [{**{key: value for key, value in step.items() if key not in {'args', 'result'}},
                           'target': {key: value for key, value in step['args'].items()
                                      if key in ('path', 'source', 'destination', 'overwrite')}}
                          for step in job['steps']]}

    def list_tasks(self) -> dict:
        return {'tasks': [self.status(task_id) for task_id in self._jobs]}

    def cancel(self, task_id: str) -> dict:
        job = self._jobs.get(task_id)
        if job is None:
            raise TaskPlanError('task not found')
        if job['status'] in ('queued', 'running'):
            self._cancel_requested.add(task_id)
            job['cancel_requested'] = True
        result = self.status(task_id)
        result['cancel_requested'] = task_id in self._cancel_requested
        return result
