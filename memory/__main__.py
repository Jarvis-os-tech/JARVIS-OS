"""CLI entrypoint for jarvis-memory (python -m memory)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .bridge import MemoryBridge
from .config import load_config


def cmd_stats(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    status = bridge.status()
    if args.json:
        print(json.dumps(status, indent=2))
    else:
        sm = status.get("structured_memory", {})
        print("=== JARVIS OS Sovereign Memory Status ===")
        print(f"Directory:           {status.get('path', 'N/A')}")
        print(f"Total History:       {status.get('conversation_messages', 0)} messages stored")
        print(f"  • PC Messages:     {status.get('pc_messages', 0)} ({status.get('pc_dir', '')})")
        print(f"  • Mobile Messages: {status.get('mobile_messages', 0)} ({status.get('mobile_dir', '')})")
        print(f"Total Facts:         {status.get('facts', 0)}")
        print(f"Structured Active:   {sm.get('active', 0)}")
        print(f"Structured Total:    {sm.get('total', 0)}")
        print(f"Trash (7-day):       {status.get('trash_count', 0)}")
        print(f"Pending Consent:     {status.get('pending_consent_count', 0)}")
        print(f"Retrieval Engine:    {status.get('retrieval_backend', 'N/A')}")
        print(f"Documents Backend:   {status.get('documents_backend', 'N/A')}")
        print(f"Semantic Retrieval:  {status.get('semantic_status', 'disabled')}")
        print(f"Obsidian Vault:      {status.get('obsidian_vault') or 'Not configured'}")
    return 0


def cmd_search(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    query = " ".join(args.query)
    category = args.category or ("decisions" if args.scope != "user" else "all")
    results = bridge.recall(query=query, limit=args.limit, scope=args.scope, category=category)
    if args.json:
        print(json.dumps(results, indent=2))
        return 0

    facts = results.get("facts", [])
    docs = results.get("documents", [])
    memories = results.get("memories", [])
    conversation = results.get("conversation", [])

    print(
        f"Found {len(facts)} facts, {len(docs)} documents, {len(memories)} structured memories, "
        f"{len(conversation)} conversation turns for '{query}':\n"
    )
    if conversation:
        print("--- Conversation History ---")
        for c in conversation:
            role = c.get("role", "unknown").upper()
            txt = c.get("content", c.get("text", ""))
            print(f"• [{role}] {txt[:200]}")
    if facts:
        print("\n--- Facts ---")
        for f in facts:
            score = f.get("score", "")
            sc_str = f" [score: {score:.3f}]" if isinstance(score, (int, float)) else ""
            print(f"• {f.get('text', '')}{sc_str}")
    if memories:
        print("\n--- Structured Memories ---")
        for m in memories:
            print(f"• [{m.get('kind', 'memory').upper()} {m['memory_id']}] {m.get('text', '')}")
    if docs:
        print("\n--- Documents ---")
        for d in docs:
            print(f"• {d.get('path', '')}: {d.get('snippet', '')[:100]}...")
    return 0


def cmd_history(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    query = " ".join(args.query) if getattr(args, "query", None) else ""
    device = getattr(args, "device", None)
    clean_device = None if not device or device == "all" else device
    turns = bridge.recall_history(query=query, limit=args.limit, device=clean_device)
    if args.json:
        print(json.dumps(turns, indent=2))
        return 0
    dev_title = f" [{clean_device.upper()}]" if clean_device else ""
    print(f"=== Continuous Conversation History{dev_title} ({len(turns)} turns) ===")
    for turn in turns:
        dev = turn.get("device", "pc").upper()
        role = turn.get("role", "unknown").upper()
        content = turn.get("content", turn.get("text", ""))
        print(f"[{dev} | {role}]: {content}\n")
    return 0


def cmd_store(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    text = " ".join(args.text)
    res = bridge.remember(
        text=text,
        category=args.category,
        scope=args.scope,
        approved=bool(args.approve),
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        status = res.get("status", "saved")
        if res.get("status") == "confirmation_required":
            print(
                f"Consent required [{res.get('reason')}]: event_id={res.get('event_id')} "
                f"(expires {res.get('expires_at')}). Run: jarvis-memory consent approve {res.get('event_id')} --scope {args.scope}"
            )
        elif res.get("quarantined"):
            print(f"Warning: memory input was rejected/quarantined ({res.get('reason', 'untrusted')}).")
        else:
            print(f"Memory recorded [{status}]: {res['memory_id']}")
    return 1 if res.get("quarantined") else 0


def cmd_inspect(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    print(json.dumps(bridge.inspect(args.memory_id, scope=args.scope), indent=2))
    return 0


def cmd_correct(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    result = bridge.correct(args.memory_id, " ".join(args.text), reason=args.reason, scope=args.scope)
    print(json.dumps(result, indent=2))
    return 0


def cmd_export(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    result = bridge.export_decisions(args.path, scope=args.scope)
    print(json.dumps(result, indent=2))
    return 0


def cmd_erase(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    target = " ".join(args.target)
    res = bridge.erase(target, scope=args.scope, purge=bool(args.purge))
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"{res.get('operation', 'ERASED')}: {res.get('memory_id', target)} ({res.get('message', '')})")
    return 0


def cmd_trash(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    action = args.action
    if action == "list":
        res = bridge.trash(scope=args.scope, limit=args.limit)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"=== 7-Day Memory Trash ({len(res)} items) ===")
            for item in res:
                print(f"• {item['memory_id']} (v{item['version']}, purge {item['purge_after']}): {item['text']}")
        return 0
    if not args.memory_id:
        print("Error: memory_id is required for restore/purge/edit", file=sys.stderr)
        return 2
    if action == "restore":
        res = bridge.restore(args.memory_id, scope=args.scope)
    elif action == "purge":
        res = bridge.purge(args.memory_id, scope=args.scope)
    elif action == "edit":
        res = bridge.edit_trash(args.memory_id, " ".join(args.text), scope=args.scope)
    else:
        return 2
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(json.dumps(res, indent=2))
    return 0


def cmd_consent(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    action = args.action
    if action == "list":
        res = bridge.pending_consent(scope=args.scope)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"=== Pending Consent ({len(res)}) ===")
            for item in res:
                print(f"• {item['event_id']} [{item['reason']}] (expires {item['expires_at']}): {item['text']}")
        return 0
    if not args.event_id:
        print("Error: event_id is required for approve/deny", file=sys.stderr)
        return 2
    res = bridge.approve_consent(args.event_id, allow=(action == "approve"), scope=args.scope)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(json.dumps(res, indent=2))
    return 0


def cmd_maintain(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    res = bridge.maintain()
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"Maintenance complete: purged_trash={res['purged_trash']}, expired_consent={res['expired_consent']}")
    return 0


def cmd_capture(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    action = args.action
    if action == "status":
        res = bridge.capture_status()
    elif action == "pause":
        res = bridge.pause_capture()
    elif action == "resume":
        res = bridge.resume_capture()
    elif action == "private":
        if not args.session_id:
            print("Error: session_id is required for private", file=sys.stderr)
            return 2
        res = bridge.mark_private_session(args.session_id)
    else:
        return 2
    print(json.dumps(res, indent=2))
    return 0


def cmd_highlights(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    res = bridge.daily_highlights(day=args.day, use_nim=not args.local_only)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"=== Daily Highlights ({res.get('day')}) [{res.get('status')}] ===")
        for item in res.get("highlights", []):
            print(f"• [{item.get('kind')}] {item.get('summary')} (sources: {', '.join(item.get('sources', []))})")
    return 0


def cmd_sync(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    vault = args.vault or bridge.config.obsidian_vault
    if not vault:
        print("Error: No Obsidian vault configured. Specify --vault <path> or set in config.")
        return 1
    if not Path(vault).expanduser().is_dir():
        error = f"Obsidian vault must be an existing directory: {vault}"
        if args.json:
            print(json.dumps({"status": "ERROR", "error": error}))
        else:
            print(f"Error: {error}", file=sys.stderr)
        return 1
    res = bridge.sync_obsidian(vault_dir=vault)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"Obsidian sync complete: {res.get('status', 'synced')}")
    return 0


def cmd_clear(bridge: MemoryBridge, args: argparse.Namespace) -> int:
    res = bridge.clear()
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"Memory cleared: {res.get('removed_facts', 0)} facts, "
            f"{res.get('removed_memories', 0)} structured memories removed."
        )
    return 0


def cmd_mcp(bridge: MemoryBridge, forward_args: list[str]) -> int:
    from .mcp_server import main as run_mcp

    forward = list(forward_args)
    if "--help" not in forward and "-h" not in forward:
        if "--database" not in forward and not any(a.startswith("--database=") for a in forward):
            forward.extend(["--database", str(bridge.root / "knowledge.db")])
        if "--client-id" not in forward and not any(a.startswith("--client-id=") for a in forward):
            forward.extend(["--client-id", "local-cli"])
        if "--read-scope" not in forward and not any(a.startswith("--read-scope=") for a in forward):
            forward.extend(["--read-scope", "shared:default"])
    return run_mcp(forward)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="jarvis-memory",
        description="JARVIS OS Sovereign Memory Management CLI",
    )
    parser.add_argument("--config", "-c", type=str, help="Path to config file")
    parser.add_argument("--json", action="store_true", help="Format output as JSON")

    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    subparsers.add_parser("stats", help="Show memory storage and statistics").set_defaults(func=cmd_stats)
    subparsers.add_parser("status", help="Alias for stats").set_defaults(func=cmd_stats)

    search_p = subparsers.add_parser("search", help="Search memory using hybrid retrieval")
    search_p.add_argument("query", nargs="+", help="Query string")
    search_p.add_argument("--limit", "-n", type=int, default=10, help="Max results to return")
    search_p.add_argument("--category", help="Defaults to decisions for projects, all for user")
    search_p.add_argument("--scope", default="user")
    search_p.set_defaults(func=cmd_search)

    hist_p = subparsers.add_parser("history", help="Show continuous conversation history")
    hist_p.add_argument("query", nargs="*", default=[], help="Optional filter string")
    hist_p.add_argument("--limit", "-n", type=int, default=20, help="Max turns to return")
    hist_p.add_argument("--device", "-d", choices=["all", "pc", "mobile"], default="all")
    hist_p.set_defaults(func=cmd_history)

    conv_p = subparsers.add_parser("conversations", help="Alias for history")
    conv_p.add_argument("query", nargs="*", default=[], help="Optional filter string")
    conv_p.add_argument("--limit", "-n", type=int, default=20, help="Max turns to return")
    conv_p.add_argument("--device", "-d", choices=["all", "pc", "mobile"], default="all")
    conv_p.set_defaults(func=cmd_history)

    store_p = subparsers.add_parser("store", help="Store a fact in memory")
    store_p.add_argument("text", nargs="+", help="Fact text to store")
    store_p.add_argument("--category", default="auto")
    store_p.add_argument("--scope", default="user")
    store_p.add_argument("--approve", action="store_true", help="Explicitly approve sensitive memory storage")
    store_p.set_defaults(func=cmd_store)

    inspect_p = subparsers.add_parser("inspect", help="Inspect a confirmed project decision and its history")
    inspect_p.add_argument("memory_id")
    inspect_p.add_argument("--scope", required=True, help="project:NAME")
    inspect_p.set_defaults(func=cmd_inspect)

    correct_p = subparsers.add_parser("correct", help="Supersede a current memory by ID")
    correct_p.add_argument("memory_id")
    correct_p.add_argument("text", nargs="+", help="Replacement text")
    correct_p.add_argument("--scope", default="user")
    correct_p.add_argument("--reason", default="")
    correct_p.set_defaults(func=cmd_correct)

    export_p = subparsers.add_parser("export", help="Export current non-sensitive confirmed project decisions")
    export_p.add_argument("path", help="New JSON file (will not overwrite)")
    export_p.add_argument("--scope", required=True, help="project:NAME")
    export_p.set_defaults(func=cmd_export)

    erase_p = subparsers.add_parser("erase", help="Soft-delete a memory into 7-day trash (or --purge)")
    erase_p.add_argument("target", nargs="+", help="Memory ID or exact text")
    erase_p.add_argument("--scope", default="user")
    erase_p.add_argument("--purge", action="store_true", help="Permanently delete immediately")
    erase_p.set_defaults(func=cmd_erase)

    trash_p = subparsers.add_parser("trash", help="Inspect, restore, edit, or purge 7-day trash")
    trash_p.add_argument("action", nargs="?", default="list", choices=["list", "restore", "purge", "edit"])
    trash_p.add_argument("memory_id", nargs="?", default="")
    trash_p.add_argument("text", nargs="*", default=[])
    trash_p.add_argument("--limit", "-n", type=int, default=50)
    trash_p.add_argument("--scope", default="user")
    trash_p.set_defaults(func=cmd_trash)

    consent_p = subparsers.add_parser("consent", help="Manage pending sensitive-memory consent queue")
    consent_p.add_argument("action", nargs="?", default="list", choices=["list", "approve", "deny"])
    consent_p.add_argument("event_id", nargs="?", default="")
    consent_p.add_argument("--scope", default="user")
    consent_p.set_defaults(func=cmd_consent)

    subparsers.add_parser("maintain", help="Purge expired 7-day trash and expired consent items").set_defaults(func=cmd_maintain)

    cap_p = subparsers.add_parser("capture", help="Control memory capture pause/resume/private sessions")
    cap_p.add_argument("action", nargs="?", default="status", choices=["status", "pause", "resume", "private"])
    cap_p.add_argument("session_id", nargs="?", default="")
    cap_p.set_defaults(func=cmd_capture)

    hl_p = subparsers.add_parser("highlights", help="Generate or view NIM daily highlights")
    hl_p.add_argument("--day", default=None, help="Calendar date YYYY-MM-DD")
    hl_p.add_argument("--local-only", action="store_true", help="Use local extractive highlights without NIM")
    hl_p.set_defaults(func=cmd_highlights)

    sync_p = subparsers.add_parser("sync", help="Sync memory notes with Obsidian vault")
    sync_p.add_argument("--vault", type=str, help="Path to Obsidian vault")
    sync_p.set_defaults(func=cmd_sync)

    subparsers.add_parser("clear", help="Clear all stored memory facts and structured knowledge").set_defaults(func=cmd_clear)

    mcp_p = subparsers.add_parser("mcp", help="Run Model Context Protocol stdio server", add_help=False)
    mcp_p.add_argument("mcp_args", nargs=argparse.REMAINDER)

    proactive_p = subparsers.add_parser("proactive", help="Manage proactive goals, slots, cards, and inbox", add_help=False)
    proactive_p.add_argument("proactive_args", nargs=argparse.REMAINDER)

    raw_argv = list(sys.argv[1:] if argv is None else argv)
    passthrough_cmd: str | None = None
    passthrough_tail: list[str] = []
    prefix_args: list[str] = []
    i = 0
    while i < len(raw_argv):
        tok = raw_argv[i]
        if tok in ("-c", "--config") and i + 1 < len(raw_argv):
            prefix_args.extend([tok, raw_argv[i + 1]])
            i += 2
            continue
        if tok.startswith("--config=") or tok == "--json":
            prefix_args.append(tok)
            i += 1
            continue
        if tok in ("mcp", "proactive"):
            passthrough_cmd = tok
            passthrough_tail = raw_argv[i + 1 :]
        break

    if passthrough_cmd == "proactive":
        from .proactive.cli import main as proactive_main

        return proactive_main(passthrough_tail)

    if passthrough_cmd == "mcp":
        args = parser.parse_args([*prefix_args, "mcp"])
    else:
        args = parser.parse_args(raw_argv)
        if not args.command:
            parser.print_help()
            return 0

    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    shared_config = config_home / "jarvis-voice" / "config.toml"
    config_path = args.config or (shared_config if shared_config.is_file() else None)
    cfg = load_config(config_path)
    bridge = MemoryBridge(cfg.memory)

    try:
        if args.command == "mcp":
            return cmd_mcp(bridge, passthrough_tail)
        bridge.start()
        return args.func(bridge, args)
    except (ValueError, OSError) as error:
        if args.json:
            print(json.dumps({"status": "ERROR", "error": str(error)}))
        else:
            print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        bridge.close()


if __name__ == "__main__":
    sys.exit(main())
