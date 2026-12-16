"""CLI entry point for JARVIS OS Control & Information Retrieval Core."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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
    args = parser.parse_args(argv)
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

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
