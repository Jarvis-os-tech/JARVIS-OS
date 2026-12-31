"""CLI entry point for JARVIS OS Control & Information Retrieval Core."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from voice.config import control_config, load, load_env

from .discovery import TOPICS, lookup
from .tools import Executor, tools_for


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="jarvis-control",
        description="JARVIS OS Control & Information Retrieval CLI",
    )
    subparsers = parser.add_subparsers(dest="command")

    # list
    subparsers.add_parser("list", help="List all available tools")
    subparsers.add_parser('budget', help='Show local provider quotas and usage')
    journal = subparsers.add_parser('history', help='Inspect recent action transitions')
    journal.add_argument('--correlation-id')

    # map / discovery
    map_parser = subparsers.add_parser("map", help="Query system architecture and discovery")
    map_parser.add_argument("topic", nargs="?", default="overview", choices=TOPICS, help="Topic to explore")
    map_parser.add_argument("query", nargs="?", default="", help="Search query")
    map_parser.add_argument("--offset", type=int, default=0, help="Pagination offset")
    map_parser.add_argument("--limit", type=int, default=12, help="Result limit")

    # call
    call_parser = subparsers.add_parser("call", help="Execute a control or retrieval tool")
    call_parser.add_argument("tool", help="Tool name")
    call_parser.add_argument("args", nargs="?", default="{}", help="Tool arguments as JSON string")
    call_parser.add_argument("--dry-run", action="store_true", help="Preview without executing")

    # ground
    ground_parser = subparsers.add_parser("ground", help="Background search grounding using Google")
    ground_parser.add_argument("query", help="Query to ground with search")

    # doctor
    doctor = subparsers.add_parser("doctor", help="Check and auto-repair JARVIS issues (temp & long-term)")
    doctor.add_argument('--json', action='store_true', help="Output diagnostics report in JSON format")
    doctor.add_argument('--fix', action='store_true', default=True, help="Auto-fix detected issues (default: True)")
    doctor.add_argument('--check-only', '--no-fix', dest='fix', action='store_false', help="Check only without fixing")
    doctor.add_argument('--temp-only', action='store_true', help="Fix only temporary/runtime issues")
    doctor.add_argument('--long-only', action='store_true', help="Fix only long-term/structural issues")

    vision = subparsers.add_parser('vision', help='On-demand physical camera preview and inspection')
    vision.add_argument('action', choices=['start', 'inspect', 'status', 'stop', 'quit'])
    vision.add_argument('question', nargs='*')
    vision.add_argument('--region', nargs=4, type=int)

    task = subparsers.add_parser('task', help='Manage durable background work')
    task.add_argument('--dry-run', action='store_true')
    actions = task.add_subparsers(dest='task_action', required=True)
    submit = actions.add_parser('submit', help='Submit a JSON specification file')
    submit.add_argument('spec', type=Path)
    for action in ('list', 'status', 'read', 'cancel', 'resume'):
        command = actions.add_parser(action)
        if action != 'list':
            command.add_argument('task_id')
        if action == 'read':
            command.add_argument('path')
            command.add_argument('--offset', type=int, default=0)
        if action == 'resume':
            command.add_argument('--guidance', default='')

    say = subparsers.add_parser('say', help='Send a typed request to the configured one-shot planner')
    say.add_argument('text', nargs='+')
    say.add_argument('--dry-run', action='store_true')
    say.add_argument('--no-confirm', action='store_true', help='Leave gated actions unexecuted')
    browser = subparsers.add_parser('browser', help='Run a bounded Gemini Decision browser task')
    browser.add_argument('goal')
    browser.add_argument('--url', default='about:blank')
    browser.add_argument('--text', default='')
    browser.add_argument('--max-steps', type=int, default=8)
    browser.add_argument('--expected-heading', default='', help='Verify completion against this page heading')

    # framework
    framework = subparsers.add_parser('framework', help='jarvis_framework plugin tools')
    fw_actions = framework.add_subparsers(dest='framework_action', required=True)
    fw_actions.add_parser('list', help='list all available framework tools')
    schema = fw_actions.add_parser('schema', help='get JSON schema for a framework tool')
    schema.add_argument('tool')
    execute = fw_actions.add_parser('execute', help='execute a framework tool')
    execute.add_argument('tool')
    execute.add_argument('args', nargs='*', help='JSON arguments or key=value pairs')

    # capabilities (282 tiered capability catalog)
    caps = subparsers.add_parser('capabilities', help='Inspect tiered OS capability registry')
    caps_actions = caps.add_subparsers(dest='caps_action', required=True)
    caps_actions.add_parser('summary', help='Show summary counts by tier and domain')
    caps_list = caps_actions.add_parser('list', help='List capabilities')
    caps_list.add_argument('--query', default='')
    caps_list.add_argument('--tier', default='', choices=['', 'autonomous', 'reviewed', 'hard_deny'])
    caps_list.add_argument('--available-only', action='store_true')
    caps_list.add_argument('--limit', type=int, default=50)
    caps_run = caps_actions.add_parser('run', help='Execute a mapped tiered capability through Policy')
    caps_run.add_argument('capability')
    caps_run.add_argument('--target', default='local')
    caps_run.add_argument('--params', default='{}')
    caps_run.add_argument('--dry-run', action='store_true', help='Validate without executing a capability')

    # workflow (persistent 1-32 action DAG + event scheduler + SHA-256 plan expiry)
    wf = subparsers.add_parser('workflow', help='Persistent 1-32 action DAG workflows and event triggers')
    wf_actions = wf.add_subparsers(dest='wf_action', required=True)
    wf_plan = wf_actions.add_parser('plan', help='Create & review an expiring SHA-256 DAG plan')
    wf_plan.add_argument('spec', type=Path, help='JSON array or {"actions": [...]} file')
    wf_plan.add_argument('--ttl', type=int, default=120)
    wf_exec = wf_actions.add_parser('execute', help='Execute a reviewed DAG plan file with its SHA-256 digest')
    wf_exec.add_argument('digest')
    wf_exec.add_argument('plan', type=Path)
    wf_reg = wf_actions.add_parser('register', help='Register a named workflow with an event trigger')
    wf_reg.add_argument('name')
    wf_reg.add_argument('spec', type=Path)
    wf_reg.add_argument('--trigger', default='{"kind":"manual"}')
    wf_actions.add_parser('list', help='List registered workflows')
    wf_review = wf_actions.add_parser('review', help='Prepare an expiring plan for a registered workflow')
    wf_review.add_argument('name')
    wf_actions.add_parser('stop', help='Stop further workflow steps and invalidate prior reviews')
    wf_actions.add_parser('resume', help='Allow newly reviewed workflows; never replay old work')
    wf_run = wf_actions.add_parser('run', help='Run a registered workflow')
    wf_run.add_argument('name')
    wf_run.add_argument('--plan', required=True, type=Path, help='Saved workflow review')
    wf_run.add_argument('--digest', required=True, help='Digest of the plan you reviewed')
    wf_watch = wf_actions.add_parser('watch', help='Arm a trigger using a saved named-workflow review')
    wf_watch.add_argument('name')
    wf_watch.add_argument('--plan', required=True, type=Path, help='Saved workflow review JSON')
    wf_watch.add_argument('--digest', required=True, help='Digest printed by workflow review')
    wf_unsched = wf_actions.add_parser('unschedule', help='Disable a registered workflow')
    wf_unsched.add_argument('name')
    wf_hist = wf_actions.add_parser('history', help='Inspect DAG workflow execution history')
    wf_hist.add_argument('--task-id', default='')
    wf_hist.add_argument('--limit', type=int, default=20)

    # trash (SHA-256 verified safe trash & snapshots)
    tr = subparsers.add_parser('trash', help='SHA-256 verified safe trash and file snapshots')
    tr_actions = tr.add_subparsers(dest='trash_action', required=True)
    tr_put = tr_actions.add_parser('put', help='Move a file or directory to private safe trash')
    tr_put.add_argument('path')
    tr_put.add_argument('--sha256', default='')
    tr_actions.add_parser('list', help='List restorable items in safe trash')
    tr_res = tr_actions.add_parser('restore', help='Restore a trashed item without overwriting')
    tr_res.add_argument('identifier')
    tr_res.add_argument('--dest', default='')
    tr_actions.add_parser('empty', help='Empty private safe trash')
    tr_snap = tr_actions.add_parser('snapshot', help='Create SHA-256 backup snapshot of a file')
    tr_snap.add_argument('path')
    tr_undo = tr_actions.add_parser('undo', help='Restore latest SHA-256 snapshot of a file')
    tr_undo.add_argument('path')

    # package (package_mgr)
    pkg = subparsers.add_parser('package', help='Package search, info, grants, and management')
    pkg_actions = pkg.add_subparsers(dest='pkg_action', required=True)
    pkg_actions.add_parser('grants', help='Show standing package grant status')
    pkg_search = pkg_actions.add_parser('search', help='Search packages via pacman')
    pkg_search.add_argument('query')
    pkg_info = pkg_actions.add_parser('info', help='Inspect package info')
    pkg_info.add_argument('name')
    pkg_list = pkg_actions.add_parser('list', help='List installed packages')
    pkg_list.add_argument('query', nargs='?', default='')

    # appimage
    ai = subparsers.add_parser('appimage', help='Inspect or extract an AppImage non-interactively')
    ai_actions = ai.add_subparsers(dest='ai_action', required=True)
    ai_info = ai_actions.add_parser('info', help='Inspect AppImage metadata')
    ai_info.add_argument('path')
    ai_ext = ai_actions.add_parser('extract', help='Extract AppImage and create desktop entry')
    ai_ext.add_argument('path')
    ai_ext.add_argument('--target-dir', default='')
    ai_ext.add_argument('--no-desktop', action='store_true')

    # intent (deterministic local NLU control resolution)
    intent_p = subparsers.add_parser('intent', help='Parse (and optionally run) a local NL control command')
    intent_p.add_argument('text', nargs='+')
    intent_p.add_argument('--exec', dest='do_exec', action='store_true', help='Execute the resolved command via Executor')
    args = parser.parse_args(argv)
    if args.command == 'budget':
        from .budget import status
        print(json.dumps(status(), indent=2))
        return 0
    if args.command == 'history':
        from .lifecycle import history
        print(json.dumps(history(args.correlation_id), indent=2))
        return 0
    if args.command == 'workflow' and args.wf_action in ('stop', 'resume'):
        from .dag_workflows import WorkflowStore
        stopped, epoch = WorkflowStore().emergency_stop(args.wf_action == 'stop')
        print(json.dumps({'stopped': stopped, 'epoch': epoch}))
        return 0
    if (args.command == 'browser' or args.command == 'doctor' and args.fix
            or args.command == 'trash' and args.trash_action != 'list'
            or args.command == 'appimage' and args.ai_action != 'info'
            or args.command == 'vision' and args.action in ('start', 'inspect')
            or args.command == 'workflow' and args.wf_action in ('register', 'unschedule')):
        from .guardian import check_action
        try:
            check_action(args.command, {})
        except PermissionError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    try:
        voice_config = load()
        config = control_config(voice_config)
        load_env(config.api_key_env)
        load_env(config.vision_api_key_env or config.api_key_env)
    except (ValueError, OSError) as error:
        print(f'Configuration error: {error}', file=sys.stderr)
        return 1
    if getattr(args, "dry_run", False):
        config.dry_run = True

    if args.command == "list":
        tools = tools_for(config)
        print(f"Available tools ({len(tools)}):")
        for t in tools:
            print(f"  - {t['name']}: {t['description'][:80]}...")
        return 0

    elif args.command == "map":
        ok, map_text = lookup(args.topic, args.query, limit=args.limit, offset=args.offset)
        print(map_text)
        return 0 if ok else 1

    elif args.command == "call":
        try:
            call_args = json.loads(args.args)
        except json.JSONDecodeError as e:
            print(f"Invalid JSON args: {e}", file=sys.stderr)
            return 1
        if not isinstance(call_args, dict):
            print('Tool arguments must be a JSON object', file=sys.stderr)
            return 1
        if args.tool not in {tool['name'] for tool in tools_for(config)}:
            print(f'Tool is not enabled: {args.tool}', file=sys.stderr)
            return 1
        executor = Executor(config)
        call_result = executor.call(args.tool, call_args)
        print(call_result.as_tool_result())
        return 0 if call_result.ok else 1

    elif args.command == "ground":
        import asyncio

        from .grounding import background_google_grounding, format_grounding_result
        grounding_result = asyncio.run(background_google_grounding(args.query))
        print(format_grounding_result(grounding_result))
        return 0 if grounding_result.get("ok") else 1

    elif args.command == "doctor":
        from .diagnostics import run_doctor
        return run_doctor(
            voice_config,
            config,
            fix=args.fix,
            json_output=args.json,
            temp_only=getattr(args, 'temp_only', False),
            long_only=getattr(args, 'long_only', False),
        )

    elif args.command == 'vision':
        from .vision import VisionClient
        try:
            value = VisionClient(config).call(args.action, ' '.join(args.question), args.region)
            print(json.dumps(value, indent=2))
            return 0 if value.get('ok', True) else 1
        except (ValueError, RuntimeError, OSError) as error:
            print(f'Vision: {error}', file=sys.stderr)
            return 1

    elif args.command == 'task':
        if not config.tasks_enabled and args.task_action in {'submit', 'resume'}:
            print('Task workers are disabled in JARVIS configuration', file=sys.stderr)
            return 1
        from .cli import cmd_task
        return cmd_task(args, config)

    elif args.command == 'say':
        from .cli import cmd_say
        return cmd_say(args, config)

    elif args.command == 'browser':
        import asyncio
        import shutil

        from skills.browser_decision import BrowserDecisionLoop
        from skills.gui_control import GuiControl, GuiControlError

        async def run_browser():
            import os
            import signal

            executable = shutil.which('cua-driver')
            if not executable:
                raise GuiControlError('cua-driver is not installed')
            gui = GuiControl(executable)
            prepared_pid = None
            try:
                opened = await gui.browser_open_isolated()
                prepared_pid = opened.get('prepared_pid') if isinstance(opened, dict) else None
                if not prepared_pid or not opened.get('window_id'):
                    raise GuiControlError('Could not open an isolated browser window')
                bound = await gui.browser_bind(prepared_pid, opened['window_id'])
                tabs = bound.get('tabs', [])
                if not tabs or not isinstance(tabs[0], dict) or not tabs[0].get('tab_id'):
                    raise GuiControlError('Could not bind an isolated browser tab')
                target_id, tab_id = bound['target_id'], tabs[0]['tab_id']
                navigation = await gui.browser_navigate(target_id, tab_id, args.url)
                result = await BrowserDecisionLoop(gui).run(
                    target_id, tab_id, args.goal, args.text, args.max_steps, args.expected_heading)
                return {'navigation': navigation, **result}
            finally:
                if isinstance(prepared_pid, int) and not isinstance(prepared_pid, bool) and prepared_pid > 0:
                    try:
                        os.kill(prepared_pid, signal.SIGTERM)
                    except (ProcessLookupError, OSError):
                        pass

        try:
            print(json.dumps(asyncio.run(run_browser()), indent=2, default=str))
            return 0
        except (GuiControlError, ValueError, RuntimeError, OSError, TimeoutError) as error:
            print(f'Browser: {error}', file=sys.stderr)
            return 1
    elif args.command == 'framework':
        import asyncio

        from .framework_bridge import FrameworkBridge
        bridge = FrameworkBridge(config)
        asyncio.run(bridge.initialize())
        action = args.framework_action
        if action == 'list':
            tools = bridge.list_tools()
            print(json.dumps(tools, indent=2))
            return 0
        if action == 'schema':
            tool_schema = bridge.get_tool_schema(args.tool)
            if not tool_schema:
                print(f'Tool not found: {args.tool}', file=sys.stderr)
                return 1
            print(json.dumps(tool_schema, indent=2))
            return 0
        if action == 'execute':
            import json as _json
            parsed_args = {}
            for arg in args.args:
                if '=' in arg:
                    k, v = arg.split('=', 1)
                    try:
                        parsed_args[k] = _json.loads(v)
                    except _json.JSONDecodeError:
                        parsed_args[k] = v
                else:
                    try:
                        parsed_args.update(_json.loads(arg))
                    except _json.JSONDecodeError:
                        print(f'Invalid args format: {arg}', file=sys.stderr)
                        return 1
            result = asyncio.run(bridge.execute(args.tool, parsed_args, dry_run=config.dry_run))
            if result.ok:
                print(result.output)
            else:
                print(f'error: {result.output}', file=sys.stderr)
            return 0 if result.ok else 1
        return 1

    elif args.command == 'capabilities':
        from . import capability_registry
        if args.caps_action == 'summary':
            print(json.dumps(capability_registry.summary(), indent=2))
            return 0
        if args.caps_action == 'list':
            rows = capability_registry.catalog(
                query=args.query, tier=args.tier, available_only=args.available_only, limit=args.limit,
            )
            print(json.dumps({'count': len(rows), 'capabilities': rows}, indent=2))
            return 0
        if args.caps_action == 'run':
            try:
                params = json.loads(args.params)
            except json.JSONDecodeError as exc:
                print(f'Invalid JSON params: {exc}', file=sys.stderr)
                return 1
            spec = capability_registry.ALL_CAPABILITIES.get(args.capability)
            if spec is None:
                print(f'Unknown capability: {args.capability}', file=sys.stderr)
                return 1
            if spec.hard_deny:
                print(f'Capability {args.capability!r} is restricted by policy', file=sys.stderr)
                return 1
            if missing := spec.missing_tools():
                print('Missing capability dependencies: ' + ', '.join(missing), file=sys.stderr)
                return 1
            if err := spec.validate(args.target, params):
                print(f'Validation error: {err}', file=sys.stderr)
                return 1
            mapped = capability_registry.map_to_executor_call(args.capability, args.target, params)
            if mapped is None:
                print(f'No direct Executor mapping for {args.capability!r} with those parameters', file=sys.stderr)
                return 1
            executor = Executor(config)
            request = {'capability': spec.name, 'target': args.target, 'params': params}
            if config.dry_run:
                from .guardian import check_action
                from .tools import Denied, NeedsConfirmation
                tool, arguments = mapped
                confirmation = capability_registry.needs_review(spec.name)
                try:
                    check_action(tool, arguments)
                    executor.policy.check(executor.describe(tool, arguments), tool_name=tool, args=arguments)
                except NeedsConfirmation:
                    confirmation = True
                except (PermissionError, Denied) as error:
                    print(f'Refused: {error}', file=sys.stderr)
                    return 1
                print(json.dumps({'status':'dry_run', 'capability':spec.name, 'tool':tool,
                                  'requires_confirmation':confirmation, 'completed':False}))
                return 0
            res, receipt = executor.call_with_approval('capability_run', request)
            if receipt and sys.stdin.isatty() and not config.dry_run:
                held = executor.pending_approval()
                if held and held['id'] == receipt:
                    approved = input(f"Approve {held['description']}? [y/N] ").strip().casefold() == 'y'
                    res = executor.resolve_approval(receipt, approved)
                    if not approved:
                        print(res.as_tool_result())
                        return 1
            print(res.as_tool_result())
            from .outcomes import classify_result
            return 0 if res.ok and (config.dry_run or classify_result(res.output).completed) else 1
        return 1

    elif args.command == 'workflow':
        from . import dag_workflows
        store = dag_workflows.WorkflowStore()
        engine = dag_workflows.DAGEngine(store)
        try:
            if args.wf_action == 'plan':
                raw = json.loads(args.spec.read_text(encoding='utf-8'))
                workflow_actions: Any = (raw.get('actions') if 'actions' in raw else raw.get('steps')) if isinstance(raw, dict) else raw
                plan = dag_workflows.create_plan(workflow_actions, ttl_seconds=args.ttl)
                reviewed = store.review_plan(plan)
                print(json.dumps({'plan': plan, **reviewed}, indent=2))
                return 0
            if args.wf_action == 'review':
                print(json.dumps(store.review_workflow(args.name), indent=2))
                return 0
            if args.wf_action == 'watch':
                raw = json.loads(args.plan.read_text(encoding='utf-8'))
                plan = raw['plan'] if isinstance(raw, dict) and 'plan' in raw else raw
                scheduler = dag_workflows.EventScheduler(store, engine, lambda: Executor(config))
                watched = scheduler.watch(args.name, plan, args.digest)
                print(json.dumps(watched, indent=2))
                return 0 if watched.get('ok') else 1
            if args.wf_action in ('execute', 'run'):
                raw = json.loads(args.plan.read_text(encoding='utf-8'))
                plan = raw['plan'] if isinstance(raw, dict) and 'plan' in raw else raw
                if args.wf_action == 'run':
                    sched = dag_workflows.EventScheduler(store, engine, lambda: Executor(config))
                    workflow_result = sched.fire(args.name, args.digest, plan=plan)
                else:
                    workflow_result = engine.execute_plan(plan, Executor(config), approval_digest=args.digest)
                print(json.dumps(workflow_result, indent=2))
                return 0 if workflow_result.get('ok') else 1
            if args.wf_action == 'register':
                raw = json.loads(args.spec.read_text(encoding='utf-8'))
                registered_actions: Any = (raw.get('actions') if 'actions' in raw else raw.get('steps')) if isinstance(raw, dict) else raw
                trigger = json.loads(args.trigger)
                print(json.dumps(store.register_workflow(args.name, registered_actions, trigger), indent=2))
                return 0
            if args.wf_action == 'list':
                print(json.dumps({'workflows': store.list_workflows()}, indent=2))
                return 0
            if args.wf_action == 'unschedule':
                unscheduled = store.unschedule_workflow(args.name)
                print(json.dumps(unscheduled, indent=2))
                return 0 if unscheduled.get('ok') else 1
            if args.wf_action == 'history':
                print(json.dumps({'history': store.history(task_id=args.task_id or None, limit=args.limit)}, indent=2))
                return 0
        except (dag_workflows.WorkflowError, OSError, json.JSONDecodeError, ValueError) as exc:
            print(f'Workflow error: {exc}', file=sys.stderr)
            return 1
        return 1

    elif args.command == 'trash':
        from . import safe_trash
        try:
            if args.trash_action == 'put':
                trash_result = safe_trash.safe_trash(args.path, expected_sha256=args.sha256 or None)
            elif args.trash_action == 'list':
                entries = safe_trash.trash_list()
                trash_result = {'ok': True, 'count': len(entries), 'entries': entries}
            elif args.trash_action == 'restore':
                trash_result = safe_trash.trash_restore(args.identifier, destination=args.dest or None)
            elif args.trash_action == 'empty':
                trash_result = safe_trash.trash_empty()
            elif args.trash_action == 'snapshot':
                trash_result = safe_trash.create_file_snapshot(args.path)
            elif args.trash_action == 'undo':
                trash_result = safe_trash.undo_file_snapshot(args.path)
            else:
                return 1
            print(json.dumps(trash_result, indent=2))
            return 0 if trash_result.get('ok') else 1
        except (safe_trash.SafeTrashError, OSError, ValueError) as exc:
            print(f'Trash error: {exc}', file=sys.stderr)
            return 1

    elif args.command == 'package':
        from . import package_mgr
        if args.pkg_action == 'grants':
            print(json.dumps(package_mgr.grant_status(), indent=2))
            return 0
        if args.pkg_action == 'search':
            package_result = package_mgr.search_packages(args.query)
            print(json.dumps(package_result, indent=2))
            return 0 if package_result.get('ok') else 1
        if args.pkg_action == 'info':
            package_result = package_mgr.package_info(args.name)
            print(json.dumps(package_result, indent=2))
            return 0 if package_result.get('ok') else 1
        if args.pkg_action == 'list':
            package_result = package_mgr.list_installed_packages(args.query)
            print(json.dumps(package_result, indent=2))
            return 0 if package_result.get('ok') else 1
        return 1

    elif args.command == 'appimage':
        from . import appimage
        if args.ai_action == 'info':
            image_result = appimage.appimage_info(args.path)
            print(json.dumps(image_result, indent=2))
            return 0 if image_result.get('ok') else 1
        if args.ai_action == 'extract':
            image_result = appimage.appimage_extract(
                args.path,
                target_dir=args.target_dir or None,
                create_desktop_entry=not args.no_desktop,
            )
            print(json.dumps(image_result, indent=2))
            return 0 if image_result.get('ok') else 1
        return 1

    elif args.command == 'intent':
        from .nlu import NLUEngine
        phrase = ' '.join(args.text)
        resolved = NLUEngine.resolve_local_command(phrase)
        if resolved is None:
            print(json.dumps({'ok': False, 'phrase': phrase, 'resolved': None}))
            return 1
        tool, tool_args = resolved
        if not args.do_exec:
            print(json.dumps({'ok': True, 'phrase': phrase, 'tool': tool, 'args': tool_args}))
            return 0
        res = Executor(config).call(tool, tool_args)
        print(res.as_tool_result())
        return 0 if res.ok else 1
        return 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
