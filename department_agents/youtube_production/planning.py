"""Owner-local dates and evidence-based recommendations; no channel operations."""
from __future__ import annotations

import itertools
from datetime import date, timedelta

STAGES = ("idea", "research", "script", "recording", "editing", "thumbnail", "seo", "approval",
          "scheduled", "published", "analysis")


def blockers(episode: dict, approved: bool) -> list[str]:
    if episode["stage"] in ("published", "analysis"):
        return ["already_published"]
    reasons = []
    if episode["stage"] not in ("approval", "scheduled"):
        reasons.append("production_incomplete")
    if not approved:
        reasons.append("draft_approval_required")
    if not episode.get("target_date"):
        reasons.append("publication_date_missing")
    for item in episode["commitments"].values():
        if item["kind"] != "publication" and not item.get("completed"):
            reasons.append(f"{item['kind']}_pending:{item['id']}")
    return reasons


def forecast(episodes: list[dict], today: date, cadence: int) -> dict:
    now = today.isoformat()
    recommendations = []
    timeline: list[tuple[str, str, bool]] = []
    last_upload: str | None = None
    for episode in episodes:
        eid, stage = episode["episode_id"], episode["stage"]
        target: str | None = episode.get("target_date")
        published: str | None = episode.get("published_on")
        if published:
            last_upload = max(last_upload or published, published)
        event_date = published if isinstance(published, str) else target if isinstance(target, str) else None
        if event_date:
            timeline.append((event_date, eid, bool(published)))

        def recommend(code, deadline, evidence, action, item=None, episode_id=eid):
            recommendations.append({"episode_id": episode_id, "code": code, "by": deadline,
                                    "evidence": evidence, "action": action,
                                    "item_id": item["id"] if item else None})

        if not published:
            if not target:
                recommend("date_missing", None, stage, "Set a target upload date.")
            elif target < now:
                recommend("publication_overdue", target, stage, "Check publication or revise the plan.")
            if stage not in ("approval", "scheduled"):
                recommend("production_incomplete", target, stage, f"Finish {stage} and record the evidence.")
            if "draft_approval_required" in episode["blockers"]:
                recommend("draft_approval_required", target, episode["status"],
                          "Stage a draft or review its exact revision before scheduling.")
            estimate, actual = episode.get("estimated_minutes"), episode.get("actual_minutes")
            insufficient = False
            if estimate and target:
                # Even 24-hour days cannot fit this much work. No invented working-hour budget.
                days = (date.fromisoformat(target) - today).days + 1
                if days > 0 and estimate - (actual or 0) > days * 1440:
                    insufficient = True
                    recommend("insufficient_time", target, f"{estimate} estimated minutes; {actual} recorded",
                              "Reduce scope or negotiate a later publication date.")
            if not insufficient and estimate and actual is not None and actual >= estimate and stage not in ("approval", "scheduled"):
                recommend("effort_overrun", target, f"{actual}/{estimate} minutes; stage {stage}",
                          "Re-estimate remaining work and revisit the deadline.")

        confirmed = episode["commitments"]
        for item in (*episode["suggestions"].values(), *confirmed.values()):
            if item["status"] == "dismissed":
                continue
            due = item["due"]
            if item["status"] == "suggested":
                recommend("reply_review", due, f"{item['sponsor']} · {item['source']}:{item['line']}",
                          "Review the local draft; no reply is recorded.", item)
            if item.get("completed"):
                continue
            if due and ((item["kind"] == "publication" and target and target > due) or due < now):
                code = "proposal_conflict" if item["status"] == "suggested" else (
                    "overdue" if due < now else "publication_conflict")
                recommend(code, due, f"{item['description']} · target {target or 'unset'} · today {now}",
                          "Review timing with the sponsor before committing to a date.", item)
            if item["status"] != "confirmed":
                continue
            for dependency in item["depends_on"]:
                prerequisite = confirmed[dependency]
                if not prerequisite.get("completed"):
                    conflict = prerequisite["due"] > due
                    recommend("dependency_conflict" if conflict else "blocked", due,
                              f"{prerequisite['description']} due {prerequisite['due']} before {item['description']}",
                              "Move the prerequisite earlier." if conflict else "Complete the prerequisite first.", item)
            if item["kind"] != "publication":
                recommend(f"{item['kind']}_pending", min(target, due) if target else due,
                          f"{item['sponsor']} · {item['description']}", "Obtain completion evidence before scheduling.", item)
                if target and due > target:
                    recommend("prerequisite_after_upload", target, f"{item['description']} due {due}",
                              "Confirm earlier availability or move publication.", item)
        for invoice in episode["invoices"].values():
            if not invoice.get("payment"):
                recommend("invoice_overdue" if invoice["due"] < now else "payment_unconfirmed",
                          invoice["due"], invoice["reference"], "Verify receipt before marking this invoice paid.",
                          confirmed[invoice["item_id"]])

    timeline.sort()
    for (before, first, past), (after, second, done) in itertools.pairwise(timeline):
        gap = (date.fromisoformat(after) - date.fromisoformat(before)).days
        if gap < cadence and not (past and done):
            recommendations.append({"episode_id": first if done else second, "code": "cadence_conflict",
                                    "by": before if done else after, "item_id": None,
                                    "evidence": f"{first} {before} / {second} {after}: {gap} days apart",
                                    "action": f"Check the {cadence}-day cadence before accepting another date."})
    next_upload = (date.fromisoformat(last_upload) + timedelta(days=cadence)).isoformat() if last_upload else None
    if next_upload and not any(not done and now <= when <= next_upload for when, _, done in timeline):
        recommendations.append({"episode_id": None, "code": "cadence_gap", "by": next_upload,
                                "item_id": None, "evidence": f"Last recorded upload {last_upload}",
                                "action": "Choose a viable next upload or revise the cadence."})
    recommendations.sort(key=lambda rec: rec["by"] or "9999-12-31")
    return {"today": now, "upload_cadence_days": cadence, "next_upload_target": next_upload,
            "episodes": episodes, "recommendations": recommendations, "publishing_enabled": False}
