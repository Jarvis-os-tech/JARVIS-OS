"""Task and result contracts for the API Anything Department."""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PermissionScope(str, Enum):
    PUBLIC_READ = "public_read"           # No auth, public data only
    AUTHENTICATED_READ = "authenticated_read"  # Requires auth, read-only
    PUBLIC_WRITE = "public_write"         # No auth, state-changing (disabled by default)
    AUTHENTICATED_WRITE = "authenticated_write"  # Requires auth, state-changing


@dataclass
class Task:
    """A task delegated to a specialist agent."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    type: str = ""  # e.g., "discover", "learn", "execute", "verify", "maintain", "monitor"
    objective: str = ""
    permission_scope: PermissionScope = PermissionScope.PUBLIC_READ
    inputs: dict[str, Any] = field(default_factory=dict)
    context: dict[str, Any] = field(default_factory=dict)
    parent_task_id: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    status: TaskStatus = TaskStatus.PENDING
    assigned_agent: str | None = None
    progress: float = 0.0  # 0.0 to 1.0
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Task:
        data = data.copy()
        if "permission_scope" in data and isinstance(data["permission_scope"], str):
            data["permission_scope"] = PermissionScope(data["permission_scope"])
        if "status" in data and isinstance(data["status"], str):
            data["status"] = TaskStatus(data["status"])
        return cls(**data)


@dataclass
class TaskResult:
    """Result of a task execution."""
    task_id: str
    status: TaskStatus
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    source_references: list[str] = field(default_factory=list)  # API Anything spec refs, URLs, etc.
    metrics: dict[str, Any] = field(default_factory=dict)  # latency, tokens, etc.
    completed_at: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TaskResult:
        data = data.copy()
        if "status" in data and isinstance(data["status"], str):
            data["status"] = TaskStatus(data["status"])
        return cls(**data)


@dataclass
class DepartmentTask:
    """High-level task from JARVIS Prime Orchestrator to Department Orchestrator."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    objective: str = ""
    permission_scope: PermissionScope = PermissionScope.PUBLIC_READ
    inputs: dict[str, Any] = field(default_factory=dict)
    context: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    status: TaskStatus = TaskStatus.PENDING
    subtasks: list[Task] = field(default_factory=list)
    result: TaskResult | None = None
    
    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "subtasks": [t.to_dict() for t in self.subtasks],
            "result": self.result.to_dict() if self.result else None,
        }


@dataclass
class ProgressEvent:
    """Progress update from a specialist agent."""
    task_id: str
    agent_name: str
    progress: float  # 0.0 to 1.0
    message: str
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MonitoringEvent:
    """Event from Monitoring Agent to JARVIS."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    type: str = ""  # "change_detected", "integration_failed", "health_degraded", "new_operation_available"
    source_integration: str = ""  # site/operation identifier
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    severity: str = "info"  # "info", "warning", "critical"
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)