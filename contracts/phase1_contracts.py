"""Validated Phase 1 records and read-only task admission; never admin authority."""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, ValidationError

SCHEMA_VERSION = 1
_SCHEMA = json.loads(Path(__file__).with_name("phase1-contracts.json").read_text())
_RECORD_NAMES = ("Observation", "KnowledgeClaim", "Task", "Gap", "ActionIntent", "ExecutionOutcome")
_VALIDATORS = {
    name: Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": _SCHEMA["$defs"]})
    for name in _RECORD_NAMES
}


def decode_plan(raw: str):
    """Reject duplicate keys, non-finite numbers and oversized untrusted plans."""
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate task field")
            result[key] = value
        return result

    try:
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > 30000:
            raise ValueError("Task plan exceeds input limit")
        value = json.loads(raw, object_pairs_hook=pairs)
        pending, visited = [(value, 0)], 0
        while pending:
            item, depth = pending.pop()
            visited += 1
            if depth > 32 or visited > 4096:
                raise ValueError("Task structure exceeds input limit")
            if isinstance(item, (dict, list)):
                children = item.values() if isinstance(item, dict) else item
                pending.extend((child, depth + 1) for child in children)
        json.dumps(value, allow_nan=False)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError) as error:
        raise ValueError("Invalid task JSON") from error


def validate_record(name: str, value: dict) -> None:
    try:
        if len(json.dumps(value, allow_nan=False).encode("utf-8")) > 65536:
            raise ValueError("Record exceeds input limit")
        _VALIDATORS[name].validate(value)
    except (KeyError, ValidationError, TypeError, UnicodeError, RecursionError, OverflowError) as error:
        raise ValueError(f"Invalid {name} record") from error
    if value.get("expiry") is not None and value["expiry"] <= value["observed_at"]:
        raise ValueError("Record expires before observation")


def read_only_step(tool: str, arguments: dict) -> bool:
    """Phase 1 allows metadata reads only, never raw capture or mutation."""
    if tool == "workspace_awareness":
        return arguments in ({}, {"action": "status"})
    return tool in {"get_desktop_context", "list_windows", "list_workspaces", "memory_status"} and arguments == {}


def _usable_evidence(records: dict) -> set[str]:
    evidence = {row["id"]: row for section in ("observations", "claims") for row in records[section]}
    graph: TopologicalSorter[str] = TopologicalSorter()
    for key, row in evidence.items():
        if row.get("epistemic_status") == "verified":
            raise ValueError("Agent-supplied claims cannot assign verified authority")
        graph.add(key, *row.get("evidence_refs", ()))
        replacement = row.get("superseded_by")
        if replacement is not None:
            if replacement not in evidence or "epistemic_status" not in evidence[replacement]:
                raise ValueError("Superseding claim is absent")
            graph.add(key, replacement)

    # Validate the whole graph, but only require usable support for mandatory paths.
    usable: set[str] = set()
    try:
        for key in graph.static_order():
            if key not in evidence:
                raise ValueError("Evidence reference is absent")
            row = evidence[key]
            refs = row.get("evidence_refs", ())
            if "availability" in row:
                if row["availability"] != "available":
                    continue
            elif (not refs or row.get("superseded_by") is not None
                  or row["epistemic_status"] not in ("supported", "inferred")):
                continue
            if usable.issuperset(refs):
                usable.add(key)
    except CycleError:
        raise ValueError("Cyclic evidence references") from None
    return usable


