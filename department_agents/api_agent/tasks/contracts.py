"""Task and result contracts for the Internet Intelligence Department."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid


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
    inputs: Dict[str, Any] = field(default_factory=dict)
    context: Dict[str, Any] = field(default_factory=dict)
    parent_task_id: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    status: TaskStatus = TaskStatus.PENDING
    assigned_agent: Optional[str] = None
    progress: float = 0.0  # 0.0 to 1.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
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
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    source_references: List[str] = field(default_factory=list)  # API Anything spec refs, URLs, etc.
    metrics: Dict[str, Any] = field(default_factory=dict)  # latency, tokens, etc.
    completed_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskResult":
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
    inputs: Dict[str, Any] = field(default_factory=dict)
    context: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    status: TaskStatus = TaskStatus.PENDING
    subtasks: List[Task] = field(default_factory=list)
    result: Optional[TaskResult] = None
    
    def to_dict(self) -> Dict[str, Any]:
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
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MonitoringEvent:
    """Event from Monitoring Agent to JARVIS."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    type: str = ""  # "change_detected", "integration_failed", "health_degraded", "new_operation_available"
    source_integration: str = ""  # site/operation identifier
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    severity: str = "info"  # "info", "warning", "critical"
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)