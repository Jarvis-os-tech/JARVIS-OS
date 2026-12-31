"""Control skills adapter and UnifiedSkills integration for JARVIS OS."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, ClassVar

from connectors.google_workspace import APPROVAL_TOOLS

from . import to_gemini_tools
from .config import Config
from .tools import Executor, model_terminal_output, tools_for

log = logging.getLogger(__name__)


class ControlSkills:
    """Desktop control and information retrieval skill executor."""

    def __init__(self, config: Config | None = None, call_timeout: float = 120):
        if config is None or isinstance(config, Config):
            self.config = config or Config()
        else:
            # The voice config exposes these switches; keep the control
            # adapter's complete policy/provider defaults for other fields.
            from voice.config import control_config
            self.config = control_config(config)
        self.call_timeout = call_timeout
        self.executor = Executor(self.config)
        self._worker = ThreadPoolExecutor(max_workers=4, thread_name_prefix='jarvis-control')
        self._closed = False
        self._watch_events: dict[str, dict] = {}
        self._watch_sequence = 0
        schemas = tools_for(self.config)
        gemini_tools = to_gemini_tools(schemas)
        self.declarations = gemini_tools[0]["function_declarations"]
        self._tool_names = frozenset(tool["name"] for tool in self.declarations)

    async def execute(self, name: str, args: dict[str, Any], call_timeout: float | None = None) -> str:
        result, _ = await self.execute_with_approval(name, args, call_timeout)
        return result

    async def execute_with_approval(
        self, name: str, args: dict[str, Any], call_timeout: float | None = None,
    ) -> tuple[str, str | None]:
        """Execute a tool and retain the identity of any approval it created."""
        try:
            if name not in self._tool_names:
                return f"ERROR: tool is not enabled: {name}", None
            if name in {"confirm_last", "confirm_system_action"}:
                return "ERROR: confirmation requires the original approval receipt.", None
            if name == "cancel_last":
                try:
                    return await self._run(self.cancel, timeout=call_timeout), None
                except TimeoutError:
                    return "ERROR: timed out", None
            try:
                if name == 'read_terminal':
                    outcome = await self._run(model_terminal_output, args, timeout=call_timeout)
                    return outcome.as_tool_result(), None
                outcome, approval_id = await self._run(
                    self.executor.call_with_approval, name, args, timeout=call_timeout,
                )
                return outcome.as_tool_result(), approval_id
            except TimeoutError:
                return "ERROR: timed out", None
        except asyncio.CancelledError:
            raise
        except (OSError, RuntimeError, TypeError, ValueError) as e:
            return f"ERROR: {e}", None

    async def hold_for_confirmation(self, name: str, args: dict[str, Any]) -> str:
        result, _ = await self.hold_for_confirmation_with_id(name, args)
        return result

    async def hold_for_confirmation_with_id(
        self, name: str, args: dict[str, Any],
    ) -> tuple[str, str | None]:
        if ((name not in self._tool_names and name not in APPROVAL_TOOLS)
                or name in {'confirm_last', 'cancel_last', 'confirm_system_action', 'cancel_system_action', 'read_terminal'}
                or 'confirm_last' not in self._tool_names):
            return "ERROR: Please repeat the full request so it can be transcribed before confirmation.", None
        outcome, approval_id = await self._run(
            self.executor.hold_for_confirmation_with_id, name, args, timeout=5,
        )
        return outcome.as_tool_result(), approval_id

    def _ensure_worker(self, rebuild: bool = False):
        if getattr(self, "_worker", None) is None or rebuild:
            if getattr(self, "_worker", None) is not None:
                try:
                    self._worker.shutdown(wait=False)
                except RuntimeError as e:
                    log.debug("Could not shut down rejected control worker: %s", e)
            self._worker = ThreadPoolExecutor(max_workers=4, thread_name_prefix='jarvis-control')
        return self._worker

    async def _run(self, fn, *args, timeout: float | None = None):
        from contextvars import copy_context
        context = copy_context()
        if self._closed:
            raise RuntimeError('Control worker is closed')
        if timeout is None:
            timeout = self.call_timeout
        queued_at = time.monotonic()
        label = args[0] if args and isinstance(args[0], str) and args[0] in getattr(self, '_tool_names', ()) else getattr(fn, '__name__', 'control')

        def invoke():
            started = time.monotonic()
            routine_poll = label == '_background_events'
            emit = log.debug if routine_poll else log.info
            emit('Control %s started; queue_ms=%d', label, round((started - queued_at) * 1000))
            try:
                return context.run(fn, *args)
            finally:
                elapsed_ms = round((time.monotonic() - started) * 1000)
                if routine_poll and elapsed_ms >= 50:
                    log.warning('Control %s slow poll; handler_ms=%d', label, elapsed_ms)
                else:
                    emit('Control %s finished; handler_ms=%d', label, elapsed_ms)

        try:
            job = self._ensure_worker().submit(invoke)
        except RuntimeError:
            # Only a rejected submission is safe to retry. An admitted tool may
            # have already changed the desktop before raising.
            job = self._ensure_worker(rebuild=True).submit(invoke)
        return await asyncio.wait_for(asyncio.wrap_future(job), timeout=timeout)

    async def close(self):
        if not self._closed:
            self._closed = True
            worker = getattr(self, "_worker", None)
            if worker is not None:
                def drain_and_close():
                    worker.shutdown(wait=True, cancel_futures=True)
                    try:
                        self.executor.vision.stop_owned()
                    except (OSError, RuntimeError) as e:
                        log.warning("Could not stop the owned camera during shutdown: %s", e)

                await asyncio.to_thread(drain_and_close)

    async def background_events(self) -> list[dict]:
        """Poll off the audio loop; retain notices until delivery succeeds."""
        return await self._run(self._background_events)

    def _background_events(self) -> list[dict]:
        events: list[dict[str, Any]] = []
        if self.config.tasks_enabled:
            manager = self.executor.task_manager()
            manager.reconcile()
            events.extend({'id': f"task:{n['id']}", 'text': n['text']}
                          for n in manager.store.notices())
        # poll_watches consumes completed watches. Keep them until acknowledged,
        # and stop consuming when delivery is unavailable and the queue is full.
        if len(self._watch_events) < 100:
            for job in self.executor.poll_watches():
                self._watch_sequence += 1
                identity = f'watch:{self._watch_sequence}'
                status = ('closed before completion could be verified' if job['vanished'] else
                          'watch timed out; completion is unknown' if job['timed_out'] else
                          'terminal command ended; success or failure is unknown' if job.get('owned') else
                          'terminal became idle; success or failure is unknown')
                if type(job.get('exit_code')) is int:
                    status = f"terminal command finished with exit status {job['exit_code']}"
                self._watch_events[identity] = {
                    'id': identity,
                    'text': f"Terminal watch: {status}.",
                }
        return (events + list(self._watch_events.values()))[:10]

    async def acknowledge_event(self, identity: str) -> None:
        await self._run(self._acknowledge_event, identity)

    def _acknowledge_event(self, identity: str) -> None:
        if identity.startswith('task:'):
            self.executor.task_manager().store.acknowledge(int(identity[5:]))
        else:
            self._watch_events.pop(identity, None)

    async def confirm(self, heard_phrase: str, approval_id: str | None = None) -> str:
        """Confirm only the exact receipt captured by the originating request."""
        if not approval_id:
            return "ERROR: confirmation requires the original approval receipt."
        approval = await self._run(self.executor.pending_approval)
        if not approval or approval["id"] != approval_id:
            return "ERROR: this approval is no longer pending."
        held = approval["description"]
        confirm_words = getattr(self.config, "confirm_words", None)
        cancel_words = getattr(self.config, "cancel_words", None)
        from .nlu import ConfirmationDecision, NLUEngine
        decision = NLUEngine.evaluate_confirmation(
            heard_phrase,
            confirm_words=confirm_words,
            cancel_words=cancel_words,
            held_action=held,
        )
        if decision in (ConfirmationDecision.DECLINED, ConfirmationDecision.AFFIRMED):
            result = await self._run(
                self.executor.resolve_approval, approval["id"], decision == ConfirmationDecision.AFFIRMED,
            )
            return result.as_tool_result()
        else:
            return (
                f"ERROR: '{heard_phrase}' did not clearly confirm or cancel {held}, so it is still held. "
                f"Ask the user conversationally if they want to proceed with {held}."
            )

    async def resolve_local_approval(self, request_id: str, approve: bool) -> dict:
        result = await self._run(self.executor.resolve_approval, request_id, approve)
        return {"ok": result.ok, "message": result.output}

    async def confirm_local(self) -> str:
        """Explicit confirmation from the private local CLI/socket."""
        result = await self._run(self.executor.run_pending)
        return result.as_tool_result()

    async def cancel_local(self) -> str:
        return await self._run(self.cancel)

    def cancel(self) -> str:
        """Cancel a held action."""
        held = self.executor.drop_pending()
        if held is None:
            return "Nothing was being held."
        return f"Cancelled: {held}"


class UnifiedSkills:
    """Combines memory skills, control skills, and desktop skills under a single interface."""

    _voice_background_labels: ClassVar[dict[str, str]] = {
        'linkedin_draft_post': 'LinkedIn draft',
        'linkedin_plan_sprint': 'LinkedIn sprint plan',
        'linkedin_audit_profile': 'LinkedIn profile audit',
    }

    def __init__(
        self,
        memory_skills: Any = None,
        control_skills: Any = None,
        desktop_skills: Any = None,
    ):
        self.memory = getattr(memory_skills, "memory", memory_skills)
        self._memory_skills = memory_skills
        self.control = control_skills
        self.desktop = desktop_skills
        self.config = getattr(control_skills, 'config', None) or Config()
        self._is_closed = False
        self.declarations: list[dict[str, Any]] = []

        if self._memory_skills and hasattr(self._memory_skills, "declarations"):
            self.declarations.extend(self._memory_skills.declarations)
        self._memory_names = frozenset(tool["name"] for tool in self.declarations)

        desktop_names_available = (
            {d["name"] for d in self.desktop.declarations}
            if self.desktop and hasattr(self.desktop, "declarations")
            else set()
        )
        # Prefer DesktopSkills schemas and execution for overlapping verbs so
        # richer schemas (target_window, widget views, reach/url) win over
        # legacy ControlSkills duplicates, while keeping lock/shutdown/restart/
        # system_power on ControlSkills.executor for NeedsConfirmation +
        # ExecutionAirlock pending_approval() gating.
        desktop_preferred = desktop_names_available & frozenset({
            'type_text',
            'show_widget',
            'manage_widget',
            'read_url',
            'reach_search',
            'reach_read',
            'reach_transcript',
            'reach_status',
        })
        self._desktop_task_status = 'task_status' in desktop_names_available

        self._control_names: set[str] | frozenset[str] = set()
        self._control_declarations: dict[str, dict[str, Any]] = {}
        if self.control and hasattr(self.control, "declarations"):
            for d in self.control.declarations:
                if d["name"] not in self._memory_names and d["name"] not in desktop_preferred:
                    self.declarations.append(d)
                    self._control_names.add(d["name"])
                    self._control_declarations[d["name"]] = d

        # Ensure full-range OS control tools are present in declarations & _control_names
        if self.control:
            from . import to_gemini_tools
            from .tools import (
                CAPABILITY_CATALOG_SCHEMA,
                EXECUTE_SYSTEM_COMMAND_SCHEMA,
                MANAGE_APPIMAGE_SCHEMA,
                MANAGE_PACKAGES_SCHEMA,
                MANAGE_SYSTEM_SERVICE_SCHEMA,
                MODIFY_SYSTEM_CONFIG_SCHEMA,
                WORKFLOW_DAG_SCHEMA,
            )
            extra_schemas = [
                MANAGE_PACKAGES_SCHEMA, MANAGE_SYSTEM_SERVICE_SCHEMA,
                MODIFY_SYSTEM_CONFIG_SCHEMA, EXECUTE_SYSTEM_COMMAND_SCHEMA,
                MANAGE_APPIMAGE_SCHEMA, CAPABILITY_CATALOG_SCHEMA, WORKFLOW_DAG_SCHEMA,
            ]
            extra_gems = to_gemini_tools(extra_schemas)[0]["function_declarations"]
            existing_names = {d["name"] for d in self.declarations}
            for gem in extra_gems:
                if gem["name"] not in existing_names:
                    self.declarations.append(gem)
                    existing_names.add(gem["name"])
                if gem["name"] not in self._memory_names and gem["name"] not in desktop_preferred:
                    self._control_names.add(gem["name"])
                    self._control_declarations[gem["name"]] = gem
        self._control_names = frozenset(self._control_names)

        self._desktop_names: set[str] | frozenset[str] = set()
        existing = self._memory_names | self._control_names
        if self.desktop and hasattr(self.desktop, "declarations"):
            for d in self.desktop.declarations:
                if d["name"] not in existing:
                    self.declarations.append(d)
                    self._desktop_names.add(d["name"])
        self._desktop_names = frozenset(self._desktop_names)
        # Keep the full registry for execution/IPC, and cap the voice-turn live
        # schema surface to <=50 canonical OS verbs. Advanced domains remain
        # reachable via discover_domain_tools / execute_domain_tool, and legacy
        # aliases remain executable via UnifiedSkills.execute().
        # ── Voice-turn live schema cap ────────────────────────────────
        # Always filter to exactly CANONICAL_VOICE_TOOLS (51 items) so the
        # voice turn never exceeds the per-turn limit. DesktopSkills may have
        # more capabilities; UnifiedSkills caps them unconditionally.
        from harness.tool_tiers import CANONICAL_VOICE_TOOLS
        self._live_declarations = [
            tool for tool in self.declarations
            if tool['name'] in CANONICAL_VOICE_TOOLS
        ]
        # Ensure enter_standby is always present even if not in the canonical set
        # (wake is handled separately and must not exceed the 51-item limit)
        names = {t['name'] for t in self._live_declarations}
        if 'enter_standby' not in names:
            fallback = "Enter private standby after confirming; 'Hey Jarvis' resumes."
            self._live_declarations.append({
                'name': 'enter_standby',
                'description': fallback,
                'parameters_json_schema': {
                    'type': 'object',
                    'properties': {},
                    'required': [],
                    'additionalProperties': False,
                },
            })
        # ── End voice-turn live schema cap ────────────────────────────
        self.on_standby_request = None
        if not any(d.get("name") == "enter_standby" for d in self.declarations):
            self.declarations.append({
                "name": "enter_standby",
                "description": "Enter private standby after confirming; 'Hey Jarvis' resumes. Use when the user says standby mode, mute, mute yourself, mute Jarvis, go to sleep, keep silent, be quiet, don't speak until recalled, or don't disturb me. A bare 'mute' means mute Jarvis via standby, never the system speaker or microphone. Do not use for an explicit request to mute system audio, mute the system microphone, pause media, or stop only the current response.",
                "parameters_json_schema": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
            })

    @property
    def live_declarations(self):
        if self._live_declarations is self.declarations:
            return self.declarations
        names = {item['name'] for item in self._live_declarations}
        return [*self._live_declarations, *[item for item in self.declarations
                if item['name'] == 'enter_standby' and item['name'] not in names]]

    @property
    def _closed(self) -> bool:
        if self._memory_skills and hasattr(self._memory_skills, "_closed"):
            return self._memory_skills._closed
        return self._is_closed

    @property
    def test_bar(self):
        if self.desktop and hasattr(self.desktop, 'test_bar'):
            return self.desktop.test_bar
        return None

    @property
    def vision_mode(self) -> str:
        if self.desktop and hasattr(self.desktop, 'vision_mode'):
            return self.desktop.vision_mode
        return getattr(self, '_vision_mode', 'off')

    @vision_mode.setter
    def vision_mode(self, mode: str):
        self._vision_mode = mode
        if self.desktop and hasattr(self.desktop, 'vision_mode'):
            self.desktop.vision_mode = mode

    async def control_vision_mode(self, mode: str, action: str = 'start') -> dict:
        if self.desktop and hasattr(self.desktop, '_adapter_control_vision_mode'):
            return await self.desktop._adapter_control_vision_mode(mode, action)
        return {'status': 'unavailable', 'vision_mode': 'off'}

    async def confirm_approval(self, heard_phrase: str, approval_id: str) -> str:
        if approval_id.startswith('power:'):
            from skills.system_power import POWER_MANAGER
            result = await asyncio.to_thread(
                POWER_MANAGER.confirm_action, heard_phrase, approval_id=approval_id,
            )
            return json.dumps(result)
        if not self.control:
            return "ERROR: no control approval is available."
        return await self.control.confirm(heard_phrase, approval_id)

    async def execute(self, name: str, args: dict[str, Any]) -> str:
        result, _ = await self.execute_with_approval(name, args)
        return result

    async def execute_with_approval(self, name: str, args: dict[str, Any]) -> tuple[str, str | None]:
        from .guardian import check_action
        from .lifecycle import State, TaskEnvelope
        from .security import domain_call
        if name == 'execute_domain_tool' and domain_call(args) is None:
            from skills.errors import SkillError
            raise SkillError('domain arguments must be a single valid JSON object')
        task = TaskEnvelope('skill', name, trigger='request')
        try:
            task.guardian_epoch = check_action(name, args)
        except PermissionError as exc:
            task.record(State.BLOCKED)
            return f'ERROR: {exc}', None
        with task.bind():
            task.record(State.QUEUED, State.PLANNED, State.RUNNING)
            result, receipt = await self._dispatch_skill(name, args)
            task.finish(result)
            return result, receipt

    async def _dispatch_skill(self, name, args):
        if name == 'enter_standby':
            if getattr(self, 'on_standby_request', None) and callable(self.on_standby_request):
                res = self.on_standby_request()
                if asyncio.iscoroutine(res):
                    res = await res
                if res is None:
                    res = {
                        'status': 'standby_requested',
                        'wake_phrase': 'Hey Jarvis',
                        'message': "I am entering standby mode. Say 'Hey Jarvis' to wake me up.",
                    }
                return (json.dumps(res) if isinstance(res, (dict, list)) else str(res)), None
            if self.desktop and hasattr(self.desktop, 'execute'):
                try:
                    res = self.desktop.execute(name, args)
                    if asyncio.iscoroutine(res):
                        res = await res
                    return (json.dumps(res) if isinstance(res, (dict, list)) else str(res)), None
                except (OSError, RuntimeError, TypeError, ValueError) as err:
                    return json.dumps({'error': str(err)}), None
            return json.dumps({'error': 'standby mode is unavailable'}), None
        if name in ('confirm_system_action', 'confirm_last'):
            return "ERROR: confirmation requires the original approval receipt.", None
        if name in ('cancel_system_action', 'cancel_last'):
            control_exec = getattr(self.control, 'executor', None)
            if self.control and control_exec and control_exec.pending_approval():
                return await self.control.execute_with_approval(name, args)
            from skills.system_power import POWER_MANAGER
            if self.desktop and POWER_MANAGER.get_pending():
                res = self.desktop.execute('cancel_system_action', {})
                if asyncio.iscoroutine(res):
                    res = await res
                return (json.dumps(res) if isinstance(res, (dict, list)) else str(res)), None
            if name in self._control_names and self.control:
                return await self.control.execute_with_approval(name, args)
        # These manifest tools normally go straight to DesktopSkills, outside Executor.policy.
        target = args.get('tool_name') if name == 'execute_domain_tool' else name
        if isinstance(target, str) and target in APPROVAL_TOOLS:
            if not self.control or not self.desktop:
                return "ERROR: Google actions require the desktop registry and control approval.", None
            if name == 'execute_domain_tool':
                target, args = self.desktop.resolve_domain_call(
                    args.get('domain'), target, args.get('arguments_json'))
            else:
                target, args = self.desktop.resolve_domain_call('workspace', target, json.dumps(args))
            if not all(isinstance(value, str) and value.strip() for value in args.values()):
                return "ERROR: Google actions require exact non-empty IDs.", None
            return await self.control.hold_for_confirmation_with_id(target, args)
        if name in self._memory_names:
            return await self._memory_skills.execute(name, args), None
        desktop_status = (name == 'task_status' and self._desktop_task_status
                          and not re.fullmatch(r'[0-9a-f]{32}', str(args.get('task_id', ''))))
        if name in self._control_names and not desktop_status:
            return await self.control.execute_with_approval(name, args)
        if name == 'list_tasks' and 'task_list' in self._control_names and name not in self._desktop_names:
            return await self.control.execute_with_approval('task_list', args)
        if name == 'discover_domain_tools' and self.desktop:
            res = self.desktop.execute(name, args)
            if asyncio.iscoroutine(res):
                res = await res
            domain = args.get('domain', '') if isinstance(args, dict) else ''
            query = str(args.get('query', '') if isinstance(args, dict) else '').casefold()
            limit = int(args.get('limit', 20) if isinstance(args, dict) else 20)
            if isinstance(res, dict) and domain == 'memory' and self._memory_skills:
                terms = re.findall(r'[a-z0-9]+', query)
                existing = {t['name'] for t in res.get('tools', []) if isinstance(t, dict)}
                extra = []
                for declaration in self._memory_skills.declarations:
                    name = declaration['name']
                    if name in existing:
                        continue
                    corpus = (name.replace('_', ' ') + ' ' + declaration.get('description', '')).casefold()
                    if terms and not all(term in corpus for term in terms):
                        continue
                    extra.append(declaration)
                if extra:
                    combined = [*res.get('tools', []), *extra]
                    res['tools'] = combined[:limit]
                    res['total_matches'] = int(res.get('total_matches', 0)) + len(extra)
                    res['truncated'] = len(combined) > limit
            if isinstance(res, dict) and domain in ('core', 'desktop', 'orchestration') and self._control_declarations:
                from harness.tool_tiers import domain_for_tool
                terms = re.findall(r'[a-z0-9]+', query)
                existing = {t['name'] for t in res.get('tools', []) if isinstance(t, dict)}
                extra = []
                for cname, cdecl in sorted(self._control_declarations.items()):
                    if cname in existing or domain_for_tool(cname) != domain:
                        continue
                    corpus = (cname.replace('_', ' ') + ' ' + cdecl.get('description', '')).casefold()
                    if terms and not all(term in corpus for term in terms):
                        continue
                    extra.append(cdecl)
                if extra:
                    combined = [*res.get('tools', []), *extra]
                    res['tools'] = combined[:limit]
                    res['total_matches'] = int(res.get('total_matches', 0)) + len(extra)
                    res['truncated'] = len(combined) > limit
            return self._desktop_result_with_approval(res)
        if name == 'execute_domain_tool' and isinstance(args, dict):
            tool_name = args.get('tool_name', '')
            domain = args.get('domain', '')
            desktop_skills = getattr(self.desktop, '_skills', {}) if self.desktop else {}
            if (tool_name in self._control_names and tool_name not in self._desktop_names
                    and (tool_name not in desktop_skills or tool_name == 'system_control_extension')
                    and self.control):
                # The combined extension schema relies on Control's approval gate.
                from harness.tool_tiers import domain_for_tool
                if domain_for_tool(tool_name) != domain:
                    from skills.errors import SkillError
                    raise SkillError('tool is not registered in the requested domain')
                from .security import domain_call
                _, parsed_args = domain_call(args)
                return await self.control.execute_with_approval(tool_name, parsed_args)
        if name in self._desktop_names or desktop_status:
            if name == 'open_website' and isinstance(args, dict) and 'url' in args:
                raw_url = str(args['url']).strip()
                if raw_url.lower() in ('github', 'git hub', 'github.com'):
                    args['url'] = 'https://github.com'
                elif raw_url.lower() in ('youtube', 'you tube', 'youtube.com'):
                    args['url'] = 'https://youtube.com'
                elif raw_url.lower() in ('google', 'google.com'):
                    args['url'] = 'https://google.com'
                elif raw_url.lower() in ('whatsapp', 'whatsapp web', 'web whatsapp'):
                    args['url'] = 'https://web.whatsapp.com'
                elif not raw_url.startswith(('http://', 'https://')) and '.' in raw_url:
                    args['url'] = f'https://{raw_url}'
            res = self.desktop.execute(name, args)
            if asyncio.iscoroutine(res):
                res = await res
            if (name == 'list_tasks' and 'task_list' in self._control_names
                    and isinstance(res, dict) and isinstance(res.get('tasks'), list)):
                native = await self.control.execute('task_list', {})
                if native.startswith('ERROR:'):
                    return native, None
                native_list = json.loads(native)
                res = {**native_list, **res, 'tasks': res['tasks'] + native_list['tasks']}
            return self._desktop_result_with_approval(res)
        if name in ('manage_packages', 'manage_system_service', 'modify_system_config', 'execute_system_command'):
            if self.control:
                return await self.control.execute_with_approval(name, args)
            raise ValueError(f"Control skills not available for {name}")
        if self.control:
            return await self.control.execute_with_approval(name, args)
        if self.desktop:
            res = self.desktop.execute(name, args)
            if asyncio.iscoroutine(res):
                res = await res
            return self._desktop_result_with_approval(res)
        raise ValueError(f"Tool is not attached: {name}")

    @staticmethod
    def _desktop_result_with_approval(result: Any) -> tuple[str, str | None]:
        approval_id = result.get('approval_id') if isinstance(result, dict) else None
        if not (isinstance(approval_id, str) and approval_id.startswith('power:')
                and result.get('status') == 'needs_confirmation'):
            approval_id = None
        return (json.dumps(result) if isinstance(result, (dict, list)) else str(result)), approval_id

    def memory_context(self) -> str:
        if self._memory_skills and hasattr(self._memory_skills, "memory_context"):
            return self._memory_skills.memory_context()
        return ""

    VOICE_ALWAYS_BACKGROUND_TOOLS = frozenset({
        'start_task', 'start_hermes_goal', 'start_agent_goal',
        'create_task_agent', 'api_anything_learn',
    })

    async def start_voice_background(self, name, arguments):
        """Admit preparatory work after voice authorization."""
        label = self._voice_background_labels.get(name)
        if label is not None and 'start_task' in self._desktop_names:
            return await self.execute('start_task', {
                'description': label,
                'plan_json': json.dumps([{'tool': name, 'args': arguments}]),
            })

        effective_name = name
        if name == 'execute_domain_tool' and isinstance(arguments, dict):
            effective_name = arguments.get('tool_name', name)

        if effective_name == 'task_submit':
            # The control worker admits its own task; only its receipt identifies that work.
            return await self.execute(name, arguments)

        if effective_name in self.VOICE_ALWAYS_BACKGROUND_TOOLS:
            from kernel.background_tasks import get_background_task_manager
            bg_mgr = get_background_task_manager()
            task = bg_mgr.submit_tool(name, arguments, self.execute)
            return {
                'ok': True,
                'status': 'started',
                'completed': False,
                'task_id': task.id,
                'description': task.description,
                'message': (
                    f"Task '{task.description}' started in the background. "
                    "It is actively executing. You can converse freely with the user "
                    "and answer other questions while it runs."
                ),
            }
        return None

    async def background_events(self) -> list[dict]:
        events = await self.control.background_events() if self.control else []
        try:
            from kernel.background_tasks import get_background_task_manager
            events.extend(get_background_task_manager().events())
        except (ImportError, OSError, RuntimeError, ValueError) as err:
            log.debug("Background task manager events lookup error: %s", err)
        presented = self.desktop is not None and hasattr(self.desktop, 'refresh_task_presentation')
        if not presented:
            from harness.model_notices import pending_model_notices
            events.extend(pending_model_notices(self.desktop))
        agents = getattr(self.desktop, '_task_agents', None)
        if agents is None and self.desktop and hasattr(self.desktop, '_personal_agents'):
            # Discover persisted native goals after a voice restart, before any
            # new command needs to instantiate the orchestration adapter.
            agents = self.desktop._personal_agents()
        if agents is not None:
            if hasattr(agents, 'refresh'):
                await agents.refresh()
            if hasattr(agents, 'native_notices'):
                events.extend(await agents.native_notices.events())
            for job in agents.jobs.values():
                for prompt in (job.get('pending_approvals', []) if job['state'] not in {'completed','failed','cancelled','timed_out','interrupted'} else []):
                    if prompt.get('prompt_id') not in job.get('approval_notices_acknowledged', []):
                        from harness.task_names import task_name
                        name = job.get('name') or task_name(job.get('task'))
                        detail = prompt.get('description') or prompt.get('question') or prompt.get('command') or 'A concrete response is needed.'
                        events.append({'id': 'hermes-approval:' + job['id'] + ':' + prompt['prompt_id'],
                                       'text': f"{name}: Hermes needs your response. {detail}"})
                if not presented and job['state'] in {'completed', 'failed', 'cancelled', 'timed_out', 'interrupted'} and not job.get('notice_acknowledged'):
                    from harness.task_names import task_name
                    name = job.get('name') or task_name(job.get('task'))
                    suffix = ':' + str(job.get('event_sequence', 0)) if job.get('native_authority') else ''
                    events.append({'id': 'hermes:' + job['id'] + suffix,
                                   'text': f"{name}: {job['summary']}"})
        if presented:
            events.extend(await self.desktop.refresh_task_presentation())
        return events[:10]

    async def acknowledge_event(self, identity: str) -> None:
        if identity.startswith('bg-task:'):
            try:
                from kernel.background_tasks import get_background_task_manager
                get_background_task_manager().acknowledge_event(identity)
            except (ImportError, OSError, RuntimeError, ValueError) as err:
                log.debug("Background task manager acknowledge error: %s", err)
        elif identity.startswith('task-event:'):
            presenter = getattr(self.desktop, '_task_presentation', None)
            if presenter is not None:
                await asyncio.to_thread(presenter.acknowledge, identity)
        elif identity.startswith('model:'):
            from harness.model_notices import acknowledge_model_notice
            acknowledge_model_notice(self.desktop, identity)
        elif identity.startswith('hermes-approval:'):
            agents = getattr(self.desktop, '_task_agents', None)
            if agents is not None:
                _, job_id, prompt_id = identity.split(':', 2)
                if hasattr(agents, 'transaction'):
                    with agents.transaction():
                        job = agents._get(job_id)
                        job['approval_notices_acknowledged'] = list(set(job.get('approval_notices_acknowledged', []) + [prompt_id]))
                        agents._save(job)
        elif identity.startswith('hermes-cron:'):
            agents = getattr(self.desktop, '_task_agents', None)
            if agents is not None and hasattr(agents, 'native_notices'):
                agents.native_notices.acknowledge(identity)
        elif identity.startswith('hermes:'):
            agents = getattr(self.desktop, '_task_agents', None)
            if agents is not None:
                parts = identity.split(':')
                if hasattr(agents, 'transaction'):
                    with agents.transaction():
                        job = agents._get(parts[1])
                        if len(parts) == 3 and str(job.get('event_sequence', 0)) == parts[2]:
                            job['notice_acknowledged'] = True
                            agents._save(job)
                else:
                    job = agents._get(parts[1])
                    job['notice_acknowledged'] = True
                    agents._save(job)
        elif self.control:
            await self.control.acknowledge_event(identity)

    async def context_async(self) -> str:
        if self._memory_skills and hasattr(self._memory_skills, "context_async"):
            return await self._memory_skills.context_async()
        return ""

    def queue_memory_exchange(self, user_text: str, assistant_text: str, device: str = "pc") -> None:
        if self._memory_skills and hasattr(self._memory_skills, "queue_memory_exchange"):
            try:
                self._memory_skills.queue_memory_exchange(user_text, assistant_text, device=device)
            except TypeError:
                self._memory_skills.queue_memory_exchange(user_text, assistant_text)

    async def start(self) -> None:
        if self._memory_skills and hasattr(self._memory_skills, "start"):
            await self._memory_skills.start()

    async def close_agent_jobs(self) -> None:
        self._is_closed = True
        try:
            if self._memory_skills and hasattr(self._memory_skills, "close_agent_jobs"):
                await self._memory_skills.close_agent_jobs()
        finally:
            try:
                if self.desktop and hasattr(self.desktop, "close_agent_jobs"):
                    await self.desktop.close_agent_jobs()
            finally:
                if self.control and hasattr(self.control, 'close'):
                    await self.control.close()