def admit_task_plan(value: dict, *, expected_scope: str, now: float | None = None) -> dict:
    """Validate a scoped envelope before the existing task runner admits it."""
    now = time.time() if now is None else now
    sections = {"observations": "Observation", "claims": "KnowledgeClaim",
                "gaps": "Gap", "intents": "ActionIntent", "outcomes": "ExecutionOutcome"}
    if (type(value) is not dict or not {"task", "steps"} <= value.keys()
            or value.keys() - {"task", "steps", *sections}):
        raise ValueError("Invalid contract task envelope")
    task = value["task"]
    validate_record("Task", task)
    if task["approved_scope"] != expected_scope:
        raise ValueError("Task is outside the admission scope")
    if task["deadline"] <= now or task["dependencies"]:
        raise ValueError("Task deadline expired or dependencies unresolved")
    steps = value["steps"]
    if (type(steps) is not list or not 1 <= len(steps) <= 30
            or len(steps) > task["budgets"]["retrieval_calls"]):
        raise ValueError("Task steps exceed the retrieval budget")
    for step in steps:
        if (type(step) is not dict or set(step) != {"tool", "args"}
                or type(step["tool"]) is not str or type(step["args"]) is not dict
                or not read_only_step(step["tool"], step["args"])):
            raise ValueError("Contract tasks are read-only metadata operations")
    records, identities = {}, {task["id"]}
    for section, record_name in sections.items():
        rows = value.get(section, [])
        if type(rows) is not list or len(rows) > 128:
            raise ValueError("Invalid contract record collection")
        records[section] = rows
        for row in rows:
            validate_record(record_name, row)
            if "id" in row:
                if row["id"] in identities:
                    raise ValueError("Duplicate contract identity")
                identities.add(row["id"])
            if "scope" in row and row["scope"] != expected_scope:
                raise ValueError("Cross-scope evidence is forbidden")
            if "task_id" in row and row["task_id"] != task["id"]:
                raise ValueError("Record references another task")
            if row.get("sensitivity") == "secret-forbidden":
                raise ValueError("Secret records cannot enter task context")
            if "observed_at" in row and row["observed_at"] > now:
                raise ValueError("Observation is from the future")
            if row.get("expiry") is not None and row["expiry"] <= now:
                raise ValueError("Task evidence has expired")
    usable = _usable_evidence(records)
    if not usable.issuperset(task["required_evidence"]):
        raise ValueError("Required evidence is missing or unusable")
    for gap in records["gaps"]:
        if not set(gap["claim_ids"]) <= {row["id"] for row in records["claims"]}:
            raise ValueError("Gap references absent claims")
        if gap["priority"] != "optional" and gap["resolution_status"] != "resolved":
            raise ValueError("Required knowledge gap blocks admission")
    intents = {row["id"]: row for row in records["intents"]}
    for intent in intents.values():
        if (not usable.issuperset(intent["preconditions"])
                or not read_only_step(intent["operation"], intent["normalized_arguments"])
                or intent.get("approval_ref") is not None
                or intent.get("expires_at") is not None and intent["expires_at"] <= now):
            raise ValueError("Action intent is outside the read-only task boundary")
    seen_outcomes = set()
    for outcome in records["outcomes"]:
        if (outcome["intent_id"] not in intents or outcome["intent_id"] in seen_outcomes
                or outcome["approval_ref"] is not None):
            raise ValueError("Outcome is not bound to a unique read-only intent")
        seen_outcomes.add(outcome["intent_id"])
    return json.loads(json.dumps(value, allow_nan=False))


class EpistemicStatus(str, Enum):
    VERIFIED = "verified"
    SUPPORTED = "supported"
    INFERRED = "inferred"
    DISPUTED = "disputed"
    UNKNOWN = "unknown"


class Availability(str, Enum):
    AVAILABLE = "available"
    STALE = "stale"
    UNAVAILABLE = "unavailable"
    PAUSED = "paused"
    LOCKED = "locked"


class Sensitivity(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    PRIVATE = "private"
    SECRET_FORBIDDEN = "secret-forbidden"


class GapType(str, Enum):
    MISSING = "missing"
    STALE = "stale"
    CONFLICTING = "conflicting"
    UNSUPPORTED = "unsupported"
    UNAVAILABLE = "unavailable"
    CAPABILITY = "capability"
    OUTCOME_UNKNOWN = "outcome_unknown"
    PERMISSION = "permission"


class GapPriority(str, Enum):
    SAFETY_CRITICAL = "safety-critical"
    REQUIRED = "required"
    OPTIONAL = "optional"


class ExecutionState(str, Enum):
    NOT_STARTED = "not_started"
    DISPATCHED = "dispatched"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    UNKNOWN = "unknown"


CAPABILITY_SCOPES = frozenset({
    "perception",
    "knowledge_retrieval",
    "services_processes",
    "packages",
    "files_storage",
    "networking",
    "desktop_control",
})


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:16]}"


class _Contract:
    def __post_init__(self):
        enums = {"availability": Availability, "sensitivity": Sensitivity,
                 "epistemic_status": EpistemicStatus, "gap_type": GapType,
                 "priority": GapPriority, "execution_state": ExecutionState}
        for name, enum in enums.items():
            if hasattr(self, name):
                try:
                    setattr(self, name, enum(getattr(self, name)))
                except (ValueError, TypeError) as error:
                    raise ValueError(f"Invalid {name}") from error
        validate_record(type(self).__name__, self.to_dict())


