"""Durable, draft-first YouTube production workflow owned by JARVIS."""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import re
import tempfile
import uuid
from datetime import date, datetime
from functools import wraps
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from foundation.timezones import default_timezone

from . import planning, sponsorship

FORMATS = frozenset({"short", "weekly_update"})
LANGUAGES = frozenset({"te", "te-en-metadata"})
REVIEW_STATES = frozenset({"review_required", "changes_requested"})
EPISODE_ID = re.compile(r"episode_[0-9]{8}_[a-f0-9]{8}")


class YouTubeProductionError(ValueError):
    pass


def _episode_mutation(method):
    @wraps(method)
    def locked(self, episode_id, *args, **kwargs):
        from control.guardian import check_action

        check_action(f"youtube_production_{method.__name__}", {"episode_id": episode_id})
        path = self._path(episode_id)
        if not path.is_file():
            raise YouTubeProductionError("Episode not found")
        lock_path = path.with_suffix(".lock")
        fd = os.open(lock_path, os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return method(self, episode_id, *args, **kwargs)
    return locked


class YouTubeProductionDepartment:
    def __init__(self, state_dir: Path | None = None):
        state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        self.state_dir = state_dir or state_home / "jarvis/youtube-production"
        self.episodes_dir = self.state_dir / "episodes"
        self.episodes_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

    def create_brief(self, topic: str, *, format: str = "short",
                     audience: str = "Telugu AI builders", language: str = "te",
                     goal: str = "Explain the latest JARVIS development") -> dict[str, Any]:
        topic = topic.strip()
        if not topic or len(topic) > 300:
            raise YouTubeProductionError("Topic must contain 1 to 300 characters")
        if format not in FORMATS or language not in LANGUAGES:
            raise YouTubeProductionError("Unsupported format or language")
        now = self._now()
        episode = {
            "episode_id": f"episode_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}",
            "status": "idea",
            "stage": "idea",
            "revision": 0,
            "brief": {"topic": topic, "format": format, "audience": audience.strip()[:200],
                      "language": language, "goal": goal.strip()[:500]},
            "agents": {}, "draft": None, "approval": None,
            "created_at": now, "updated_at": now,
        }
        self._write(episode)
        return self._summary(episode)

    @_episode_mutation
    def stage_draft(self, episode_id: str, *, script: str, title: str,
                    description: str, sources: list[str], storyboard: list[str],
                    thumbnail_prompt: str = "", gemini_prompt: str = "",
                    review_notes: str = "", expected_update: str | None = None) -> dict[str, Any]:
        episode = self._read(episode_id)
        if expected_update is not None and episode["updated_at"] != expected_update:
            raise YouTubeProductionError("Episode changed during draft preparation")
        if episode["status"] not in {"idea", "researched", "scripted", "planned", "changes_requested"}:
            raise YouTubeProductionError(f"Cannot stage a draft from {episode['status']}")
        cleaned_sources = [item.strip() for item in sources if isinstance(item, str) and item.strip()]
        cleaned_storyboard = [item.strip() for item in storyboard if isinstance(item, str) and item.strip()]
        if not script.strip() or not title.strip() or not description.strip():
            raise YouTubeProductionError("Script, title, and description are required")
        if not cleaned_sources or not cleaned_storyboard:
            raise YouTubeProductionError("At least one source and storyboard scene are required")
        draft = {
            "script": script.strip(), "title": title.strip(), "description": description.strip(),
            "sources": cleaned_sources, "storyboard": cleaned_storyboard,
            "thumbnail_prompt": thumbnail_prompt.strip(), "video_path": None,
            "audience_setting": None, "target_channel": None,
            "gemini_prompt": gemini_prompt.strip(), "review_notes": review_notes.strip(),
            "revision": episode["revision"] + 1,
        }
        draft["review_hash"] = self._review_hash(draft)
        episode.update(status="review_required", draft=draft, approval=None,
                       revision=int(episode.get("revision", 0)) + 1, updated_at=self._now())
        episode["agents"] = {
            "Fact and Rights Reviewer": "review_required",
            "Quality Reviewer": "review_required", "Approval Manager": "waiting",
        }
        self._write(episode)
        return self.review_package(episode_id)

    def review_package(self, episode_id: str) -> dict[str, Any]:
        episode = self._read(episode_id)
        if not episode.get("draft"):
            raise YouTubeProductionError("Episode does not have a staged draft")
        return {**self._summary(episode), "brief": episode["brief"], "draft": episode["draft"],
                "agents": episode["agents"], "approval": episode["approval"]}

    def pending_reviews(self) -> dict[str, Any]:
        reviews = []
        for path in sorted(self.episodes_dir.glob("episode_*.json")):
            if not EPISODE_ID.fullmatch(path.stem):
                continue
            try:
                episode = self._read(path.stem)
            except YouTubeProductionError:
                continue
            if episode.get("status") in REVIEW_STATES:
                reviews.append(self._summary(episode))
        return {"status": "completed", "pending_count": len(reviews), "episodes": reviews}

    @_episode_mutation
    def request_changes(self, episode_id: str, feedback: str) -> dict[str, Any]:
        episode = self._read(episode_id)
        if episode["status"] != "review_required" or not feedback.strip():
            raise YouTubeProductionError("A staged review and feedback are required")
        episode.update(status="changes_requested", approval=None, updated_at=self._now())
        episode["review_feedback"] = feedback.strip()[:2000]
        episode["agents"]["Approval Manager"] = "changes_requested"
        self._write(episode)
        return self._summary(episode)

    @_episode_mutation
    def approve(self, episode_id: str, review_hash: str) -> dict[str, Any]:
        episode = self._read(episode_id)
        if episode["status"] != "review_required" or not episode.get("draft"):
            raise YouTubeProductionError("Only a staged review can be approved")
        actual = episode["draft"]["review_hash"]
        if (not re.fullmatch(r"[a-f0-9]{64}", review_hash)
                or not hmac.compare_digest(review_hash, actual)
                or not hmac.compare_digest(self._review_hash(episode["draft"]), actual)):
            raise YouTubeProductionError("Approval does not match the current reviewed draft")
        episode["status"] = "approved"
        episode["approval"] = {"review_hash": actual, "approved_at": self._now(),
                               "publishing_enabled": False}
        episode["agents"]["Approval Manager"] = "approved"
        episode["updated_at"] = self._now()
        self._write(episode)
        return {**self._summary(episode), "publishing_enabled": False,
                "message": "Draft approved. Publishing remains disabled in the draft-only release."}

    def status(self, episode_id: str) -> dict[str, Any]:
        return self._summary(self._read(episode_id))

    @staticmethod
    def _today() -> date:
        return datetime.now(ZoneInfo(default_timezone())).date()

    def _blockers(self, episode: dict) -> list[str]:
        draft, approval = episode["draft"], episode["approval"]
        approved = (episode["status"] == "approved" and draft and approval
                    and approval["review_hash"] == draft["review_hash"] == self._review_hash(draft))
        return planning.blockers(episode, bool(approved))

    def report(self, cadence_days: int | None = None) -> dict:
        if cadence_days is None:
            cadence_days = int(os.getenv("UPLOAD_CADENCE_DAYS", "3"))
        if type(cadence_days) is not int or not 1 <= cadence_days <= 365:
            raise YouTubeProductionError("Upload cadence must be 1–365 days")
        episodes = []
        for path in sorted(self.episodes_dir.glob("episode_*.json")):
            if not EPISODE_ID.fullmatch(path.stem):
                continue
            try:
                episode = self._read(path.stem)
            except YouTubeProductionError:
                continue
            reasons = self._blockers(episode)
            episodes.append({**self._summary(episode), "topic": episode["brief"]["topic"],
                             "blockers": reasons, "ready_for_publication": not reasons,
                             **{key: episode.get(key) for key in (
                                 "target_date", "published_on", "estimated_minutes", "actual_minutes",
                                 "history", "suggestions", "commitments", "invoices")}})
        return planning.forecast(episodes, self._today(), cadence_days)

    def _save(self, episode: dict) -> dict:
        episode["updated_at"] = self._now()
        self._write(episode)
        return self._summary(episode)

    @_episode_mutation
    def plan(self, episode_id: str, target_date: str, estimated_minutes: int | None = None) -> dict:
        episode = self._read(episode_id)
        if episode["stage"] in ("scheduled", "published", "analysis"):
            raise YouTubeProductionError("Cannot replan a scheduled or published episode")
        if estimated_minutes is not None:
            if type(estimated_minutes) is not int or estimated_minutes < 1:
                raise YouTubeProductionError("Estimate must be positive minutes")
            episode["estimated_minutes"] = estimated_minutes
        episode["target_date"] = sponsorship.day(target_date)
        return self._save(episode)

    @_episode_mutation
    def advance(self, episode_id: str, stage: str, evidence: str, minutes: int | None = None,
                published_on: str | None = None) -> dict:
        """Record owner-observed work, including external publication. Never call YouTube."""
        episode = self._read(episode_id)
        previous = episode["stage"]
        index = planning.STAGES.index(previous) + 1
        if index >= len(planning.STAGES) or planning.STAGES[index] != stage:
            raise YouTubeProductionError(f"Invalid production transition from {previous}")
        if stage in ("scheduled", "published") and (reasons := self._blockers(episode)):
            raise YouTubeProductionError("Publication blocked: " + ", ".join(reasons))
        if minutes is not None:
            if type(minutes) is not int or minutes < 0:
                raise YouTubeProductionError("Actual minutes cannot be negative")
            episode["actual_minutes"] = episode.get("actual_minutes", 0) + minutes
        event = {"from": previous, "to": stage, "evidence": sponsorship.field(evidence),
                 "minutes": minutes, "recorded_at": self._now()}
        if stage == "published":
            if not published_on or sponsorship.day(published_on) > self._today().isoformat():
                raise YouTubeProductionError("Supply the actual publication date, not a future date")
            episode["published_on"] = published_on
            for item in episode["commitments"].values():
                if item["kind"] == "publication":
                    item["completed"] = event
        elif published_on is not None:
            raise YouTubeProductionError("Publication date only applies to the published stage")
        episode["stage"] = stage
        episode["history"].append(event)
        return self._save(episode)

    @_episode_mutation
    def import_sponsor(self, episode_id: str, sponsor: str, source: str, text: str, *,
                       owner_authorized: bool = False) -> dict:
        if owner_authorized is not True:
            raise PermissionError("Import requires explicitly owner-authorized text")
        episode = self._read(episode_id)
        items = sponsorship.extract(text, sponsor, source, self._now())
        fresh = [item for key, item in items.items()
                 if key not in episode["suggestions"] and key not in episode["commitments"]]
        if fresh:
            episode["suggestions"].update({item["id"]: item for item in fresh})
            self._save(episode)
        return {"episode_id": episode_id, "suggestions": fresh, "duplicates": len(items) - len(fresh)}

    @_episode_mutation
    def commit_delivery(self, episode_id: str, *, item_id: str | None = None, sponsor: str = "",
                        description: str = "", due: str | None = None, kind: str | None = None,
                        depends_on: tuple[str, ...] = ()) -> dict:
        episode = self._read(episode_id)
        if episode["stage"] in ("scheduled", "published", "analysis"):
            raise YouTubeProductionError("Cannot change terms after scheduling")
        confirmed = episode["commitments"]
        if item_id is not None:
            item = episode["suggestions"].pop(item_id, None)
            if not item or item["status"] != "suggested":
                raise YouTubeProductionError("Unknown or already reviewed suggestion")
            item["suggested_due"] = item["due"]
            due = item["due"] if due is None else due
        else:
            item = {"id": uuid.uuid4().hex[:16], "sponsor": sponsorship.field(sponsor),
                    "description": sponsorship.field(description), "source": "owner", "kind": "deliverable"}
        if kind is not None:
            item["kind"] = kind
        if item["kind"] not in sponsorship.KINDS:
            raise YouTubeProductionError("Unknown deliverable kind")
        # Only already-confirmed prerequisites can be linked, so cycles cannot be introduced.
        if any(key not in confirmed or confirmed[key]["kind"] == "publication" for key in depends_on):
            raise YouTubeProductionError("Dependencies must be existing pre-publication commitments")
        if due is None:
            raise YouTubeProductionError("A due date is required")
        item.update(status="confirmed", confirmed_at=self._now(), due=sponsorship.day(due),
                    depends_on=list(dict.fromkeys(depends_on)))
        confirmed[item["id"]] = item
        if episode["status"] in ("approved", "review_required"):
            episode.update(status="changes_requested", approval=None,
                           review_feedback="Review the changed sponsorship requirements.")
            episode["agents"]["Approval Manager"] = "changes_requested"
        self._save(episode)
        return item

    @_episode_mutation
    def complete(self, episode_id: str, item_id: str, evidence: str) -> dict:
        episode = self._read(episode_id)
        items = episode["commitments"]
        item = items.get(item_id)
        if not item or item["kind"] == "publication" or item.get("completed"):
            raise YouTubeProductionError("Expected an open pre-publication commitment")
        if any(not items[key].get("completed") for key in item["depends_on"]):
            raise YouTubeProductionError("Complete the dependencies first")
        item["completed"] = {"evidence": sponsorship.field(evidence), "recorded_at": self._now()}
        self._save(episode)
        return item

    @_episode_mutation
    def invoice(self, episode_id: str, item_id: str, reference: str, due: str) -> dict:
        episode = self._read(episode_id)
        reference = sponsorship.field(reference)
        if item_id not in episode["commitments"] or reference in episode["invoices"]:
            raise YouTubeProductionError("Expected a confirmed commitment and a new invoice reference")
        invoice = {"reference": reference, "item_id": item_id, "due": sponsorship.day(due),
                   "recorded_at": self._now(), "payment": None}
        episode["invoices"][reference] = invoice
        self._save(episode)
        return invoice

    @_episode_mutation
    def confirm_payment(self, episode_id: str, reference: str, received_on: str, evidence: str) -> dict:
        episode = self._read(episode_id)
        reference = sponsorship.field(reference)
        invoice = episode["invoices"].get(reference)
        if not invoice or invoice["payment"] or sponsorship.day(received_on) > self._today().isoformat():
            raise YouTubeProductionError("Expected an unpaid invoice and a non-future receipt date")
        invoice["payment"] = {"received_on": received_on, "evidence": sponsorship.field(evidence),
                              "confirmed_at": self._now(), "source": "owner"}
        self._save(episode)
        return invoice

    def reply(self, episode_id: str, item_id: str) -> dict:
        episode = self._read(episode_id)
        item = episode["suggestions"].get(item_id)
        if not item or item["status"] != "suggested":
            raise YouTubeProductionError("Expected an imported open suggestion")
        risks = [row for row in self.report()["recommendations"] if row["episode_id"] == episode_id
                 and (row["item_id"] == item_id and row["code"] == "proposal_conflict"
                      or row["code"] in ("cadence_conflict", "insufficient_time", "dependency_conflict"))]
        return {"episode_id": episode_id, "item_id": item_id, "source": item["source"],
                "draft": sponsorship.draft_reply(item, bool(risks)), "conflicts": risks, "sent": False}

    @_episode_mutation
    def dismiss(self, episode_id: str, item_id: str, evidence: str) -> dict:
        episode = self._read(episode_id)
        item = episode["suggestions"].get(item_id)
        if not item or item["status"] != "suggested":
            raise YouTubeProductionError("Expected an imported open suggestion")
        item.update(status="dismissed", evidence=sponsorship.field(evidence), dismissed_at=self._now())
        self._save(episode)
        return item

    def draft_context(self, episode_id: str) -> dict[str, Any]:
        episode = self._read(episode_id)
        if episode["status"] not in {"idea", "changes_requested"}:
            raise YouTubeProductionError("Create a brief or request changes before preparing a draft")
        return {"brief": episode["brief"], "feedback": episode.get("review_feedback", ""),
                "previous_draft": episode.get("draft"), "updated_at": episode["updated_at"]}

    def _path(self, episode_id: str) -> Path:
        if not EPISODE_ID.fullmatch(episode_id):
            raise YouTubeProductionError("Invalid episode ID")
        return self.episodes_dir / f"{episode_id}.json"

    def _read(self, episode_id: str) -> dict[str, Any]:
        path = self._path(episode_id)
        if not path.is_file():
            raise YouTubeProductionError("Episode not found")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise YouTubeProductionError("Episode state is unreadable") from error
        if (not isinstance(value, dict) or value.get("episode_id") != episode_id
                or not isinstance(value.get("brief"), dict) or "topic" not in value["brief"]):
            raise YouTubeProductionError("Episode state is invalid")
        value.setdefault("draft", None)
        value.setdefault("approval", None)
        value.setdefault("stage", "idea")
        value.setdefault("history", [])
        for key in ("suggestions", "commitments", "invoices"):
            value.setdefault(key, {})
        return value

    def _write(self, episode: dict[str, Any]) -> None:
        from control.guardian import check_action

        check_action("youtube_production_write", {"episode_id": episode["episode_id"]})
        path = self._path(episode["episode_id"])
        payload = json.dumps(episode, indent=2, ensure_ascii=False) + "\n"
        descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _review_hash(draft: dict[str, Any]) -> str:
        reviewed = {key: draft[key] for key in (
            "script", "title", "description", "sources", "storyboard", "thumbnail_prompt",
            "video_path", "audience_setting", "target_channel")}
        if "revision" in draft:
            reviewed.update({key: draft[key] for key in ("revision", "gemini_prompt", "review_notes")})
        return hashlib.sha256(json.dumps(reviewed, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    @staticmethod
    def _now() -> str:
        return datetime.now(ZoneInfo(default_timezone())).isoformat(timespec="microseconds")

    @staticmethod
    def _summary(episode: dict[str, Any]) -> dict[str, Any]:
        return {key: episode.get(key) for key in (
            "episode_id", "stage", "status", "revision", "created_at", "updated_at")}
