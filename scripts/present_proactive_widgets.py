#!/usr/bin/env python3
"""Present proactive inbox cards as native JARVIS widgets.

This script reads the proactive inbox and presents each ready card as a native widget
through the WidgetStore, with appropriate actions (dismiss, snooze, view source, etc.).
"""
import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from memory.proactive.runtime import ProactiveRuntime, default_root
from widgets.store import WidgetStore, make_native_widget, validate


def card_to_widget(card: dict, runtime: ProactiveRuntime) -> tuple[str, str, dict]:
    """Convert a proactive card to native widget data (using 'text' kind with actions)."""
    card_id = card["id"]
    card_kind = card["kind"]
    title = card["title"]
    what = card["what_changed"]
    why = card["why_it_matters"]
    citations = card.get("citations", [])
    source_id = card.get("source_id")

    widget_id = f"proactive-{card_id[:16]}"

    # Build actions based on card type
    short_id = card_id[:8]
    actions = [
        {"label": "Dismiss", "action": f"dismiss:{short_id}", "primary": False},
        {"label": "Snooze 30m", "action": f"snooze:{short_id}:1800", "primary": False},
    ]

    if source_id:
        actions.append({"label": "View Source", "action": f"src:{source_id[:16]}", "primary": True})

    # Format text based on card kind
    if card_kind in ("battery_low", "battery_critical", "battery_full"):
        # Extract percent from citations or entity_id
        percent = 0
        for cite in citations:
            if isinstance(cite, dict) and "percent" in cite:
                percent = cite["percent"]
                break
        if not percent and "entity_id" in card:
            try:
                percent = int(card["entity_id"].split("-")[1])
            except (ValueError, IndexError):
                pass

        if card_kind == "battery_critical":
            icon = "🔴"
            level = "CRITICAL"
        elif card_kind == "battery_low":
            icon = "🟡"
            level = "LOW"
        else:
            icon = "🟢"
            level = "FULL"

        text = f"{icon} Battery {level}: {percent}%\n\n{what}\n\n{why}"

    elif card_kind == "reminder":
        text = f"⏰ Reminder: {what}\n\n{why}"
        actions.insert(1, {"label": "Snooze 1h", "action": f"snooze:{short_id}:3600", "primary": False})

    elif card_kind == "schedule":
        text = f"📅 Schedule: {what}\n\n{why}"
        actions.insert(1, {"label": "Snooze 15m", "action": f"snooze:{short_id}:900", "primary": False})
        actions.insert(2, {"label": "Snooze 1h", "action": f"snooze:{short_id}:3600", "primary": False})
        actions.append({"label": "Open Calendar", "action": f"cal:{short_id}", "primary": False})

    elif card_kind == "study_progress":
        text = f"📚 Study Progress: {what}\n\n{why}"
        actions.append({"label": "Update Progress", "action": f"study:{short_id}", "primary": False})

    elif card_kind in ("battery_critical", "battery_low", "battery_full"):
        # Fallback (should be caught above)
        percent = 0
        for cite in citations:
            if isinstance(cite, dict) and "percent" in cite:
                percent = cite["percent"]
                break
        text = f"🔋 Battery: {percent}%\n\n{what}\n\n{why}"

    else:
        text = f"{what}\n\n{why}"

    # Use 'text' kind which supports 'text' and 'actions' fields
    widget_kind = "text"
    data = {
        "text": text,
        "actions": actions,
    }

    return widget_id, widget_kind, title, data


def present_proactive_cards(reopen: bool = False) -> int:
    """Read proactive inbox and present cards as native widgets."""
    runtime = ProactiveRuntime(default_root())
    store = WidgetStore()

    # Get ready cards from inbox
    inbox = runtime.inbox()
    if not inbox:
        print("No proactive cards to present")
        return 0

    presented = 0
    for card in inbox:
        if card["status"] != "ready":
            continue

        try:
            widget_id, widget_kind, title, data = card_to_widget(card, runtime)

            # Validate and present
            validate(widget_kind, data)
            # Increment revision if card was previously dismissed or mounted to allow reopen
            store.load()  # refresh state
            marker = store.state.get("dismissed", {}).get(f"id:{widget_id}")
            previous = store.state.get("versions", {}).get(f"id:{widget_id}")
            base_rev = 0
            if marker:
                base_rev = max(base_rev, marker["revision"])
            if previous:
                base_rev = max(base_rev, previous["revision"])
            revision = base_rev + 1
            
            candidate = make_native_widget(
                widget_kind, title, data,
                widget_id=widget_id,
                expires_seconds=3600,  # 1 hour
                revision=revision,
                reopen=True,
                presentation="floating",
            )
            result = store.present(candidate)
            if result.get("ok") and result.get("status") == "presented":
                presented += 1
                print(f"✓ Presented {widget_id} ({widget_kind}): {title}")
            else:
                print(f"✗ Failed to present {widget_id}: {result}")

        except Exception as e:  # noqa: BLE001  # Isolate per-card presentation failures.
            print(f"✗ Error presenting card {card['id']}: {e}")

    print(f"\nPresented {presented} proactive cards as native widgets")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Present proactive cards as native widgets")
    parser.add_argument("--reopen", action="store_true", help="Reopen dismissed cards")
    args = parser.parse_args()

    sys.exit(present_proactive_cards(reopen=args.reopen))