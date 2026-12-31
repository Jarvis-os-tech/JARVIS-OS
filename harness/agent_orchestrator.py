"""Supervise local agent CLIs without invoking a shell."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import time
import uuid
from datetime import datetime
from pathlib import Path

from harness.executables import installed_executables, installed_path
from harness.harness2_adapter import Harness2Adapter
from harness.personas import (
    PERSONAS,
    get_fallback_candidates,
)
from harness.specialist_registry import (
    SpecialistRole,
    get_specialist_registry,
)
from harness.state_graph import EdgeAction, TeamStateGraph
from kernel.secret_env import sanitized_subprocess_env

AGENTS = ('codex', 'claude', 'opencode', 'gemini', 'hermes', 'omp', 'pi', 'crush', 'antigravity', 'api_agent')
TERMINAL = frozenset({'completed', 'failed', 'cancelled', 'timed_out', 'rejected'})

FAILOVER_PATTERNS_QUOTA = (
    re.compile(r"\busage\s+limit\b", re.IGNORECASE),
    re.compile(r"\brate[\s_-]*limit", re.IGNORECASE),
    re.compile(
        r"(?:\b(?:http(?:/[\d.]+)?|status(?:\s+code)?|code|error)\b[^\n\r\d]{0,12}\b429\b"
        r"|\b429\s*[:\-]?\s*(?:too\s+many\s+requests|rate[\s_-]*limit|quota|resource_?exhausted))",
        re.IGNORECASE,
    ),
    re.compile(r"\btoo\s+many\s+requests\b", re.IGNORECASE),
    re.compile(
        r"\b(?:quota\s+exceeded|exceeded\s+your\s+(?:current\s+)?quota|insufficient_quota|out\s+of\s+quota)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bcredit\s+balance\s+is\s+too\s+low\b", re.IGNORECASE),
    re.compile(r"\bresource_?exhausted\b", re.IGNORECASE),
)

FAILOVER_PATTERNS_CONNECTION = (
    re.compile(r"\bECONNREFUSED\b", re.IGNORECASE),
    re.compile(r"\bconnection\s+refused\b", re.IGNORECASE),
    re.compile(r"\bconnecterror\b", re.IGNORECASE),
    re.compile(r"\bfailed\s+to\s+connect\b", re.IGNORECASE),
    re.compile(r"\bnetwork\s+(?:is\s+)?unreachable\b", re.IGNORECASE),
    re.compile(r"\btemporary\s+failure\s+in\s+name\s+resolution\b", re.IGNORECASE),
    re.compile(r"\bfailed\s+to\s+refresh\s+available\s+models:\s*request\s+timed\s+out\b", re.IGNORECASE),
    re.compile(r"\bsocket\s+hang\s+up\b", re.IGNORECASE),
    re.compile(r"\bconnect\s+timeout\b", re.IGNORECASE),
    re.compile(r"\btls|ssl\b.*\bfailed\b", re.IGNORECASE),
)


def detect_failover_reason(output: str, exit_code: int | None = None) -> str | None:
    """Detect if an agent output/error indicates quota exhaustion or connection refusal."""
    if not output or exit_code == 0:
        return None
    for pat in FAILOVER_PATTERNS_QUOTA:
        if pat.search(output):
            return "quota_limit"
    for pat in FAILOVER_PATTERNS_CONNECTION:
        if pat.search(output):
            return "connection_refused"
    return None


class OrchestrationError(ValueError):
    pass


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def validate_model(model):
    if model is not None and (not isinstance(model, str) or not model.strip()
                              or len(model) > 200 or model.startswith('-')
                              or any(char.isspace() or ord(char) < 32 for char in model)):
        raise OrchestrationError('model must be a nonempty model identifier of at most 200 characters')
    return model


def clear_task_brief(prompt):
    """Turn a voice/orchestrator payload into a concise English agent brief.

    Voice routing sometimes hands the supervisor a serialized envelope.  That
    envelope is useful internally, but exposing it to a worker makes the task
    look like a protocol dump.  Keep recognised context fields and render them
    as readable instructions; ordinary prompts pass through unchanged.
    """
    if not isinstance(prompt, str):
        return prompt
    text = prompt.strip()
    if not text.startswith('{'):
        return text
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return text
    if not isinstance(payload, dict):
        return text
    task = payload.get('task') or payload.get('prompt') or payload.get('goal')
    if not isinstance(task, str) or not task.strip():
        return text
    lines = ["Task", task.strip()]
    context = payload.get('context') or payload.get('background')
    if isinstance(context, str) and context.strip():
        lines.extend(["", "Context", context.strip()])
    deliverables = payload.get('deliverables') or payload.get('requirements')
    if isinstance(deliverables, list):
        items = [str(item).strip() for item in deliverables if str(item).strip()]
        if items:
            lines.extend(["", "Expected result", *[f"- {item}" for item in items]])
    constraints = payload.get('constraints')
    if isinstance(constraints, list):
        items = [str(item).strip() for item in constraints if str(item).strip()]
        if items:
            lines.extend(["", "Constraints", *[f"- {item}" for item in items]])
    return "\n".join(lines)


def command_for(agent, executable, prompt, model=None):
    validate_model(model)
    prompt = clear_task_brief(prompt)
    message = prompt
    commands = {
        'codex': [executable, 'exec', '--sandbox', 'workspace-write', message],
        'claude': [executable, '--print', '--permission-mode', 'acceptEdits',
                   '--permission-prompts', 'none', message],
        'opencode': [executable, 'run', '--standalone', message],
        'gemini': [executable, '--prompt', message,
                   '--approval-mode', 'auto_edit', '--skip-trust'],
        'antigravity': [executable, '--mode', 'accept-edits', '--sandbox',
                        '--disable-slash-commands', '--print=' + message],
        'hermes': [executable, '-z', message],
        'omp': [executable, '--print', '--approval-mode', 'write', message],
        'pi': [executable, '--print', message],
        'crush': [executable, 'run', '--quiet', message],
        'api_agent': [executable, message],
    }
    if agent not in commands:
        raise OrchestrationError(f'unknown agent: {agent}')
    command = commands[agent]
    if model:
        # Keep option values (such as Hermes -z and Gemini --prompt) intact.
        position = 2 if agent in ('codex', 'opencode', 'crush') else 1
        command[position:position] = ['--model', model]
    return command


class AgentOrchestrator:
    def __init__(self, executables=None, command_builder=command_for, persist_path=None,
                 memory_context_provider=None):
        self.executables = (dict(executables) if executables is not None else
                            installed_executables())
        self._command_builder = command_builder
        self._memory_context_provider = memory_context_provider
        self.jobs = {}
        self.workers = {}
        self.processes = {}
        self.events = asyncio.Queue(maxsize=100)
        self.teams = {}
        self.team_workers = {}
        self._graphs = {}
        self._team_deadlines = {}
        self._specialist_registry = get_specialist_registry()
        self._closed = False
        self._stopped = False
        self._stop_task = None
        self._dirty = False
        self.harness2 = Harness2Adapter()
        self._agent_health = {}
        self._secrets = [value for name, value in os.environ.items()
                         if any(word in name.upper() for word in ('API_KEY', 'TOKEN', 'PASSWORD', 'SECRET'))
                         and len(value) >= 8]
        # Persistence (disabled by default for injected test command builders unless persist_path is given)
        if persist_path is False:
            self._persist_path = None
        elif persist_path is not None:
            self._persist_path = Path(persist_path)
        elif command_builder is not command_for:
            self._persist_path = None
        else:
            state_home = os.environ.get('XDG_STATE_HOME') or f'{Path.home()}/.local/state'
            self._persist_path = Path(state_home) / 'jarvis' / 'orchestrator_state.json'
        if self._persist_path is not None:
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            self._load_state()

    def _load_state(self):
        """Load orchestrator state from disk, reaping stale interrupted jobs/teams."""
        if self._persist_path is None:
            return
        try:
            if self._persist_path.exists():
                data = json.loads(self._persist_path.read_text())
                reaped_at = now()
                # Reap non-terminal jobs from crashed sessions without mutating disk on read-only init.
                for job_data in data.get('jobs', []):
                    state = job_data.get('state')
                    if state == 'cleanup_failed':
                        self.jobs[job_data['id']] = job_data
                    elif state not in TERMINAL:
                        job_data['state'] = 'cancelled' if job_data.get('cancel_requested') else 'failed'
                        job_data['updated_at'] = reaped_at
                        job_data['reaped'] = True
                        job_data.setdefault('error', 'Reaped stale interrupted job on orchestrator reload')
                        self.jobs[job_data['id']] = job_data
                # Reap non-terminal teams (preserving cleanup_failed reservation guards).
                for team_data in data.get('teams', []):
                    state = team_data.get('state')
                    if state == 'cleanup_failed':
                        self.teams[team_data['id']] = team_data
                    elif state not in TERMINAL:
                        team_data['state'] = 'cancelled' if team_data.get('cancel_requested') else 'failed'
                        team_data['updated_at'] = reaped_at
                        team_data['reaped'] = True
                        team_data.setdefault('error', 'Reaped stale interrupted team on orchestrator reload')
                        self.teams[team_data['id']] = team_data
        except (OSError, json.JSONDecodeError, TypeError, KeyError, AttributeError) as error:
            logging.getLogger(__name__).debug("Orchestrator state is unreadable: %s", error)

    def _save_state(self):
        """Persist orchestrator state to disk."""
        if self._persist_path is None:
            return
        try:
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                'jobs': [job for job in self.jobs.values() if job.get('state') not in TERMINAL],
                'teams': [team for team in self.teams.values() if team.get('state') not in TERMINAL],
                'updated_at': now(),
            }
            self._persist_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            self._dirty = False
        except (OSError, TypeError, ValueError) as error:
            logging.getLogger(__name__).debug("Orchestrator state save failed: %s", error)

    def _persist_job_update(self, job_id: str):
        """Persist state when a job changes."""
        if job_id in self.jobs:
            self._dirty = True
            self._save_state()

    def _resolve_memory_context(self, explicit_context: str | None = None) -> str:
        if isinstance(explicit_context, str) and explicit_context.strip():
            return explicit_context.strip()[:2000]
        if callable(self._memory_context_provider):
            try:
                ctx = self._memory_context_provider()
                if isinstance(ctx, str) and ctx.strip():
                    return ctx.strip()[:2000]
            except Exception:  # noqa: BLE001
                return ''
        return ''

    def _persist_team_update(self, team_id: str):
        """Persist state when a team changes."""
        if team_id in self.teams:
            self._dirty = True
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
        from harness.specialist_registry import SpecialistRole
        validate_model(model)
        if self._closed:
            raise OrchestrationError('orchestrator has stopped; restart JARVIS')
        if self._stopped:
            raise OrchestrationError('agent work is stopped; resume JARVIS before delegating')

        try:
            SpecialistRole(role)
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
        self._check_workspace_available(root)

        if len(self.jobs) >= 50:
            oldest = next(key for key, job in self.jobs.items() if job['state'] in TERMINAL)
            del self.jobs[oldest]

        job_id = uuid.uuid4().hex[:12]
        from control.guardian import check_action
        job = {
            'guardian_epoch': check_action('delegate_agent', {}),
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
                checkpoint_data = json.loads(checkpoint_path.read_text())
                job['checkpoint_data'] = checkpoint_data
                job['state'] = 'resumed'
            except (OSError, json.JSONDecodeError, TypeError, AttributeError) as error:
                logging.getLogger(__name__).debug("Checkpoint read failed: %s", error)

        attempted_agents: set[str] = set()
        deadline = time.monotonic() + timeout_seconds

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
            except (OSError, TypeError, ValueError) as error:
                logging.getLogger(__name__).debug("Checkpoint save failed: %s", error)

        try:
            while job['state'] != 'cleanup_failed':
                current_agent = job['agent']
                attempted_agents.add(current_agent)
                process = None
                readers = []
                try:
                    if job['cancel_requested']:
                        job['state'] = 'cancelled'
                        await save_checkpoint('cancelled')
                        return
                    if time.monotonic() >= deadline:
                        job['state'] = 'timed_out'
                        await save_checkpoint('timed_out')
                        break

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
                    if time.monotonic() >= deadline:
                        job['state'] = 'timed_out'
                        break
                    if self._command_builder is command_for:
                        from control.budget import reserve
                        reserve('agent-' + current_agent, task_model)
                    process = await self._spawn_worker(job, command)
                    if job['cancel_requested']:
                        break
                    job['state'] = 'running'
                    self._persist_job_update(job_id)
                    await save_checkpoint('running')
                    attempt_output = {'text': ''}
                    readers = [asyncio.create_task(self._read(job, stream, attempt_output))
                               for stream in (process.stdout, process.stderr)]
                    try:
                        from control.guardian import interruptible
                        async with interruptible(job['guardian_epoch']):
                            await asyncio.wait_for(process.wait(), max(0, deadline - time.monotonic()))
                        await asyncio.wait_for(
                            asyncio.gather(*readers), min(3, max(0, deadline - time.monotonic())))
                        if job['cancel_requested']:
                            job['state'] = 'cancelled'
                            await save_checkpoint('cancelled')
                            break
                        if time.monotonic() >= deadline:
                            job['state'] = 'timed_out'
                            await save_checkpoint('timed_out')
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
                            reason = detect_failover_reason(attempt_output['text'], process.returncode)
                            if reason and job.get('auto_failover', True) and not job['cancel_requested']:
                                fallback = self.select_fallback_agent(
                                    current_agent,
                                    attempted=attempted_agents,
                                    specified_fallbacks=job.get('fallback_agents'),
                                )
                                if fallback:
                                    self.mark_agent_unhealthy(current_agent, reason=reason)
                                    partial_state = (job.get('output') or '')[-2000:].strip()
                                    if partial_state:
                                        job['partial_state'] = partial_state
                                    if not job.get('memory_context'):
                                        job['memory_context'] = self._resolve_memory_context()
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
                    except Exception as e:  # noqa: BLE001 - agent subprocess failures are job outcomes.
                        job['state'] = 'failed'
                        self._append(job, f"\n[Error] {e}\n")
                        await save_checkpoint('failed', result={'error': str(e)})
                        break
                except (OSError, RuntimeError, ValueError, TypeError, KeyError) as error:
                    job['state'] = 'failed'
                    self._append(job, f"\n[Error] {error}\n")
                    break
                finally:
                    await self._retire_worker(job, process, readers)
        finally:
            if job.get('cancel_requested') and job['state'] != 'cleanup_failed':
                job['state'] = 'cancelled'
            job['updated_at'] = now()
            self._append(job, f"\n[State] {job['state']}\n")
            self._persist_job_update(job_id)
            await save_checkpoint(job['state'])
            if self.events.full():
                self.events.get_nowait()
            self.events.put_nowait({'kind': 'specialist', 'id': job_id, 'state': job['state'],
                                   'workspace': job['workspace'], 'role': job.get('specialist_role'),
                                   'capability': job.get('specialist_capability')})

    def _check_workspace_available(self, root: Path, _team_id: str | None = None):
        for job in self.jobs.values():
            if job['state'] in TERMINAL:
                continue
            if _team_id and job.get('team_id') == _team_id:
                continue
            other = Path(job['workspace'])
            if root == other or root in other.parents or other in root.parents:
                raise OrchestrationError(f'workspace is reserved by job {job["id"]}; wait or use a separate checkout')
        for team in self.teams.values():
            if team['state'] in TERMINAL:
                continue
            if _team_id and team['id'] == _team_id:
                continue
            other = Path(team['workspace'])
            if root == other or root in other.parents or other in root.parents:
                if team['state'] == 'cleanup_failed':
                    raise OrchestrationError(
                        f'workspace is reserved by team {team["id"]}; terminal cleanup is unconfirmed')
                raise OrchestrationError(
                    f'workspace is reserved by team {team["id"]}; wait or use a separate checkout')

    def delegate(self, agent, prompt, workspace, timeout_seconds=900, model=None, role=None, task_type=None,
                 fallback_agents=None, auto_failover=True, _team_id=None, **extra):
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
        internal_budget = _team_id in self._team_deadlines
        if (isinstance(timeout_seconds, bool)
                or not isinstance(timeout_seconds, (int, float) if internal_budget else int)
                or not (0 < timeout_seconds <= 7200 if internal_budget else 10 <= timeout_seconds <= 7200)):
            raise OrchestrationError('timeout must be from 10 to 7200 seconds')
        active = [job for job in self.jobs.values() if job['state'] not in TERMINAL]
        if len(active) >= 4:
            raise OrchestrationError('four agents are already active; wait or cancel a job')
        self._check_workspace_available(root, _team_id=_team_id)
        if len(self.jobs) >= 50:
            oldest = next(key for key, job in self.jobs.items() if job['state'] in TERMINAL)
            del self.jobs[oldest]
        job_id = uuid.uuid4().hex[:12]
        job_role = role or task_type or PERSONAS.get(agent, {}).get('role')
        from control.guardian import check_action
        job = {'id': job_id, 'agent': agent, 'initial_agent': agent, 'model': model, 'role': job_role, 'workspace': str(root), 'state': 'queued',
               'guardian_epoch': check_action('delegate_agent', {}),
               'task_summary': prompt.strip()[:200],
               'created_at': now(), 'updated_at': now(), 'exit_code': None,
               'output': '', 'output_truncated': False, 'cancel_requested': False,
               'auto_failover': auto_failover,
               'fallback_agents': list(fallback_agents) if fallback_agents else None,
               'failover_history': [],
               'auto_healed': False}
        if _team_id:
            job['team_id'] = _team_id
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

    async def _read(self, job, stream, attempt_output=None):
        import codecs
        decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        while chunk := await stream.read(4096):
            text = decoder.decode(chunk)
            self._append(job, text)
            if attempt_output is not None:
                attempt_output['text'] = (attempt_output['text'] + text)[-64000:]
        text = decoder.decode(b'', final=True)
        self._append(job, text)
        if attempt_output is not None:
            attempt_output['text'] = (attempt_output['text'] + text)[-64000:]

    async def _spawn_worker(self, job, command):
        from control.guardian import check_action
        check_action('delegate_agent', {}, epoch=job['guardian_epoch'])
        # Cancellation may land after fork but before the child handle is returned.
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            *command, cwd=job['workspace'], stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True, env=sanitized_subprocess_env(PATH=installed_path())))
        while not spawn.done():
            try:
                await asyncio.shield(spawn)
            except asyncio.CancelledError:
                job['cancel_requested'] = True
        process = spawn.result()
        self.processes[job['id']] = process
        return process

    async def _retire_worker(self, job, process, readers):
        try:
            await self._stop_process(process)
        except asyncio.CancelledError:
            # _stop_process propagates cancellation only after confirmed retirement.
            job['cancel_requested'] = True
        except (OSError, OrchestrationError) as error:
            job['state'] = 'cleanup_failed'
            self._append(job, f'\nProcess cleanup could not be confirmed: {error}\n')
            return
        finally:
            for reader in readers:
                if not reader.done():
                    reader.cancel()
            if readers:
                await asyncio.gather(*readers, return_exceptions=True)
            if process is not None:
                job['exit_code'] = process.returncode
        self.processes.pop(job['id'], None)

    async def _stop_process(self, process):
        if process is None:
            return
        # Signal the group even if its leader has exited but left helpers alive.
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        cancelled = False
        try:
            await asyncio.wait_for(process.wait(), 2)
        except asyncio.CancelledError:
            # Cancellation shortens the grace period, never skips the hard kill.
            cancelled = True
        except TimeoutError:
            pass
        # The leader can exit while a helper ignores TERM and still holds pipes.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), 2)
        except asyncio.CancelledError:
            raise OrchestrationError('Process retirement interrupted before confirmation') from None
        except TimeoutError:
            raise OrchestrationError('Process retirement could not be confirmed') from None
        if cancelled:
            raise asyncio.CancelledError

    async def _run(self, job_id, prompt, timeout_seconds):
        job = self.jobs[job_id]
        attempted_agents = set()
        original_prompt = prompt
        deadline = min(
            time.monotonic() + timeout_seconds,
            self._team_deadlines.get(job.get('team_id'), float('inf')),
        )

        try:
            while job['state'] != 'cleanup_failed':
                current_agent = job['agent']
                attempted_agents.add(current_agent)
                process = None
                readers = []
                try:
                    if job['cancel_requested']:
                        job['state'] = 'cancelled'
                        return
                    if time.monotonic() >= deadline:
                        job['state'] = 'timed_out'
                        return
                    # Preserve injected builders used by tests and integrations; the
                    # production command path receives the Harness² context.
                    current_prompt = self._prepare_prompt(job, original_prompt)
                    arguments = (current_agent, self.executables[current_agent], current_prompt)
                    # Existing injected builders use the original three-argument contract.
                    command = (command_for(*arguments, model=job.get('model'))
                               if self._command_builder is command_for else self._command_builder(*arguments))
                    if time.monotonic() >= deadline:
                        job['state'] = 'timed_out'
                        break
                    if self._command_builder is command_for:
                        from control.budget import reserve
                        reserve('agent-' + current_agent, job.get('model'))
                    process = await self._spawn_worker(job, command)
                    if job['cancel_requested']:
                        break
                    job['state'] = 'running'
                    self._persist_job_update(job_id)
                    attempt_output = {'text': ''}
                    readers = [asyncio.create_task(self._read(job, stream, attempt_output))
                               for stream in (process.stdout, process.stderr)]
                    try:
                        from control.guardian import interruptible
                        async with interruptible(job['guardian_epoch']):
                            await asyncio.wait_for(process.wait(), max(0, deadline - time.monotonic()))
                        await asyncio.wait_for(
                            asyncio.gather(*readers), min(3, max(0, deadline - time.monotonic())))
                        if job['cancel_requested']:
                            job['state'] = 'cancelled'
                            break
                        if time.monotonic() >= deadline:
                            job['state'] = 'timed_out'
                            break
                        if process.returncode == 0:
                            job['state'] = 'completed'
                            if len(attempted_agents) > 1:
                                job['auto_healed'] = True
                            break
                        else:
                            reason = detect_failover_reason(attempt_output['text'], process.returncode)
                            if reason and job.get('auto_failover', True) and not job['cancel_requested']:
                                fallback = self.select_fallback_agent(
                                    current_agent,
                                    attempted=attempted_agents,
                                    specified_fallbacks=job.get('fallback_agents'),
                                )
                                if fallback:
                                    self.mark_agent_unhealthy(current_agent, reason=reason)
                                    partial_state = (job.get('output') or '')[-2000:].strip()
                                    if partial_state:
                                        job['partial_state'] = partial_state
                                    if not job.get('memory_context'):
                                        job['memory_context'] = self._resolve_memory_context()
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
                                    continue
                            job['state'] = 'cancelled' if job['cancel_requested'] else 'failed'
                            break
                    except TimeoutError:
                        job['state'] = 'timed_out'
                        break
                    if job['cancel_requested']:
                        job['state'] = 'cancelled'
                        break
                except asyncio.CancelledError:
                    job['state'] = 'cancelled'
                    break
                except PermissionError as error:
                    job['state'] = 'failed'
                    self._append(job, str(error))
                    break
                except Exception as error:  # noqa: BLE001 - provider failures require safe failover.
                    if job['cancel_requested']:
                        job['state'] = 'cancelled'
                        break
                    if time.monotonic() >= deadline:
                        job['state'] = 'timed_out'
                        break
                    # A started worker may already have made changes. Never replay an observation failure.
                    if process is not None:
                        job['state'] = 'failed'
                        self._append(job, f'\nWorker monitoring failed: {type(error).__name__}\n')
                        break
                    reason = detect_failover_reason(str(error)) or f"Launch error: {type(error).__name__}"
                    if job.get('auto_failover', True):
                        fallback = self.select_fallback_agent(
                            current_agent,
                            attempted=attempted_agents,
                            specified_fallbacks=job.get('fallback_agents'),
                        )
                        if fallback:
                            self.mark_agent_unhealthy(current_agent, reason=reason)
                            job['failover_history'].append({
                                'agent': current_agent,
                                'exit_code': None,
                                'reason': reason,
                                'timestamp': now(),
                            })
                            msg = (
                                f"\n[Auto-Healing] Agent '{current_agent}' launch failure ({reason}). "
                                f"Attempting failover to healthy agent '{fallback}'...\n"
                            )
                            self._append(job, msg)
                            job['agent'] = fallback
                            job['role'] = PERSONAS.get(fallback, {}).get('role', job.get('role'))
                            continue
                    job['state'] = 'failed'
                    self._append(job, f'\nLaunch failed: {type(error).__name__}: {error}\n')
                    break
                finally:
                    await self._retire_worker(job, process, readers)
        finally:
            if job.get('cancel_requested') and job['state'] != 'cleanup_failed':
                job['state'] = 'cancelled'
            job['updated_at'] = now()
            self._persist_job_update(job_id)
            if self.events.full():
                self.events.get_nowait()
            self.events.put_nowait({key: job[key] for key in ('id', 'agent', 'state', 'workspace')})
            self.harness2.record_outcome(agent=job['agent'], task=job['task_summary'],
                                         state=job['state'], output=job['output'])

    def _delegate_team_assignment(self, assignment, prompt, workspace, timeout_seconds, team_id=None):
        team = self.teams.get(team_id) if team_id else None
        mem_ctx = (team.get('memory_context') if team else '') or self._resolve_memory_context()
        effective_prompt = f"[Memory Context]\n{mem_ctx}\n\n{prompt}" if mem_ctx else prompt
        return self.delegate(assignment['agent'], effective_prompt, workspace, timeout_seconds,
                             model=assignment.get('model'), _team_id=team_id)

    def status(self, job_id, max_chars=6000):
        job = self.jobs.get(job_id)
        if job is None:
            raise OrchestrationError('agent job not found; use list_agent_jobs')
        if isinstance(max_chars, bool) or not isinstance(max_chars, int) or not 100 <= max_chars <= 20000:
            raise OrchestrationError('output limit must be from 100 to 20000 characters')
        result = {**job, 'output': job['output'][-max_chars:],
                  'output_truncated': job['output_truncated'] or len(job['output']) > max_chars}
        return self._response(f'{job["agent"]} job is {job["state"]}.', job=result,
            next_actions=(['check_agent_job', 'cancel_agent_job'] if job['state'] not in TERMINAL else []),
            artifacts=[job_id, job['workspace']])

    def list_jobs(self):
        return self._response('Agent job summaries.', jobs=[
            {key: value for key, value in job.items() if key != 'output'}
            for job in self.jobs.values()])

    def delegate_team(self, goal, assignments, workspace, timeout_seconds=900, max_retries_per_stage=0):
        """Run a bounded, model-planned team sequentially in one workspace with StateGraph tracking."""
        if self._closed:
            raise OrchestrationError('orchestrator has stopped; restart JARVIS')
        if self._stopped:
            raise OrchestrationError('agent work is stopped; resume JARVIS before delegating')
        if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 4000:
            raise OrchestrationError('team goal must be 1 to 4000 characters')
        if not isinstance(assignments, list) or not 1 <= len(assignments) <= 6:
            raise OrchestrationError('team assignments must contain 1 to 6 tasks')
        if isinstance(max_retries_per_stage, bool) or not isinstance(max_retries_per_stage, int) or not 0 <= max_retries_per_stage <= 5:
            raise OrchestrationError('max_retries_per_stage must be an integer from 0 to 5')
        if not isinstance(workspace, str) or not Path(workspace).expanduser().is_absolute():
            raise OrchestrationError('workspace must be an absolute directory path')
        try:
            root = Path(workspace).expanduser().resolve(strict=True)
        except (OSError, ValueError):
            raise OrchestrationError('workspace does not exist') from None
        if not root.is_dir() or root == Path('/'):
            raise OrchestrationError('workspace must be a specific existing directory')
        self._check_workspace_available(root)
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 10 <= timeout_seconds <= 7200:
            raise OrchestrationError('timeout must be from 10 to 7200 seconds')
        normalized = []
        for index, item in enumerate(assignments):
            if not isinstance(item, dict):
                raise OrchestrationError(f'assignment {index + 1} must be an object')
            agent = item.get('agent')
            prompt = item.get('prompt')
            validate_model(item.get('model'))
            if agent not in AGENTS or not self.executables.get(agent):
                raise OrchestrationError(f'assignment {index + 1} agent is unavailable')
            if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 20000:
                raise OrchestrationError(f'assignment {index + 1} prompt must be 1 to 20000 characters')
            normalized.append({
                'agent': agent,
                'prompt': prompt.strip(),
                'task_type': item.get('task_type', 'coding'),
                'model': item.get('model'),
                'visible': item.get('visible', True),
                'batch': item.get('batch', False),
                'yolo': item.get('yolo', False),
            })
        self._preflight_team(normalized)
        team_id = 'team-' + uuid.uuid4().hex[:10]
        state_graph = TeamStateGraph(
            team_id=team_id,
            goal=goal.strip(),
            workspace=str(root),
            total_assignments=len(normalized),
            max_retries_per_stage=max_retries_per_stage,
        )
        self._graphs[team_id] = state_graph
        team = {
            'id': team_id, 'goal': goal.strip(), 'workspace': str(root),
            'state': 'queued', 'assignments': normalized, 'current_assignment': None,
            'jobs': [], 'cancel_requested': False, 'created_at': now(), 'updated_at': now(),
            'max_retries_per_stage': max_retries_per_stage,
            'state_graph': state_graph.to_dict(),
        }
        self.teams[team_id] = team
        self._persist_team_update(team_id)
        worker = asyncio.create_task(self._run_team(team_id, timeout_seconds))
        self.team_workers[team_id] = worker
        worker.add_done_callback(lambda done, key=team_id: self.team_workers.pop(key, None))
        return self.team_status(team_id)

    async def start_team(self, assignments, workspace, timeout_seconds=3600, model=None, strategy='sequential',
                         memory_context: str | None = None):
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
        self._check_workspace_available(root)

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
            task_type = a.get('task_type') or 'coding'
            fallback_agents = a.get('fallback_agents')
            if fallback_agents is not None and not isinstance(fallback_agents, list):
                raise OrchestrationError('fallback_agents must be a list')
            assignment_timeout = a.get('timeout_seconds', timeout_seconds)
            if isinstance(assignment_timeout, bool) or not isinstance(assignment_timeout, int) or not 10 <= assignment_timeout <= 7200:
                raise OrchestrationError('assignment timeout must be from 10 to 7200 seconds')
            validate_model(a.get('model', model))
            norm.append({'agent': agent, 'prompt': prompt.strip(), 'role': role, 'task_type': task_type,
                         'fallback_agents': fallback_agents, 'timeout_seconds': assignment_timeout,
                         'model': a.get('model', model),
                         'visible': a.get('visible', False),
                         'batch': a.get('batch', False),
                         'yolo': a.get('yolo', False)})

        team_id = uuid.uuid4().hex[:12]
        state_graph = TeamStateGraph(
            team_id=team_id,
            goal='Multi-agent team',
            workspace=str(root),
            total_assignments=len(norm),
            max_retries_per_stage=0,
        )
        self._graphs[team_id] = state_graph
        team = {'id': team_id, 'goal': 'Multi-agent team', 'workspace': str(root),
                'state': 'running', 'strategy': strategy,
                'assignments': norm, 'current_index': 0, 'current_assignment': None, 'jobs': [],
                'created_at': now(), 'updated_at': now(), 'cancel_requested': False,
                'max_retries_per_stage': 0, 'state_graph': state_graph.to_dict()}
        self.teams[team_id] = team
        self._persist_team_update(team_id)
        self.team_workers[team_id] = asyncio.create_task(self._run_team(team_id, timeout_seconds))
        self.team_workers[team_id].add_done_callback(lambda done, key=team_id: self.team_workers.pop(key, None))
        return self.team_status(team_id)

    async def _cancel_team_jobs(self, team):
        """Interrupt only this team's workers, retaining reservations if cleanup stalls."""
        workers = {}
        for job_id in team['jobs']:
            job = self.jobs[job_id]
            worker = self.workers.get(job_id)
            if job['state'] not in TERMINAL or (worker is not None and not worker.done()):
                job['cancel_requested'] = True
                if worker is not None and not worker.done():
                    worker.cancel()
                    workers[worker] = job_id
        if workers:
            done, pending = await asyncio.wait(workers, timeout=6)
            for worker in done:
                job = self.jobs[workers[worker]]
                if job['state'] not in TERMINAL and job['state'] != 'cleanup_failed':
                    job['state'] = 'cancelled' if worker.cancelled() else 'cleanup_failed'
                self._persist_job_update(workers[worker])
                if not worker.cancelled():
                    worker.exception()
            for worker in pending:
                job = self.jobs[workers[worker]]
                job['state'] = 'cleanup_failed'
                self._persist_job_update(workers[worker])
        return all(self.jobs[job_id]['state'] in TERMINAL for job_id in team['jobs'])

    async def _run_team(self, team_id, timeout_seconds, *, deadline=None):
        team = self.teams[team_id]
        deadline = time.monotonic() + timeout_seconds if deadline is None else deadline
        self._team_deadlines[team_id] = deadline
        team['state'] = 'running'
        self._persist_team_update(team_id)

        if team.get('strategy') == 'parallel':
            try:
                in_flight: list[asyncio.Task] = []
                deadline_expired = False
                for assignment in team['assignments']:
                    if team['cancel_requested'] or self._closed or self._stopped:
                        break
                    while sum(1 for j in self.jobs.values() if j['state'] not in TERMINAL) >= 4:
                        active_team_tasks = [w for w in in_flight if not w.done()]
                        if not active_team_tasks:
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            deadline_expired = True
                            break
                        done, _ = await asyncio.wait(
                            active_team_tasks, timeout=remaining,
                            return_when=asyncio.FIRST_COMPLETED)
                        if not done:
                            deadline_expired = True
                            break
                        in_flight = [w for w in in_flight if not w.done()]
                    if deadline_expired:
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        deadline_expired = True
                        break
                    job_result = self._delegate_team_assignment(
                        assignment, assignment['prompt'], team['workspace'],
                        min(assignment['timeout_seconds'], remaining), team_id=team_id)
                    jid = job_result['job']['id']
                    team['jobs'].append(jid)
                    worker = self.workers.get(jid)
                    if worker is not None:
                        in_flight.append(worker)
                team['current_index'] = len(team['jobs'])
                workers = [self.workers[jid] for jid in team['jobs'] if jid in self.workers]
                if workers:
                    _, pending = await asyncio.wait(
                        workers, timeout=max(0, deadline - time.monotonic()))
                    if pending:
                        deadline_expired = True
                        await self._cancel_team_jobs(team)
                if any(self.jobs[jid]['state'] == 'cleanup_failed' for jid in team['jobs']):
                    team.update(state='cleanup_failed', failure_state='timed_out' if deadline_expired else 'failed')
                elif team['cancel_requested'] or self._closed or self._stopped:
                    team['state'] = 'cancelled'
                elif deadline_expired or time.monotonic() >= deadline or any(
                        self.jobs[jid]['state'] == 'timed_out' for jid in team['jobs']):
                    team['state'] = 'timed_out'
                elif any(self.jobs[jid]['state'] != 'completed' for jid in team['jobs']):
                    team['state'] = 'failed'
                else:
                    team['state'] = 'completed'
                self._graphs[team_id].state = team['state']
                team['state_graph'] = self._graphs[team_id].to_dict()
            except asyncio.CancelledError:
                cleaned = await self._cancel_team_jobs(team)
                team['state'] = 'cancelled' if cleaned else 'cleanup_failed'
                raise
            except Exception as error:  # noqa: BLE001 - cancel team work after any child failure.
                cleaned = await self._cancel_team_jobs(team)
                team['state'] = 'failed' if cleaned else 'cleanup_failed'
                team['error'] = str(error)[:500]
            finally:
                self._team_deadlines.pop(team_id, None)
                team['updated_at'] = now()
                self._persist_team_update(team_id)
                if self.events.full():
                    self.events.get_nowait()
                self.events.put_nowait({'kind': 'team', 'id': team_id, 'state': team['state'],
                                        'workspace': team['workspace']})
            return

        state_graph = self._graphs.get(team_id)
        if state_graph is None:
            state_graph = TeamStateGraph(
                team_id=team_id,
                goal=team.get('goal', 'Multi-agent team'),
                workspace=team['workspace'],
                total_assignments=len(team['assignments']),
                max_retries_per_stage=team.get('max_retries_per_stage', 0),
            )
            self._graphs[team_id] = state_graph
        state_graph.state = 'running'
        team['state_graph'] = state_graph.to_dict()

        try:
            index = 0
            while index < len(team['assignments']):
                if team['cancel_requested'] or self._closed or self._stopped:
                    team['state'] = 'cancelled'
                    state_graph.state = 'cancelled'
                    team['state_graph'] = state_graph.to_dict()
                    return

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    team['state'] = 'timed_out'
                    state_graph.state = 'timed_out'
                    team['state_graph'] = state_graph.to_dict()
                    return

                assignment = team['assignments'][index]
                team['current_assignment'] = index
                team['current_index'] = index
                state_graph.current_index = index

                retry_count = state_graph.retry_counts.get(index, 0)
                is_retry = retry_count > 0
                last_err = ""
                if is_retry and team['jobs']:
                    last_job_id = team['jobs'][-1]
                    if last_job_id in self.jobs:
                        last_err = self.jobs[last_job_id]['output']

                context = state_graph.build_node_context(
                    assignment=assignment,
                    index=index,
                    is_retry=is_retry,
                    last_failure_output=last_err
                )

                stage_timeout = min(
                    assignment.get('timeout_seconds', timeout_seconds), remaining)
                result = self._delegate_team_assignment(
                    assignment, context, team['workspace'], stage_timeout, team_id=team_id)
                job_id = result['job']['id']
                team['jobs'].append(job_id)
                team['updated_at'] = now()
                self._persist_team_update(team_id)
                worker = self.workers.get(job_id)
                if worker:
                    _, pending = await asyncio.wait(
                        [worker], timeout=max(0, deadline - time.monotonic()))
                    if pending:
                        cleaned = await self._cancel_team_jobs(team)
                        team['state'] = 'timed_out' if cleaned else 'cleanup_failed'
                        if not cleaned:
                            team['failure_state'] = 'timed_out'
                        state_graph.state = team['state']
                        team['state_graph'] = state_graph.to_dict()
                        return
                    await worker
                if team['cancel_requested'] or self._closed or self._stopped:
                    team['state'] = 'cancelled'
                    state_graph.state = 'cancelled'
                    team['state_graph'] = state_graph.to_dict()
                    return

                job_res = self.jobs[job_id]
                state_graph.record_step(
                    job_id=job_id,
                    agent=assignment['agent'],
                    index=index,
                    prompt=assignment['prompt'],
                    state=job_res['state'],
                    output=job_res.get('output', ''),
                    error=job_res.get('error')
                )
                team['state_graph'] = state_graph.to_dict()
                if job_res['state'] == 'timed_out' or time.monotonic() >= deadline:
                    team['state'] = 'timed_out'
                    state_graph.state = 'timed_out'
                    team['state_graph'] = state_graph.to_dict()
                    return


                edge_action = (
                    EdgeAction.FAIL
                    if job_res['state'] != 'completed' and job_res.get('failover_history')
                    else state_graph.evaluate_edge(index, job_res['state'])
                )
                if edge_action == EdgeAction.COMPLETE:
                    team['state'] = 'completed'
                    state_graph.state = 'completed'
                    team['state_graph'] = state_graph.to_dict()
                    team['verification'] = 'Agent stages finished; inspect QA and review evidence before claiming success.'
                    return
                elif edge_action == EdgeAction.PROCEED:
                    index += 1
                elif edge_action == EdgeAction.RETRY:
                    # Self-healing cyclic retry loop: repeat this stage with diagnostic context
                    continue
                else:  # EdgeAction.FAIL
                    team['state'] = 'failed'
                    state_graph.state = 'failed'
                    team['state_graph'] = state_graph.to_dict()
                    return

            team['state'] = 'completed'
            state_graph.state = 'completed'
            team['state_graph'] = state_graph.to_dict()
            team['verification'] = 'Agent stages finished; inspect QA and review evidence before claiming success.'
        except asyncio.CancelledError:
            cleaned = await self._cancel_team_jobs(team)
            team['state'] = 'cancelled' if cleaned else 'cleanup_failed'
            state_graph.state = team['state']
            team['state_graph'] = state_graph.to_dict()
            raise
        except Exception as error:  # noqa: BLE001 - retain terminal team failure for agent errors.
            team['state'] = 'failed'
            state_graph.state = 'failed'
            team['error'] = str(error)[:500]
            team['state_graph'] = state_graph.to_dict()
        finally:
            self._team_deadlines.pop(team_id, None)
            team['current_assignment'] = None
            team['updated_at'] = now()
            self._persist_team_update(team_id)
            if self.events.full():
                self.events.get_nowait()
            self.events.put_nowait({'kind': 'team', 'id': team_id, 'state': team['state'],
                                   'workspace': team['workspace']})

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
        if worker and not worker.done():
            if team['state'] not in TERMINAL:
                worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        else:
            await self._cancel_team_jobs(team)
        if team['state'] != 'cleanup_failed':
            team['state'] = 'cancelled'
        team['updated_at'] = now()
        self._persist_team_update(team_id)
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
            if job['state'] not in TERMINAL and job['state'] != 'cleanup_failed':
                job['state'] = 'cancelled'
                job['updated_at'] = now()
            self._persist_job_update(job_id)
        return self.status(job_id)

    async def close(self):
        self._closed = True
        had_active = bool(self.workers or self.team_workers or self._dirty)
        await self.stop_all()
        if had_active or self._dirty:
            self._save_state()