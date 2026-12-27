"""Local stdio bridge: Hermes coordinates Jarvis workers, never another Hermes.

CLI children belong to this server and are cancelled on disconnect. A private
SQLite ledger preserves request identities and results; uncertain work is never
replayed. Jarvis's native task tools retain their independent systemd workers.
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
import uuid
from pathlib import Path

from control.config import load as load_control_config
from control.tasks import ACTIVE
from control.tasks import SCHEMAS as TASK_SCHEMAS
from control.tasks import TaskManager, active_parent
from harness.agent_orchestrator import AGENTS, TERMINAL, AgentOrchestrator
from harness.executables import installed_executables, installed_path
from harness.task_names import task_name
from harness.tool_tiers import routed_arguments_match
from kernel.proactive.verification import capture_workspace, verify_workspace_changes
from kernel.secret_env import sanitized_subprocess_env
from learning.bundles import private_directory
from learning.evidence import sanitize

WORKERS = tuple(agent for agent in AGENTS if agent != 'hermes')
PARENT_KEYS = "json_extract(data, '$.parent_task_id'), json_extract(data, '$.owner_generation')"
NATIVE_KEY = "json_extract(data, '$.native_task_id')"


def child_jobs(db, parent, generation):
    rows = db.execute(f'SELECT data FROM jobs WHERE ({PARENT_KEYS}) = (?, ?)', (parent, generation))
    return [json.loads(row[0]) for row in rows]


def project_native(job, result):
    state = result['status']
    attempt = result.get('attempt', 1)
    previous = job.get('native_attempt', 1)
    if attempt < previous or (attempt == previous and result.get('updated_at', 0) < job.get('native_updated_at', 0)):
        return
    if attempt > previous:
        job.pop('cancel_requested', None)
    job['native_updated_at'] = result.get('updated_at', 0)
    job.update(state='failed' if state == 'blocked' else state, native_state=state,
               native_task_id=result['id'], native_attempt=attempt, execution='native_task',
               output=sanitize(str(result.get('result') or result.get('summary') or ''))['data'],
               summary=result.get('summary', 'Native Jarvis task state recorded.'))


def schema(name, description, properties=None, required=()):
    return {'name': name, 'description': description, 'inputSchema': {
        'type': 'object', 'properties': properties or {}, 'required': list(required),
        'additionalProperties': False}}


STRING = {'type': 'string'}
TOOLS = [
    schema('jarvis_capabilities', 'Discover connected workers and orchestration ownership; does not start work.'),
    schema('jarvis_delegate', 'Delegate bounded user-authorized work to a named installed agent. '
           'Reuse request_key on retries. Parent assignments get distinct snapshot workspaces for parallel workers; '
           'review and consolidate their artifacts explicitly. Otherwise use fresh scratch. '
           'A specified workspace must be within the configured project roots. '
           'Returns queued, not success. Inspect jarvis_job_status before concluding the goal. '
           'Agent instructions are guidance, not OS confinement. Never use for unrelated tasks.',
           {'agent': {'type': 'string', 'enum': list(WORKERS)}, 'prompt': STRING,
            'request_key': STRING, 'workspace': STRING,
            'parent_task_id': STRING, 'owner_generation': {'type': 'integer', 'minimum': 1},
            'timeout_seconds': {'type': 'integer', 'minimum': 10, 'maximum': 1800}},
           ('agent', 'prompt', 'request_key')),
    schema('jarvis_job_status', 'Read an owned worker result and independent workspace checks. '
           'Exit code zero does not prove task fulfillment.', {'job_id': STRING}, ('job_id',)),
    schema('jarvis_job_wait', 'Wait up to 20 seconds for an owned worker. Returns its actual state; '
           'running means work is unfinished. Use instead of rapid polling.',
           {'job_id': STRING, 'timeout_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 20}}, ('job_id',)),
    schema('jarvis_job_list', 'List this bridge\'s worker jobs; never starts or replays work.'),
    schema('jarvis_job_cancel', 'Cancel an owned worker only on user request; does not undo changes.',
           {'job_id': STRING}, ('job_id',)),
] + [{**item, 'name': 'jarvis_' + item['name'], 'inputSchema': item['input_schema']}
     for item in TASK_SCHEMAS]
for item in TOOLS:
    item.pop('input_schema', None)
    if item['name'] == 'jarvis_task_submit':
        item['inputSchema']['properties'].update(parent_task_id=STRING, owner_generation={'type':'integer', 'minimum':1})
BY_NAME = {item['name']: item for item in TOOLS}


class OrchestratorMCP:
    def __init__(self, state_dir, workspace_roots=(), *, orchestrator=None, tasks=None):
        self.root = private_directory(state_dir)
        self.roots = [Path(path).expanduser().resolve(strict=True) for path in workspace_roots]
        self.orchestrator = orchestrator or AgentOrchestrator(executables=installed_executables())
        self.orchestrator.executables.pop('hermes', None)  # no coordinator recursion
        self.tasks = tasks
        self.watchers = set()
        self.native_watchers = {}
        self.lock = os.open(self.root / 'owner.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.lock)
            raise ValueError('Another Jarvis orchestration bridge owns this state') from None
        db_path = self.root / 'delegations.sqlite3'
        if db_path.is_symlink():
            os.close(self.lock)
            raise ValueError('Delegation ledger must not be a symlink')
        self.db = sqlite3.connect(db_path)
        db_path.chmod(0o600)
        self.db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, request_key TEXT UNIQUE, fingerprint TEXT, data TEXT)')
        self.db.execute(f'CREATE INDEX IF NOT EXISTS job_parent ON jobs({PARENT_KEYS})')
        self.db.execute(f'CREATE INDEX IF NOT EXISTS native_job ON jobs({NATIVE_KEY})')
        for row in self.db.execute("SELECT id,data FROM jobs WHERE json_extract(data, '$.state') "
                                   "NOT IN ('completed','failed','cancelled','timed_out','rejected') "
                                   "OR json_extract(data, '$.native_request_key') IS NOT NULL").fetchall():
            job = json.loads(row[1])
            if (job.get('native_task_id') or job.get('native_request_key')) and self.tasks is not None:
                self._ensure_watcher(job['id'])
                continue
            if job['state'] not in TERMINAL | {'interrupted'}:
                job.update(state='interrupted', execution='unknown', reconciliation_required=True,
                           summary='Bridge restarted; inspect prior effects. Work was not replayed.')
                self._save(job)
        self.db.commit()

    def _save(self, job):
        self.db.execute('UPDATE jobs SET data=? WHERE id=?', (json.dumps(job), job['id']))
        self.db.commit()

    def _get(self, job_id):
        row = self.db.execute('SELECT data FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row:
            raise ValueError('Unknown bridge-owned job')
        return json.loads(row[0])

    def _list(self):
        return [json.loads(row[0]) for row in self.db.execute('SELECT data FROM jobs ORDER BY rowid DESC LIMIT 200')]

    def _parent(self, identity, generation):
        from harness.task_agents import JOB_ID
        if not isinstance(identity, str) or not JOB_ID.fullmatch(identity):
            raise ValueError('Invalid parent goal')
        path = self.root.parent / '.jarvis-learning/task-agents' / (identity + '.json')
        return active_parent(path, generation)

    def _ensure_watcher(self, identity):
        if identity in self.native_watchers and not self.native_watchers[identity].done():
            return
        watcher = asyncio.create_task(self._watch_native(identity))
        self.watchers.add(watcher)
        self.native_watchers[identity] = watcher
        watcher.add_done_callback(self.watchers.discard)
        def discard(done):
            if self.native_watchers.get(identity) is done:
                del self.native_watchers[identity]
        watcher.add_done_callback(discard)

    def _record_native(self, identity, result):
        job = self._get(identity)  # Preserve cancellation requests received during the await.
        if isinstance(self.tasks, TaskManager):
            job['native_root'] = str(self.tasks.store.root)
        project_native(job, result)
        self._save(job)
        return job

    async def _current_job(self, job):
        if job.get('native_task_id') and self.tasks is not None:
            result = await asyncio.to_thread(self.tasks.status, job['native_task_id'])
            job = self._record_native(job['id'], result)
            if job['state'] not in TERMINAL | {'interrupted'}:
                self._ensure_watcher(job['id'])
        return job

    async def _watch_native(self, identity):
        while True:
            job = self._get(identity)
            if not job.get('native_task_id'):
                try:
                    def lookup(job=job):
                        with self.tasks.store.connect() as db:
                            row = db.execute('SELECT data FROM tasks WHERE request_key=?', (job['native_request_key'],)).fetchone()
                            return json.loads(row[0]) if row else None
                    saved = await asyncio.to_thread(lookup)
                except (OSError, ValueError, sqlite3.Error, AttributeError):
                    saved = None
                job = self._get(identity)
                if not saved:
                    job.update(state='interrupted', execution='unknown', summary='Native admission requires inspection; it was not resubmitted.')
                    self._save(job)
                    return
                job['native_task_id'] = saved['id']
                self._save(job)
            result = await asyncio.to_thread(self.tasks.status, job['native_task_id'])
            job = self._record_native(identity, result)
            if job.get('cancel_requested') and job['state'] not in TERMINAL | {'interrupted'}:
                options = {'expected_attempt': job['native_attempt']} if isinstance(self.tasks, TaskManager) else {}
                result = await asyncio.to_thread(self.tasks.cancel, job['native_task_id'], **options)
                job = self._record_native(identity, result)
            if job['state'] in TERMINAL | {'interrupted'}:
                return
            await asyncio.sleep(2)

    async def _workspace(self, job_id, requested):
        if requested:
            root = Path(requested).expanduser().resolve(strict=True)
            owned = (root.is_relative_to(self.root / 'workspaces') and
                     any(job.get('workspace') == str(root) for job in self._list()))
            allowed_project = any(root == allowed or root.is_relative_to(allowed) for allowed in self.roots)
            if not root.is_dir() or not (owned or allowed_project):
                raise ValueError('Workspace is outside configured project roots')
            if '.git' in root.parts or (root.is_relative_to(self.root) and not owned):
                raise ValueError('Workspace cannot be bridge or Git metadata')
            return root
        root = private_directory(self.root / 'workspaces' / job_id)
        process = await asyncio.create_subprocess_exec('/usr/bin/git', '-c', 'core.hooksPath=/dev/null',
            'init', '--quiet', str(root), env=sanitized_subprocess_env(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null'),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await asyncio.wait_for(process.wait(), 10)
        if process.returncode:
            raise ValueError('Worker workspace could not be initialized')
        return root

    async def delegate(self, agent, prompt, request_key, workspace='', timeout_seconds=600,
                       parent_task_id=None, owner_generation=None):
        if agent not in WORKERS or not self.orchestrator.executables.get(agent):
            raise ValueError('Named agent is not installed; no substitute was started')
        if not 1 <= len(request_key) <= 128 or not 1 <= len(prompt.strip()) <= 16000:
            raise ValueError('Use a request key of 1-128 characters and prompt of 1-16000 characters')
        prompt = sanitize(prompt)['data']
        parent_workspace = None
        if parent_task_id:
            parent = self._parent(parent_task_id, owner_generation)
            if not workspace:
                workspace = parent.get('workspace') or ''
                if not workspace:
                    raise ValueError('Parent workspace is not ready')
            if Path(workspace).expanduser().resolve() == Path(parent.get('workspace') or '/').resolve():
                parent_workspace = workspace
        elif owner_generation is not None:
            raise ValueError('An ownership generation requires a parent goal')
        identity = [agent, prompt, workspace, timeout_seconds]
        if parent_task_id is not None:
            identity += [parent_task_id, owner_generation]
        fingerprint = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        old = self.db.execute('SELECT fingerprint,data FROM jobs WHERE request_key=?', (request_key,)).fetchone()
        if old:
            if old[0] != fingerprint:
                raise ValueError('request_key belongs to a different task')
            return json.loads(old[1])
        history = self._list()
        if sum(job['state'] not in TERMINAL | {'interrupted'} for job in history) >= 2:
            raise ValueError('Two external workers are active; wait or inspect their state')
        if any(job.get('execution') == 'unknown' for job in history):
            raise ValueError('Prior execution is unknown; inspect the ledger and worker effects before more work')
        if len(history) >= 200:
            raise ValueError('Bridge history is full; archive reviewed records before more work')
        job = {'id': uuid.uuid4().hex, 'name': task_name(prompt), 'agent': agent, 'coordinator_owner': 'hermes',
               'assignment_hash': hashlib.sha256(json.dumps([agent, prompt]).encode()).hexdigest(),
               'parent_task_id': parent_task_id, 'owner_generation': owner_generation,
               'state': 'queued', 'execution': 'not_started', 'verified': False,
               'summary': 'Worker queued; no result yet.'}
        self.db.execute('INSERT INTO jobs VALUES(?,?,?,?)', (job['id'], request_key, fingerprint, json.dumps(job)))
        self.db.commit()  # record identity before any external launch
        try:
            if parent_workspace:
                from harness.goal_workspaces import project_workspace
                target = self.root / 'workspaces' / job['id'] / 'worktree'
                def snapshot():
                    fd = os.open(self.root / 'workspace-snapshots.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX)
                        return project_workspace(target, parent_workspace, parent.get('input_paths', []))[0]
                    finally:
                        os.close(fd)
                root = Path(await asyncio.to_thread(snapshot))
                job['workspace_source'] = str(parent_workspace)
            else:
                root = await self._workspace(job['id'], workspace)
            baseline = await capture_workspace(root)
            if baseline['status'] != 'passed':
                raise ValueError('Workspace baseline unavailable; no worker submitted')
            brief = (prompt + '\n\nOrchestration context: Hermes is the main orchestrator for Jarvis OS. '
                     'Complete only this assignment; report evidence and limitations. '
                     'Do not invoke Hermes or recursively delegate this assignment. '
                     'Do not change global agent settings or permissions. '
                     'Use a clear name describing this assignment in progress reports; '
                     'keep session IDs and task IDs internal unless requested.')
            job.update(execution='submitting', workspace=str(root))
            self._save(job)
            fd = None
            try:
                if parent_task_id:
                    fd = os.open(self.root.parent / '.jarvis-learning/task-agents/admission.lock',
                                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                    fcntl.flock(fd, fcntl.LOCK_EX)
                    self._parent(parent_task_id, owner_generation)
                result = self.orchestrator.delegate(agent, brief, str(root), timeout_seconds)
                worker_id = result['job']['id']
                job.update(worker_id=worker_id, state='running', execution='running')
                self._save(job)
            finally:
                if fd is not None:
                    os.close(fd)
            watcher = asyncio.create_task(self._watch(job['id'], worker_id, baseline))
            self.watchers.add(watcher)
            watcher.add_done_callback(self.watchers.discard)
        except Exception as error:  # noqa: BLE001 - admit no untracked worker after an unexpected failure.
            job.update(state='failed', summary=str(error)[:300])
            self._save(job)
        return job

    async def _watch(self, identity, worker_id, baseline):
        try:
            worker = self.orchestrator.workers.get(worker_id)
            if worker:
                await asyncio.shield(worker)
            result = self.orchestrator.status(worker_id)['job']
            evidence = await verify_workspace_changes(result['workspace'], baseline)
            job = self._get(identity)
            uncertain = evidence.get('status') == 'unverified' or result['state'] != 'completed'
            state = ('interrupted' if evidence.get('status') == 'unverified' and result['state'] == 'completed'
                     else 'failed' if evidence.get('status') == 'failed' and result['state'] == 'completed'
                     else result['state'])
            job.update(state=state, execution='unknown' if uncertain else 'response_received',
                       reconciliation_required=uncertain, exit_code=result['exit_code'],
                       output=sanitize(result['output'])['data'],
                       output_truncated=result['output_truncated'], verification=evidence,
                       summary='Worker outcome or independent verification is inconclusive; inspect possible effects before retrying.'
                       if uncertain else
                       'Worker returned; inspect output and verification scope. Functional success is not established.')
            if result.get('auto_healed'):
                job['auto_healed'] = True
            if result.get('initial_agent') and result.get('agent') != result.get('initial_agent'):
                job['effective_agent'] = result['agent']
            if result.get('failover_history'):
                job['failover_history'] = result['failover_history']
            self._save(job)
        except Exception as error:  # noqa: BLE001 - record unknown worker outcomes rather than replay.
            job = self._get(identity)
            job.update(state='interrupted', execution='unknown', reconciliation_required=True,
                       summary='Result could not be recorded: ' + type(error).__name__)
            self._save(job)

    async def call(self, name, args):
        spec = BY_NAME.get(name)
        if not spec or not routed_arguments_match(args, spec['inputSchema']):
            raise ValueError('Unknown tool or invalid arguments')
        if name == 'jarvis_capabilities':
            readiness_path = Path(__file__).resolve().parents[1] / 'docs/research/hermes-orchestrator/worker-readiness-2026-11-01.json'
            try:
                readiness = json.loads(readiness_path.read_text()).get('workers', [])
            except (OSError, ValueError):
                readiness = []
            return {'main_orchestrator': 'hermes', 'primary_orchestrators': ['hermes', 'jarvis'],
                    'last_bounded_live_checks': readiness,
                    'availability_scope': 'Installed executable presence; provider login and execution must be checked separately.',
                    'workers': [{'name': agent, 'available': bool(self.orchestrator.executables.get(agent))} for agent in WORKERS],
                    'cli_worker_lifetime': 'owned by this MCP server; disconnect cancels active CLI jobs',
                    'recovery': 'ledger retained; uncertain jobs never replayed',
                    'native_tasks': self.tasks.providers() if self.tasks else {}}
        if name == 'jarvis_delegate':
            return await self.delegate(**args)
        if name == 'jarvis_job_list':
            jobs = [await self._current_job(job) for job in self._list()]
            return {'jobs': [{k: v for k, v in job.items() if k not in {'output', 'verification'}} for job in jobs]}
        if name == 'jarvis_job_status':
            return await self._current_job(self._get(args['job_id']))
        if name == 'jarvis_job_wait':
            job = await self._current_job(self._get(args['job_id']))
            deadline = asyncio.get_running_loop().time() + args.get('timeout_seconds', 20)
            while job['state'] not in TERMINAL | {'interrupted'} and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.2)
                job = self._get(job['id'])
            return job
        if name == 'jarvis_job_cancel':
            job = self._get(args['job_id'])
            if job.get('native_task_id') and self.tasks is not None:
                result = await asyncio.to_thread(self.tasks.cancel, job['native_task_id'])
                return self._record_native(job['id'], result)
            if job.get('worker_id') in self.orchestrator.jobs:
                await self.orchestrator.cancel(job['worker_id'])
                # Yield for this job's result watcher, never wait for unrelated jobs.
                for _ in range(100):
                    if self._get(job['id'])['state'] in TERMINAL | {'interrupted'}:
                        break
                    await asyncio.sleep(0.05)
            return self._get(job['id'])
        if name.startswith('jarvis_task_') and self.tasks:
            method = name.removeprefix('jarvis_task_')
            if method not in {'submit', 'list', 'status', 'read', 'cancel', 'resume'}:
                raise ValueError('Unknown native task operation')
            if method == 'submit' and args.get('parent_task_id'):
                args = dict(args)
                parent = args.pop('parent_task_id')
                generation = args.pop('owner_generation', None)
                self._parent(parent, generation)
                fingerprint = hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
                key = 'native:' + parent + ':' + args['request_key']
                existing = self.db.execute('SELECT fingerprint,data FROM jobs WHERE request_key=?', (key,)).fetchone()
                if existing and existing[0] != fingerprint:
                    raise ValueError('Request key belongs to a different native task')
                args['request_key'] = key
                if existing:
                    saved = json.loads(existing[1])
                    if saved.get('native_task_id'):
                        return await asyncio.to_thread(self.tasks.status, saved['native_task_id'])
                    return saved  # uncertain admission is inspected, never replayed
                else:
                    job = {'id': uuid.uuid4().hex, 'name': task_name(args['goal']),
                           'agent': 'jarvis', 'parent_task_id': parent, 'owner_generation': generation,
                           'native_request_key': key, 'coordinator_owner': 'hermes',
                           'state': 'queued', 'execution':'admitting', 'verified':False}
                    if isinstance(self.tasks, TaskManager):
                        job['native_root'] = str(self.tasks.store.root)
                        args['owner'] = (str(self.root.parent / '.jarvis-learning/task-agents' / (parent + '.json')), generation)
                    fd = os.open(self.root.parent / '.jarvis-learning/task-agents/admission.lock',
                                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX)
                        self._parent(parent, generation)
                        self.db.execute('INSERT INTO jobs VALUES(?,?,?,?)', (job['id'],key,fingerprint,json.dumps(job)))
                        self.db.commit()
                    finally:
                        os.close(fd)
                    try:
                        result = await asyncio.to_thread(self.tasks.submit, **args)
                        self._record_native(job['id'], result)
                    finally:
                        # Also inspect a TaskManager receipt if its launch reply was lost.
                        self._ensure_watcher(job['id'])
                return result
            if method in {'resume', 'status', 'cancel'}:
                row = self.db.execute(f'SELECT data FROM jobs WHERE {NATIVE_KEY}=?', (args['task_id'],)).fetchone()
                if row:
                    job = json.loads(row[0])
                    if method == 'resume':
                        self._parent(job['parent_task_id'], job['owner_generation'])
                    try:
                        result = await asyncio.to_thread(getattr(self.tasks, method), **args)
                        self._record_native(job['id'], result)
                        return result
                    finally:
                        self._ensure_watcher(job['id'])
            return await asyncio.to_thread(getattr(self.tasks, method), **args)
        raise ValueError('Native Jarvis task service is unavailable')

    async def handle(self, request):
        identity = request.get('id')
        method = request.get('method')
        if identity is None:
            return None
        try:
            if method == 'initialize':
                result = {'protocolVersion': '2025-06-18', 'capabilities': {'tools': {}},
                          'serverInfo': {'name': 'jarvis-orchestrator', 'version': '1.0.0'}}
            elif method == 'ping':
                result = {}
            elif method == 'tools/list':
                result = {'tools': TOOLS}
            elif method == 'tools/call':
                params = request.get('params') or {}
                try:
                    value = await self.call(params.get('name'), params.get('arguments', {}))
                    result = {'content': [{'type': 'text', 'text': json.dumps(value)}], 'isError': False}
                except (ValueError, OSError, RuntimeError) as error:
                    result = {'content': [{'type': 'text', 'text': sanitize(str(error))['data'][:1000]}], 'isError': True}
            else:
                return {'jsonrpc': '2.0', 'id': identity, 'error': {'code': -32601, 'message': 'Method not found'}}
            return {'jsonrpc': '2.0', 'id': identity, 'result': result}
        except Exception:  # noqa: BLE001 - hide internal details at the JSON-RPC boundary.
            return {'jsonrpc': '2.0', 'id': identity, 'error': {'code': -32603, 'message': 'Bridge operation failed'}}

    async def close(self):
        await self.orchestrator.close()
        # Native task units outlive MCP; only their receipt watchers stop here.
        for watcher in list(self.native_watchers.values()):
            watcher.cancel()
        if self.watchers:
            await asyncio.gather(*list(self.watchers), return_exceptions=True)
        self.db.close()
        os.close(self.lock)

    async def control(self, reader, writer):
        try:
            raw = await asyncio.wait_for(reader.readline(), 5)
            if len(raw) > 4096:
                raise ValueError('Control request is too large')
            request = json.loads(raw)
            if request.get('operation') != 'cancel_parent':
                raise ValueError('Unsupported control operation')
            parent, generation = request.get('parent_task_id'), request.get('owner_generation')
            from harness.task_agents import JOB_ID
            if not isinstance(parent, str) or not JOB_ID.fullmatch(parent) or type(generation) is not int:
                raise ValueError('Invalid parent identity')
            matching = child_jobs(self.db, parent, generation)
            acknowledged = bool(matching)
            for job in matching:
                try:
                    if job.get('native_task_id'):
                        if self.tasks is None:
                            acknowledged = False
                            continue
                        result = await asyncio.to_thread(self.tasks.cancel, job['native_task_id'])
                        self._record_native(job['id'], result)
                        if result['status'] in ACTIVE:
                            acknowledged = False
                    elif job.get('worker_id') in self.orchestrator.jobs:
                        worker = job['worker_id']
                        await self.orchestrator.cancel(worker)
                        if self.orchestrator.jobs[worker]['state'] not in TERMINAL:
                            acknowledged = False
                            continue
                        # Only wait for this stopped worker's result projection.
                        for _ in range(100):
                            if self._get(job['id'])['state'] in TERMINAL | {'interrupted'}:
                                break
                            await asyncio.sleep(.05)
                    elif job.get('native_request_key') or job['state'] not in TERMINAL:
                        latest = self._get(job['id'])
                        latest['cancel_requested'] = True
                        self._save(latest)
                        acknowledged = False
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, sqlite3.Error):
                    acknowledged = False
            # A CLI resume can supersede a stop while we are waiting for another worker.
            for job in matching:
                if job.get('native_task_id') and self.tasks is not None:
                    status = await asyncio.to_thread(self.tasks.status, job['native_task_id'])
                    self._record_native(job['id'], status)
                    if status['status'] in ACTIVE:
                        self._ensure_watcher(job['id'])
                        acknowledged = False
            final = child_jobs(self.db, parent, generation)
            acknowledged = (acknowledged and {j['id'] for j in final} == {j['id'] for j in matching}
                            and all(j['state'] in TERMINAL for j in final))
            result = {'acknowledged': acknowledged, 'matched_workers': len(matching)}
        except (OSError, ValueError, RuntimeError, TimeoutError, subprocess.SubprocessError, sqlite3.Error):
            result = {'acknowledged': False}
        try:
            writer.write(json.dumps(result).encode() + b'\n')
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


async def serve(args):
    # Services do not inherit the interactive shell's mise PATH. Use installed
    # binaries directly; wrappers which run `mise use -g` can change global state.
    os.environ['PATH'] = installed_path()
    config = load_control_config()
    if args.task_root:
        config.tasks_root = args.task_root
    bridge = OrchestratorMCP(args.state_dir, args.workspace_root, tasks=TaskManager(config))
    socket = bridge.root / 'control.sock'
    if socket.exists() or socket.is_symlink():
        info = socket.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('Unsafe orchestration control path')
        socket.unlink()
    server = await asyncio.start_unix_server(bridge.control, path=socket, limit=4096)
    socket.chmod(0o600)
    try:
        while True:
            raw = await asyncio.to_thread(sys.stdin.buffer.readline, 65537)
            if not raw:
                break
            if len(raw) > 65536:
                break
            try:
                request = json.loads(raw)
                if not isinstance(request, dict):
                    raise TypeError('Request must be an object')
                response = await bridge.handle(request)
            except (ValueError, UnicodeError):
                response = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Invalid JSON request'}}
            if response is not None:
                print(json.dumps(response), flush=True)
    finally:
        server.close()
        await server.wait_closed()
        socket.unlink(missing_ok=True)
        await bridge.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', required=True)
    parser.add_argument('--workspace-root', action='append', default=[])
    parser.add_argument('--task-root', default='')
    args = parser.parse_args()
    asyncio.run(serve(args))


if __name__ == '__main__':
    main()
