"""Shared inventory operations and voice/UI action dispatcher (framework-agnostic)."""
from __future__ import annotations

import json

from .inventory import get_inventory, uid
from .inventory_parts import project_change, report
from .inventory_vision import refine_scan, start_scan
from .projects import WorkspaceError, store

OPERATIONS = {
    "add_stock",
    "adjust_stock",
    "edit_part",
    "edit_lot",
    "undo",
    "match_requirement",
    "reserve",
    "edit_scan",
    "confirm_scan",
    "discard_scan",
}


def change(operation, data, request_id):
    if operation not in OPERATIONS or not isinstance(data, dict) or len(json.dumps(data)) > 100000:
        raise WorkspaceError("Choose a valid inventory change.")
    if operation in {"match_requirement", "reserve"}:
        return project_change(operation, data, request_id)
    if operation == "adjust_stock" and data.get("project_id"):
        store.project(data["project_id"])
    return get_inventory().mutate(operation, data, request_id)


def show_inventory(scan_id=""):
    if scan_id:
        get_inventory().scan(scan_id)
    with store.lock:
        store.view = {"id": uid(), "project_id": store.active(), "view": "inventory", "scan_id": scan_id}
    return {"view": "inventory", "scan_id": scan_id}


def voice_action(name, args):
    if name == "get_inventory":
        snapshot = get_inventory().snapshot(args.get("query", ""))
        return {
            "revision": snapshot["revision"],
            "items": snapshot["items"][:60],
            "total_matches": len(snapshot["items"]),
            "recent_scans": [
                {"id": s["id"], "status": s["status"], "message": s["message"]}
                for s in snapshot["scans"][:5]
            ],
        }
    if name == "get_inventory_scan":
        return get_inventory().scan(args["scan_id"])
    if name == "show_inventory":
        return show_inventory(args.get("scan_id", ""))
    if name == "scan_inventory":
        scan = start_scan(**args)
        show_inventory(scan["id"])
        return scan
    if name == "refine_inventory_scan":
        scan = refine_scan(**args)
        show_inventory(scan["id"])
        return scan
    if name == "get_project_stock":
        result = report(args["project_id"])
        result.pop("display_content", None)
        return result
    if name == "inventory_change":
        try:
            data = json.loads(args["data_json"])
        except (ValueError, TypeError):
            raise WorkspaceError("Supply a JSON object containing the inventory change.") from None
        return change(args["operation"], data, args.get("request_id") or uid())
    raise WorkspaceError("Unknown inventory action.")