@dataclass
class Observation(_Contract):
    id: str
    source: str
    schema_version: int
    scope: str
    observed_at: float
    availability: Availability
    sensitivity: Sensitivity
    expiry: float | None = None
    evidence_refs: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "schema_version": self.schema_version,
            "scope": self.scope,
            "observed_at": self.observed_at,
            "expiry": self.expiry,
            "availability": self.availability.value,
            "sensitivity": self.sensitivity.value,
            "evidence_refs": self.evidence_refs,
            "data": self.data,
        }


@dataclass
class KnowledgeClaim(_Contract):
    id: str
    claim_type: str
    scope: str
    source: str
    evidence_refs: list[str]
    observed_at: float
    epistemic_status: EpistemicStatus
    sensitivity: Sensitivity
    revision: int
    text: str
    expiry: float | None = None
    superseded_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "claim_type": self.claim_type,
            "scope": self.scope,
            "source": self.source,
            "evidence_refs": self.evidence_refs,
            "observed_at": self.observed_at,
            "expiry": self.expiry,
            "epistemic_status": self.epistemic_status.value,
            "sensitivity": self.sensitivity.value,
            "revision": self.revision,
            "superseded_by": self.superseded_by,
            "text": self.text,
        }


@dataclass
class Task(_Contract):
    id: str
    user_goal: str
    approved_scope: str
    dependencies: list[str]
    deadline: float
    budgets: dict[str, Any]
    required_evidence: list[str]
    acceptance_predicates: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "user_goal": self.user_goal,
            "approved_scope": self.approved_scope,
            "dependencies": self.dependencies,
            "deadline": self.deadline,
            "budgets": self.budgets,
            "required_evidence": self.required_evidence,
            "acceptance_predicates": self.acceptance_predicates,
        }


@dataclass
class Gap(_Contract):
    id: str
    task_id: str
    claim_ids: list[str]
    gap_type: GapType
    reason: str
    priority: GapPriority
    attempted_sources: list[str]
    deadline: float
    resolution_status: str = "open"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "claim_ids": self.claim_ids,
            "gap_type": self.gap_type.value,
            "reason": self.reason,
            "priority": self.priority.value,
            "attempted_sources": self.attempted_sources,
            "deadline": self.deadline,
            "resolution_status": self.resolution_status,
        }


@dataclass
class ActionIntent(_Contract):
    id: str
    task_id: str
    operation: str
    normalized_arguments: dict[str, Any]
    target: str
    preconditions: list[str]
    expected_postconditions: list[str]
    recovery_limitations: str
    approval_ref: str | None = None
    expires_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "operation": self.operation,
            "normalized_arguments": self.normalized_arguments,
            "target": self.target,
            "preconditions": self.preconditions,
            "expected_postconditions": self.expected_postconditions,
            "recovery_limitations": self.recovery_limitations,
            "approval_ref": self.approval_ref,
            "expires_at": self.expires_at,
        }


@dataclass
class ExecutionOutcome(_Contract):
    intent_id: str
    approval_ref: str | None
    receipt: dict[str, Any]
    execution_state: ExecutionState
    verification_evidence: list[dict[str, Any]]
    unresolved_uncertainties: list[str]
    reconciliation_required: bool | None = None
    retry_count: int | None = None
    recorded_at: float | None = None
    reason: str | None = None
    correlation_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "intent_id": self.intent_id,
            "approval_ref": self.approval_ref,
            "receipt": self.receipt,
            "execution_state": self.execution_state.value,
            "verification_evidence": self.verification_evidence,
            "unresolved_uncertainties": self.unresolved_uncertainties,
        }
        for key in ("reconciliation_required", "retry_count", "recorded_at", "reason", "correlation_id"):
            value = getattr(self, key)
            if value is not None:
                payload[key] = value
        return payload


def validate_epistemic_status(value: str) -> bool:
    return isinstance(value, str) and value in {s.value for s in EpistemicStatus}


def validate_availability(value: str) -> bool:
    return isinstance(value, str) and value in {s.value for s in Availability}


def validate_sensitivity(value: str) -> bool:
    return isinstance(value, str) and value in {s.value for s in Sensitivity}


def validate_gap_type(value: str) -> bool:
    return isinstance(value, str) and value in {s.value for s in GapType}


def validate_gap_priority(value: str) -> bool:
    return isinstance(value, str) and value in {s.value for s in GapPriority}


def validate_execution_state(value: str) -> bool:
    return isinstance(value, str) and value in {s.value for s in ExecutionState}


def validate_capability_scope(value: str) -> bool:
    return isinstance(value, str) and value in CAPABILITY_SCOPES