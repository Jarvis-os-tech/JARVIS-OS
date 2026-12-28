"""Manage local production evidence. No command publishes, schedules or sends remotely."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

from . import YouTubeProductionDepartment, planning, sponsorship


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--state-dir", type=Path, help="Default: $XDG_STATE_HOME/jarvis/youtube-production")
    commands = parser.add_subparsers(required=True)

    def command(name, method, help_text, *args, episode=True):
        sub = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        sub.set_defaults(method=method)
        if episode:
            sub.add_argument("episode_id")
        for arg in args:
            sub.add_argument(arg)
        return sub

    command("create", "create_brief", "Create a production brief.", "topic", episode=False)
    command("report", "report", "Show readiness, deadlines and recommendations.", episode=False).add_argument(
        "--cadence-days", type=int, help="Override UPLOAD_CADENCE_DAYS (default 3) for this report")
    command("plan", "plan", "Set a target date (YYYY-MM-DD) and estimated total effort.", "target_date").add_argument(
        "--estimated-minutes", type=int)
    advance = command("advance", "advance", "Record evidence of a completed stage; no remote action.")
    advance.add_argument("stage", choices=planning.STAGES[1:])
    advance.add_argument("--evidence", required=True)
    advance.add_argument("--minutes", type=int, help="Measured minutes in the stage being completed")
    advance.add_argument("--published-on", help="Actual YYYY-MM-DD required when recording publication")
    draft = command("draft", "stage_draft", "Stage a draft for exact-hash review.")
    for arg in ("script", "title", "description"):
        draft.add_argument("--" + arg, required=True)
    draft.add_argument("--source", dest="sources", action="append", required=True)
    draft.add_argument("--scene", dest="storyboard", action="append", required=True)
    draft.add_argument("--thumbnail-prompt", default="")
    command("review", "review_package", "Inspect the staged draft and review hash.")
    command("approve", "approve", "Approve the reviewed draft only.", "review_hash")
    command("request-changes", "request_changes", "Return a staged review for changes.", "feedback")
    shared = command("import-sponsor", "import_sponsor", "Read authorized excerpts from stdin only. "
                     "One 'Deliverable: … | Due: YYYY-MM-DD | Status: …' or 'Publish … by YYYY-MM-DD' per line.")
    shared.add_argument("--owner-authorized", action="store_true", required=True)
    shared.add_argument("--sponsor", required=True)
    shared.add_argument("--source", required=True, help="Owner-supplied thread or document reference")
    command("reply", "reply", "Draft a reply to an imported suggestion without sending.", "item_id")
    command("dismiss", "dismiss", "Dismiss an unconfirmed proposal with a reason.", "item_id", "evidence")
    add = command("add", "commit_delivery", "Record an owner-confirmed sponsor requirement.", "sponsor", "description")
    confirm = command("confirm", "commit_delivery", "Confirm one imported requirement locally.", "item_id")
    for sub in (add, confirm):
        sub.add_argument("--kind", choices=sponsorship.KINDS)
        sub.add_argument("--due", required=sub is add, help="YYYY-MM-DD; required if absent from the excerpt")
        sub.add_argument("--depends-on", action="append", default=[], help="Prerequisite item ID; repeatable")
    command("complete", "complete", "Record completion evidence.", "item_id", "evidence")
    command("invoice", "invoice", "Record an invoice and its due date, not payment.", "item_id", "reference", "due")
    command("confirm-payment", "confirm_payment", "Record an owner-verified receipt, not a promise.",
            "reference", "received_on", "evidence")
    args = vars(parser.parse_args(argv))
    method = args.pop("method")
    try:
        department = YouTubeProductionDepartment(args.pop("state_dir"))
        if method == "import_sponsor":
            args["text"] = sys.stdin.read(sponsorship.MAX_TEXT + 1)
        result = getattr(department, method)(**args)
    except (ValueError, OSError, ZoneInfoNotFoundError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
