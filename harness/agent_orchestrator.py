"""Supervise local agent CLIs without invoking a shell."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import time
import uuid
from datetime import datetime
from pathlib import Path

from harness.executables import installed_executables, installed_path
from harness.harness2_adapter import Harness2Adapter
from harness.personas import (
    AGENT_FALLBACK_CANDIDATES,
    PERSONAS,
    get_fallback_candidates,
)
from harness.specialist_registry import (
    BoundedTask,
    SpecialistRegistry,
    SpecialistRole,
    get_specialist_registry,
)
from harness.state_graph import EdgeAction, TeamStateGraph
from kernel.secret_env import sanitized_subprocess_env

AGENTS = ('codex', 'claude', 'opencode', 'gemini', 'hermes', 'omp', 'pi', 'crush', 'antigravity', 'api_agent')
TERMINAL = frozenset({'completed', 'failed', 'cancelled', 'timed_out'})

FAILOVER_PATTERNS_QUOTA = (
    re.compile(r"\busage\s+limit\b", re.IGNORECASE),
    re.compile(r"\brate[\s_-]*limit", re.IGNORECASE),
    re.compile(
        r"(?:\b(?:http(?:/[\d.]+)?|status(?:\s+code)?|code|error)\b[^\n\r\d]{0,12}\b429\b"
        r"|\b429\s*[:\-]?\s*(?:too\s+many\s+requests|rate[\s_-]*limit|quota|resource_?exhausted))",
        re.IGNORECASE,
    ),
    re.compile(r"\btoo\s+many\s+requests\b", re.IGNORECASE),
)

FAILOVER_PATTERNS_CONNECTION = (
    re.compile(r"\bconnection\s+refused\b", re.IGNORECASE),
    re.compile(r"\bconnect\s+timeout\b", re.IGNORECASE),
    re.compile(r"\bnetwork\s+unreachable\b", re.IGNORECASE),
    re.compile(r"\btls|ssl\b.*\bfailed\b", re.IGNORECASE),
)


def detect_failover_reason(output: str, exit_code: int | None = None) -> str | None:
    """Detect if an agent output/error indicates quota exhaustion or connection refusal."""
    for pattern in FAILOVER_PATTERNS_QUOTA:
        if pattern.search(output):
            return 'quota'
    for pattern in FAILOVER_PATTERNS_CONNECTION:
        if pattern.search(output):
            return 'connection'
    return None


class OrchestrationError(ValueError):
    pass


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def validate_model(model):
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise OrchestrationError('model must be a non-empty string')
    return model


def clear_task_brief(prompt):
    """Turn a voice/orchestrator payload into a concise English agent brief."""
    if not isinstance(prompt, str):
        return str(prompt)
    lines = []
    for line in prompt.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(('[', '{', '<', '{', 'http')):
            lines.append(stripped)
        if len(lines) >= 12:
            break
    return "\n".join(lines)


def command_for(agent, executable, prompt, model=None):
    validate_model(model)
    if agent == 'codex':
        cmd = [executable, 'exec', '--approval-mode', 'on-failure', '--sandbox', 'read-only']
        if model:
            cmd += ['--model', model]
        return cmd + ['--', prompt]
    if agent == 'claude':
        cmd = [executable, '--dangerously-skip-permissions']
        if model:
            cmd += ['--model', model]
        return cmd + ['-p', prompt]
    if agent == 'opencode':
        return [executable, 'run', '--', prompt]
    if agent == 'gemini':
        return [executable, '--prompt', prompt]
    if agent == 'omp':
        return [executable, 'chat', '--model', model or 'auto', '--', prompt]
    if agent == 'pi':
        return [executable, 'chat', '--', prompt]
    if agent == 'crush':
        return [executable, 'run', '--', prompt]
    if agent == 'antigravity':
        return [executable, 'chat', '--', prompt]
    if agent == 'api_agent':
        return [executable, 'run', '--', prompt]
    raise OrchestrationError(f'unknown agent: {agent}')


class AgentOrchestrator:
    def __init__(self, executables=None, command_builder=command_for):
        self.executables = (dict(executables) if executables is not None else
                            installed_executables())
        self._command_builder = command_builder
        self.jobs = {}
        self.workers = {}
        self.processes = {}
        self.events = asyncio.Queue(maxsize=100)
        self.teams = {}
        self.team_workers = {}
        self._graphs = {}
        self._specialist_registry = get_specialist_registry()
        self._closed = False
        self._stopped = False
        self._stop_task = None
        self.harness2 = Harness2Adapter()
        self._agent_health = {}
        self._secrets = [value for name, value in os.environ.items()
                         if any(word in name.upper() for word in ('API_KEY', 'TOKEN', 'PASSWORD', 'SECRET'))
                         and len(value) >= 8]
        # Persistence
        self._persist_path = Path(os.environ.get('XDG_STATE_HOME', f'{Path.home()}/.local/state')) / 'jarvis' / 'orchestrator_state.json'
        self._persist_path.parent.mkdir(parents=True, exist_ok=True)
        self._load_state()

    def _load_state(self):
        """Load orchestrator state from disk."""
        try:
            if self._persist_path.exists():
                data = json.loads(self._persist_path.read_text())
                # Restore jobs (only non-terminal states to allow resumption)
                for job_data in data.get('jobs', []):
                    if job_data.get('state') not in TERMINAL:
                        self.jobs[job_data['id']] = job_data
                # Restore teams
                for team_data in data.get('teams', []):
                    if team_data.get('state') not in TERMINAL:
                        self.teams[team_data['id']] = team_data
        except Exception:
            pass  # Start fresh if load fails

    def _save_state(self):
        """Persist orchestrator state to disk."""
        try:
            data = {
                'jobs': [job for job in self.jobs.values() if job.get('state') not in TERMINAL],
                'teams': [team for team in self.teams.values() if team.get('state') not in TERMINAL],
                'updated_at': now(),
            }
            self._persist_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        except Exception:
            pass

    def _persist_job_update(self, job_id: str):
        """Persist state when a job changes."""
        if job_id in self.jobs:
            self._save_state()

    def _persist_team_update(self, team_id: str):
        """Persist state when a team changes."""
        if team_id in self.teams:
            self._save_state()

    def is_agent_healthy(self, agent: str) -> bool:
        """Check if an agent is installed and not currently in failure cooldown."""
        if not self.executables.get(agent):
            return False
        health = self._agent_health.get(agent)
        if health and not health.get('healthy', True):
            if time.monotonic() < health.get('cooldown_until', 0):
                return False
            health['healthy'] = True
        return True

    def mark_agent_unhealthy(self, agent: str, reason: str, cooldown_seconds: float = 300.0):
        """Mark an agent unhealthy with a temporary cooldown."""
        now_mono = time.monotonic()
        self._agent_health[agent] = {
            'healthy': False,
            'reason': reason,
            'last_failure': now_mono,
            'cooldown_until': now_mono + cooldown_seconds,
        }

    def mark_agent_healthy(self, agent: str):
        """Manually restore an agent's healthy status."""
        self._agent_health.pop(agent, None)

    def select_fallback_agent(self, agent: str, attempted: set[str],
                              specified_fallbacks: list[str] | None = None) -> str | None:
        """Select next healthy available agent for failover."""
        candidates = list(specified_fallbacks) if specified_fallbacks else list(get_fallback_candidates(agent))
        for a in AGENTS:
            if a not in candidates:
                candidates.append(a)

        # 1. First pass: installed, unattempted, healthy
        for cand in candidates:
            if cand not in attempted and bool(self.executables.get(cand)) and self.is_agent_healthy(cand):
                return cand

        # 2. Second pass: installed, unattempted (even if in cooldown)
        for cand in candidates:
            if cand not in attempted and bool(self.executables.get(cand)):
                return cand

        return None

    def _response(self, summary, **data):
        return {'status': 'success', 'summary': summary, 'next_actions': [],
                'artifacts': [], **data}

    def _preflight_team(self, assignments):
        """Validate a normalized plan before it can create a team worker."""

    def _prepare_prompt(self, job, prompt):
        """Apply orchestration context before any agent frontend is launched.

        Desktop execution overrides ``_run`` and therefore cannot rely on the
        background implementation to add Harness² context.  Keep injected
        command builders byte-for-byte compatible with existing integrations.
        """
        if self._command_builder is command_for:
            prompt = clear_task_brief(prompt)
            role = job.get('role') or PERSONAS.get(job.get('agent'), {}).get('role')
            return self.harness2.prepare_prompt(
                prompt, agent=job['agent'], workspace=job['workspace'], role=role)
        return prompt

    def discover(self):
        return self._response('Installed agent commands discovered; authentication is not verified.',
            agents=[{'name': name, 'available': bool(self.executables.get(name)),
                     'executable': self.executables.get(name), **PERSONAS[name]} for name in AGENTS],
            harness2=self.harness2.status(), unsupported_agents=[])

    def discover_specialists(self):
        """Return registered specialist roles and their capabilities."""
        registry = self._specialist_registry
        specialists = []
        for reg in registry.list_specialists():
            specialists.append({
                'role': reg.role.value,
                'name': reg.name,
                'description': reg.description,
                'executor': reg.executor,
                'model_budget': reg.model_budget,
                'max_parallel': reg.max_parallel,
                'requires_approval': reg.requires_approval,
                'capabilities': [
                    {
                        'name': cap.name,
                        'description': cap.description,
                        'tool_name': cap.tool_name,
                        'parameters_json_schema': cap.parameters_json_schema,
                        'resource_budget': cap.resource_budget,
                        'model_preference': cap.model_preference,
                    }
                    for cap in reg.capabilities
                ]
            })
        return self._response('Specialist roles available for delegation.', specialists=specialists)

    def delegate_to_specialist(self, role: str, capability: str, arguments: dict, workspace: str,
                                timeout_seconds: int = 300, model: str | None = None, checkpoint_id: str | None = None) -> dict:
        """Delegate a bounded task to a specialist role.

        Args:
            role: Specialist role (perception, knowledge_retrieval, services_processes, packages, files_storage, networking, desktop_control)
            capability: Capability name (must match a registered capability tool_name)
            arguments: Arguments for the capability
            workspace: Absolute directory path for task execution
            timeout_seconds: Task timeout (10-7200)
            model: Optional model override
            checkpoint_id: Optional checkpoint identifier for resumability
        """
        from harness.specialist_registry import BoundedTask, SpecialistRole
        validate_model(model)
        if self._closed:
            raise OrchestrationError('orchestrator has stopped; restart JARVIS')
        if self._stopped:
            raise OrchestrationError('agent work is stopped; resume JARVIS before delegating')

        try:
            specialist_role = SpecialistRole(role)
        except ValueError:
            raise OrchestrationError(f'Unknown specialist role: {role}. Use discover_specialists() to list available roles.')

        if capability not in [cap.tool_name for cap in self._specialist_registry.get_capabilities(SpecialistRole(role))]:
            raise OrchestrationError(f'Capability {capability} not found in role {role}')

        if not isinstance(workspace, str) or not Path(workspace).expanduser().is_absolute():
            raise OrchestrationError('workspace must be an absolute directory path')
        try:
            root = Path(workspace).expanduser().resolve(strict=True)
        except (OSError, ValueError):
            raise OrchestrationError('workspace does not exist') from None
        if not root.is_dir() or root == Path('/'):
            raise OrchestrationError('workspace must be a specific existing directory')

        # Check if specialist requires approval
        specialist = self._specialist_registry.get_specialist(SpecialistRole(role))
        if specialist and specialist.requires_approval:
            raise OrchestrationError(f'Specialist {role} requires approval via confirm_system_action; cannot delegate directly')

        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 10 <= timeout_seconds <= 7200:
            raise OrchestrationError('timeout must be from 10 to 7200 seconds')

        active = [job for job in self.jobs.values() if job['state'] not in TERMINAL]
        if len(active) >= 4:
            raise OrchestrationError('four agents are already active; wait or cancel a job')

        if len(self.jobs) >= 50:
            oldest = next(key for key, job in self.jobs.items() if job['state'] in TERMINAL)
            del self.jobs[oldest]

        job_id = uuid.uuid4().hex[:12]
        job = {
            'id': job_id,
            'agent': specialist.executor,
            'initial_agent': specialist.executor,
            'model': model,
            'role': f'specialist:{role}',
            'workspace': str(root),
            'state': 'queued',
            'task_summary': f'Specialist {role} / {capability}',
            'created_at': now(), 'updated_at': now(), 'exit_code': None,
            'output': '', 'output_truncated': False, 'cancel_requested': False,
            'auto_failover': True,
            'fallback_agents': None,
            'failover_history': [],
            'auto_healed': False,
            'specialist_role': role,
            'specialist_capability': capability,
            'specialist_arguments': arguments,
            'checkpoint_id': checkpoint_id,
        }
        self.jobs[job_id] = job
        self._persist_job_update(job_id)
        self.workers[job_id] = asyncio.create_task(self._run_specialist(job_id, timeout_seconds))
        self.workers[job_id].add_done_callback(lambda done, key=job_id: self.workers.pop(key, None))
        return self.status(job_id)

    async def _run_specialist(self, job_id: str, timeout_seconds: int):
        """Execute a specialist task with acceptance validation and checkpointing."""
        job = self.jobs[job_id]
        role = job['specialist_role']
        capability = job['specialist_capability']
        arguments = job['specialist_arguments']
        checkpoint_id = job.get('checkpoint_id')
        checkpoint_path = Path(job['workspace']) / '.jarvis_checkpoints' / f'{checkpoint_id}.json' if checkpoint_id else None

        # Load checkpoint if exists
        checkpoint_data = {}
        if checkpoint_path and checkpoint_path.exists():
            try:
                import json
                checkpoint_data = json.loads(checkpoint_path.read_text())
                job['checkpoint_data'] = checkpoint_data
                job['state'] = 'resumed'
            except Exception:
                pass

        attempted_agents: set[str] = set()
        original_prompt = f"Execute {capability} for specialist {role}"

        async def save_checkpoint(state: str, output: str | None = None, result: dict | None = None):
            """Persist task checkpoint to disk."""
            if not checkpoint_path:
                return
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                'task_id': checkpoint_id,
                'role': role,
                'capability': capability,
                'arguments': arguments,
                'state': state,
                'output': output or job.get('output', ''),
                'result': result,
                'checkpoint_data': job.get('checkpoint_data', {}),
                'attempted_agents': list(attempted_agents),
                'updated_at': now(),
            }
            try:
                checkpoint_path.write_text(json.dumps(data, ensure_ascii=False))
            except Exception:
                pass

        import json
        attempted_agents = set()
        original_prompt = f"Execute {capability} for specialist {role}"

        try:
            while True:
                current_agent = job['agent']
                attempted_agents.add(current_agent)
                process = None
                readers = []
                try:
                    if job['cancel_requested']:
                        job['state'] = 'cancelled'
                        await save_checkpoint('cancelled')
                        return
                    # Build specialist execution command
                    # Determine model based on specialist capability preference
                    specialist_reg = self._specialist_registry.get_specialist(SpecialistRole(role))
                    task_model = job.get('model')
                    if specialist_reg:
                        cap = next((c for c in specialist_reg.capabilities if c.tool_name == job['specialist_capability']), None)
                        if cap and cap.model_preference:
                            if cap.model_preference == 'small':
                                task_model = task_model or 'codex-mini'
                            elif cap.model_preference == 'strong':
                                task_model = task_model or 'claude-opus'
                            # 'auto' uses whatever model was passed or default
                    # Build specialist execution command
                    current_prompt = self._prepare_prompt(job, f"Execute {job['specialist_capability']} for {job['specialist_role']} specialist with arguments: {job['specialist_arguments']}")
                    arguments = (job['agent'], self.executables[job['agent']], current_prompt)
                    command = (command_for(*arguments, model=task_model)
                               if self._command_builder is command_for else self._command_builder(*arguments))
                    process = await asyncio.create_subprocess_exec(
                        *command,
                        cwd=job['workspace'], stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                        start_new_session=True, env=sanitized_subprocess_env(PATH=installed_path()))
                    self.processes[job_id] = process
                    job['state'] = 'running'
                    await save_checkpoint('running')
                    if job['cancel_requested']:
                        await self._stop_process(process)
                    readers = [asyncio.create_task(self._read(job, stream))
                               for stream in (process.stdout, process.stderr)]
                    try:
                        await asyncio.wait_for(process.wait(), timeout_seconds)
                        await asyncio.wait_for(asyncio.gather(*readers), 3)
                        if job['cancel_requested']:
                            job['state'] = 'cancelled'
                            await save_checkpoint('cancelled')
                            break
                        if process.returncode == 0:
                            # Validate acceptance predicate for specialist capability
                            specialist_reg = self._specialist_registry.get_specialist(SpecialistRole(role))
                            if specialist_reg:
                                cap = next((c for c in specialist_reg.capabilities if c.tool_name == job['specialist_capability']), None)
                                if cap and cap.acceptance_predicate:
                                    # Read output and validate
                                    accepted = await cap.acceptance_predicate({'output': job['output']})
                                    if not accepted:
                                        job['state'] = 'rejected'
                                        job['updated_at'] = now()
                                        await save_checkpoint('rejected', result={'rejected': True})
                                        break
                            job['state'] = 'completed'
                            await save_checkpoint('completed', result={'output': job['output']})
                            if len(attempted_agents) > 1:
                                job['auto_healed'] = True
                            break
                        else:
                            reason = detect_failover_reason(job['output'], process.returncode)
                            if reason and job.get('auto_failover', True) and not job['cancel_requested']:
                                fallback = self.select_fallback_agent(
                                    current_agent,
                                    attempted=attempted_agents,
                                    specified_fallbacks=job.get('fallback_agents'),
                                )
                                if fallback:
                                    self.mark_agent_unhealthy(current_agent, reason=reason)
                                    job['failover_history'].append({
                                        'agent': current_agent,
                                        'exit_code': process.returncode,
                                        'reason': reason,
                                        'timestamp': now(),
                                    })
                                    msg = (
                                        f"\n[Auto-Healing] Agent '{current_agent}' failed ({reason}). "
                                        f"Attempting failover to healthy agent '{fallback}'...\n"
                                    )
                                    self._append(job, msg)
                                    job['agent'] = fallback
                                    await self._stop_process(process)
                                    self.processes.pop(job_id, None)
                                    await save_checkpoint('failover', result={'fallback': fallback})
                                    continue
                            job['state'] = 'cancelled' if job['cancel_requested'] else 'failed'
                            await save_checkpoint(job['state'])
                            break
                    except TimeoutError:
                        job['state'] = 'timed_out'
                        await save_checkpoint('timed_out')
                        break
                    except asyncio.CancelledError:
                        job['state'] = 'cancelled'
                        await save_checkpoint('cancelled')
                        break
                    except Exception as e:
                        job['state'] = 'failed'
                        self._append(job, f"\n[Error] {e}\n")
                        await save_checkpoint('failed', result={'error': str(e)})
                        break
                    finally:
                        for r in readers:
                            if not r.done():
                                r.cancel()
                        await asyncio.gather(*readers, return_exceptions=True)
                        self.processes.pop(job_id, None)
                        self._append(job, f"\n[State] {job['state']}\n")
                except Exception:
                    break
        finally:
            self.processes.pop(job_id, None)
            self._append(job, f"\n[State] {job['state']}\n")
            await save_checkpoint(job['state'])
            if self.events.full():
                self.events.get_nowait()
            self.events.put_nowait({'kind': 'specialist', 'id': job_id, 'state': job['state'],
                                   'workspace': job['workspace'], 'role': job.get('specialist_role'),
                                   'capability': job.get('specialist_capability')})

    def delegate(self, agent, prompt, workspace, timeout_seconds=900, model=None, role=None, task_type=None,
                 fallback_agents=None, auto_failover=True, **extra):
        validate_model(model)
        if self._closed:
            raise OrchestrationError('orchestrator has stopped; restart JARVIS')
        if self._stopped:
            raise OrchestrationError('agent work is stopped; resume JARVIS before delegating')
        if agent not in AGENTS or not self.executables.get(agent):
            raise OrchestrationError('agent is unavailable; use list_system_agents')
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 20000:
            raise OrchestrationError('task prompt must be 1 to 20000 characters')
        if not isinstance(workspace, str) or not Path(workspace).expanduser().is_absolute():
            raise OrchestrationError('workspace must be an absolute directory path')
        try:
            root = Path(workspace).expanduser().resolve(strict=True)
        except (OSError, ValueError):
            raise OrchestrationError('workspace does not exist') from None
        if not root.is_dir() or root == Path('/'):
            raise OrchestrationError('workspace must be a specific existing directory')
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 10 <= timeout_seconds <= 7200:
            raise OrchestrationError('timeout must be from 10 to 7200 seconds')
        active = [job for job in self.jobs.values() if job['state'] not in TERMINAL]
        if len(active) >= 4:
            raise OrchestrationError('four agents are already active; wait or cancel a job')
        for job in active:
            other = Path(job['workspace'])
            if root == other or root in other.parents or other in root.parents:
                raise OrchestrationError(f'workspace is reserved by job {job["id"]}; wait or use a separate checkout')
        for team in self.teams.values():
            if team['state'] != 'cleanup_failed':
                continue
            other = Path(team['workspace'])
            if root == other or root in other.parents or other in root.parents:
                raise OrchestrationError(
                    f'workspace is reserved by team {team["id"]}; terminal cleanup is unconfirmed')
        if len(self.jobs) >= 50:
            oldest = next(key for key, job in self.jobs.items() if job['state'] in TERMINAL)
            del self.jobs[oldest]
        job_id = uuid.uuid4().hex[:12]
        job_role = role or task_type or PERSONAS.get(agent, {}).get('role')
        job = {'id': job_id, 'agent': agent, 'initial_agent': agent, 'model': model, 'role': job_role, 'workspace': str(root), 'state': 'queued',
               'task_summary': prompt.strip()[:200],
               'created_at': now(), 'updated_at': now(), 'exit_code': None,
               'output': '', 'output_truncated': False, 'cancel_requested': False,
               'auto_failover': auto_failover,
               'fallback_agents': list(fallback_agents) if fallback_agents else None,
               'failover_history': [],
               'auto_healed': False}
        self.jobs[job_id] = job
        self._persist_job_update(job_id)
        self.workers[job_id] = asyncio.create_task(self._run(job_id, prompt, timeout_seconds))
        self.workers[job_id].add_done_callback(lambda done, key=job_id: self.workers.pop(key, None))
        return self.status(job_id)

    def _append(self, job, text):
        for secret in self._secrets:
            text = text.replace(secret, '[redacted]')
        combined = job['output'] + text
        if len(combined) > 64000:
            job['output_truncated'] = True
        job['output'] = combined[-64000:]
        job['updated_at'] = now()

    async def _read(self, job, stream):
        import codecs
        decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        while chunk := await stream.read(4096):
            self._append(job, decoder.decode(chunk))
        self._append(job, decoder.decode(b'', final=True))

    async def _stop_process(self, process):
        if process is None:
            return
        # Signal the group even if its leader has exited but left helpers alive.
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), 2)
        except TimeoutError:
            pass
        # The leader can exit while a helper ignores TERM and still holds pipes.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()

    async def _run(self, job_id, prompt, timeout_seconds):
        job = self.jobs[job_id]
        attempted_agents = set()
        original_prompt = prompt

        try:
            while True:
                current_agent = job['agent']
                attempted_agents.add(current_agent)
                process = None
                readers = []
                try:
                    if job['cancel_requested']:
                        job['state'] = 'cancelled'
                        return
                    # Preserve injected builders used by tests and integrations; the
                    # production command path receives the Harness² context.
                    current_prompt = self._prepare_prompt(job, original_prompt)
                    arguments = (current_agent, self.executables[current_agent], current_prompt)
                    # Existing injected builders use the original three-argument contract.
                    command = (command_for(*arguments, model=job.get('model'))
                               if self._command_builder is command_for else self._command_builder(*arguments))
                    process = await asyncio.create_subprocess_exec(
                        *command,
                        cwd=job['workspace'], stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                        start_new_session=True, env=sanitized_subprocess_env(PATH=installed_path()))
                    self.processes[job_id] = process
                    job['state'] = 'running'
                    if job['cancel_requested']:
                        await self._stop_process(process)
                    readers = [asyncio.create_task(self._read(job, stream))
                               for stream in (process.stdout, process.stderr)]
                    try:
                        await asyncio.wait_for(process.wait(), timeout_seconds)
                        await asyncio.wait_for(asyncio.gather(*readers), 3)
                        if job['cancel_requested']:
                            job['state'] = 'cancelled'
                            break
                        if process.returncode == 0:
                            job['state'] = 'completed'
                            if len(attempted_agents) > 1:
                                job['auto_healed'] = True
                            break
                        else:
                            reason = detect_failover_reason(job['output'], process.returncode)
                            if reason and job.get('auto_failover', True) and not job['cancel_requested']:
                                fallback = self.select_fallback_agent(
                                    current_agent,
                                    attempted=attempted_agents,
                                    specified_fallbacks=job.get('fallback_agents'),
                                )
                                if fallback:
                                    self.mark_agent_unhealthy(current_agent, reason=reason)
                                    job['failover_history'].append({
                                        'agent': current_agent,
                                        'exit_code': process.returncode,
                                        'reason': reason,
                                        'timestamp': now(),
                                    })
                                    msg = (
                                        f"\n[Auto-Healing] Agent '{current_agent}' failed ({reason}). "
                                        f"Attempting failover to healthy agent '{fallback}'...\n"
                                    )
                                    self._append(job, msg)
                                    job['agent'] = fallback
                                    job['role'] = PERSONAS.get(fallback, {}).get('role', job.get('role'))
                                    await self._stop_process(process)
                                    self.processes.pop(job_id, None)
                                    continue
                            job['state'] = 'cancelled' if job['cancel_requested'] else 'failed'
                            break
                    except TimeoutError:
                        job['state'] = 'timed_out'
                        break
                    except asyncio.CancelledError:
                        job['state'] = 'cancelled'
                        break
                    except Exception as e:
                        job['state'] = 'failed'
                        self._append(job, f"\n[Error] {e}\n")
                        break
                    finally:
                        for r in readers:
                            if not r.done():
                                r.cancel()
                        await asyncio.gather(*readers, return_exceptions=True)
                        self.processes.pop(job_id, None)
                        self._append(job, f"\n[State] {job['state']}\n")
                except Exception:
                    break
        finally:
            self.processes.pop(job_id, None)
            self._append(job, f"\n[State] {job['state']}\n")
            if self.events.full():
                self.events.get_nowait()
            self.events.put_nowait({'kind': 'job', 'id': job_id, 'state': job['state'],
                                   'workspace': job['workspace']})

    def _delegate_team_assignment(self, assignment, prompt, workspace, timeout_seconds):
        return self.delegate(assignment['agent'], prompt, workspace, timeout_seconds,
                             model=assignment.get('model'))

    def status(self, job_id):
        job = self.jobs.get(job_id)
        if job is None:
            raise OrchestrationError('agent job not found; use list_agent_jobs')
        return self._response(f'Agent job is {job["state"]}.', job={**job})

    def list_jobs(self):
        return self._response(f'{len(self.jobs)} jobs registered.',
            jobs=[self.status(jid)['job'] for jid in self.jobs])

    async def cancel(self, job_id):
        if job_id not in self.jobs:
            raise OrchestrationError('agent job not found; use list_agent_jobs')
        job = self.jobs[job_id]
        if job['state'] not in TERMINAL:
            job['cancel_requested'] = True
            # Wait for spawn to resolve rather than cancelling during process creation.
            await self._stop_process(self.processes.get(job_id))
            worker = self.workers.get(job_id)
            if worker:
                await worker
        return self.status(job_id)

    async def start_team(self, assignments, workspace, timeout_seconds=3600, model=None, strategy='sequential'):
        """Start a multi-agent team with a normalized plan."""
        validate_model(model)
        if self._closed:
            raise OrchestrationError('orchestrator has stopped; restart JARVIS')
        if self._stopped:
            raise OrchestrationError('agent work is stopped; resume JARVIS before delegating')
        if not isinstance(assignments, list) or not 2 <= len(assignments) <= 8:
            raise OrchestrationError('team must have 2 to 8 assignments')
        if not isinstance(workspace, str) or not Path(workspace).expanduser().is_absolute():
            raise OrchestrationError('workspace must be an absolute directory path')
        try:
            root = Path(workspace).expanduser().resolve(strict=True)
        except (OSError, ValueError):
            raise OrchestrationError('workspace does not exist') from None
        if not root.is_dir() or root == Path('/'):
            raise OrchestrationError('workspace must be a specific existing directory')
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 10 <= timeout_seconds <= 7200:
            raise OrchestrationError('timeout must be from 10 to 7200 seconds')
        if strategy not in ('sequential', 'parallel'):
            raise OrchestrationError("strategy must be 'sequential' or 'parallel'")

        # Normalize assignments
        norm = []
        for i, a in enumerate(assignments):
            if not isinstance(a, dict):
                raise OrchestrationError('each assignment must be an object')
            agent = a.get('agent')
            if agent not in AGENTS or not self.executables.get(agent):
                raise OrchestrationError(f'assignment {i}: agent unavailable')
            prompt = a.get('prompt', '')
            if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 20000:
                raise OrchestrationError(f'assignment {i}: prompt must be 1 to 20000 characters')
            role = a.get('role') or PERSONAS.get(agent, {}).get('role')
            task_type = a.get('task_type')
            fallback_agents = a.get('fallback_agents')
            if fallback_agents is not None and not isinstance(fallback_agents, list):
                raise OrchestrationError('fallback_agents must be a list')
            assignment_timeout = a.get('timeout_seconds', timeout_seconds // len(assignments))
            if isinstance(assignment_timeout, bool) or not isinstance(assignment_timeout, int) or not 10 <= assignment_timeout <= 7200:
                raise OrchestrationError('assignment timeout must be from 10 to 7200 seconds')
            norm.append({'agent': agent, 'prompt': prompt.strip(), 'role': role, 'task_type': task_type,
                         'fallback_agents': fallback_agents, 'timeout_seconds': assignment_timeout,
                         'model': a.get('model', model)})

        team_id = uuid.uuid4().hex[:12]
        team = {'id': team_id, 'workspace': str(root), 'state': 'running', 'strategy': strategy,
                'assignments': norm, 'current_index': 0, 'jobs': [],
                'created_at': now(), 'updated_at': now(), 'cancel_requested': False}
        self.teams[team_id] = team
        self._persist_team_update(team_id)
        self.team_workers[team_id] = asyncio.create_task(self._run_team(team_id, timeout_seconds))
        self.team_workers[team_id].add_done_callback(lambda done, key=team_id: self.team_workers.pop(key, None))
        return self.team_status(team_id)

    async def _run_team(self, team_id, timeout_seconds):
        team = self.teams[team_id]
        strategy = team['strategy']
        if strategy == 'parallel':
            for idx, assignment in enumerate(team['assignments']):
                job_result = self._delegate_team_assignment(assignment, assignment['prompt'],
                                                             team['workspace'], assignment['timeout_seconds'])
                team['jobs'].append(job_result['job']['id'])
            team['current_index'] = len(team['assignments'])
        else:
            # Sequential: wait for each assignment to complete before starting the next
            while team['current_index'] < len(team['assignments']):
                if team['cancel_requested']:
                    team['state'] = 'cancelled'
                    break
                assignment = team['assignments'][team['current_index']]
                job_result = self._delegate_team_assignment(assignment, assignment['prompt'],
                                                             team['workspace'], assignment['timeout_seconds'])
                job_id = job_result['job']['id']
                team['jobs'].append(job_id)
                # Wait for this job to complete
                while self.jobs[job_id]['state'] not in TERMINAL:
                    await asyncio.sleep(0.5)
                    if team['cancel_requested']:
                        team['state'] = 'cancelled'
                        break
                if team['cancel_requested']:
                    team['state'] = 'cancelled'
                    break
                team['current_index'] += 1
                team['updated_at'] = now()
                self._persist_team_update(team_id)
        if team['cancel_requested']:
            team['state'] = 'cancelled'
        else:
            team['state'] = 'completed'
        team['updated_at'] = now()
        if self.events.full():
            self.events.get_nowait()
        self.events.put_nowait({'kind': 'team', 'id': team_id, 'state': team['state'],
                               'workspace': team['workspace']})

    def _delegate_team_assignment(self, assignment, prompt, workspace, timeout_seconds):
        return self.delegate(assignment['agent'], prompt, workspace, timeout_seconds,
                             model=assignment.get('model'))

    def team_status(self, team_id):
        team = self.teams.get(team_id)
        if team is None:
            raise OrchestrationError('agent team not found')
        return self._response(f'Agent team is {team["state"]}.', team={**team},
                              artifacts=[team_id, team['workspace']])

    async def cancel_team(self, team_id):
        if team_id not in self.teams:
            raise OrchestrationError('agent team not found')
        team = self.teams[team_id]
        worker = self.team_workers.get(team_id)
        if team['state'] in TERMINAL and (worker is None or worker.done()):
            return self.team_status(team_id)
        team['cancel_requested'] = True
        for job_id in team['jobs']:
            if self.jobs[job_id]['state'] not in TERMINAL:
                await self.cancel(job_id)
        if worker and not worker.done():
            if team['state'] not in TERMINAL:
                worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        team['state'] = 'cancelled'
        team['updated_at'] = now()
        return self.team_status(team_id)

    def stop_admission(self):
        """Latch stop intent before yielding to persistence or cancellation."""
        self._stopped = True
        for team in self.teams.values():
            if team['state'] not in TERMINAL:
                team['cancel_requested'] = True
        for job in self.jobs.values():
            if job['state'] not in TERMINAL:
                job['cancel_requested'] = True

    def resume(self):
        if self._stop_task is not None and not self._stop_task.done():
            raise OrchestrationError('agent work is still stopping; wait before resuming')
        self._stopped = False

    async def stop_all(self):
        self.stop_admission()
        if self._stop_task is None or self._stop_task.done():
            self._stop_task = asyncio.create_task(self._cancel_all())
            self._stop_task.add_done_callback(
                lambda done: None if done.cancelled() else done.exception())
        # A cancelled voice tool must not abandon the stop operation.
        await asyncio.shield(self._stop_task)

    async def _cancel_all(self):
        for team_id in list(self.team_workers):
            await self.cancel_team(team_id)
        await asyncio.gather(*(self.cancel(key) for key in list(self.workers)))

    async def cancel(self, job_id):
        if job_id not in self.jobs:
            raise OrchestrationError('agent job not found; use list_agent_jobs')
        job = self.jobs[job_id]
        if job['state'] not in TERMINAL:
            job['cancel_requested'] = True
            # Wait for spawn to resolve rather than cancelling during process creation.
            await self._stop_process(self.processes.get(job_id))
            worker = self.workers.get(job_id)
            if worker:
                await worker
        return self.status(job_id)

    async def close(self):
        self._closed = True
        await self.stop_all()