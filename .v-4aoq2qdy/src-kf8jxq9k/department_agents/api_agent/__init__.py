"""API Anything Department — API Agent Department for JARVIS OS."""
from .agents import (
    AGENT_BY_TOOL,
    AGENT_NAMES,
    # Backward compatibility
    AGENTS,
    DiscoveryAgent,
    Dispatch,
    ExecutionAgent,
    LearningAgent,
    MaintenanceAgent,
    MonitoringAgent,
    VerificationAgent,
)
from .department import APIAgentDepartment
from .engine.api_anything_adapter import APIAnythingAdapter, ServiceConfig
from .memory.shared_memory import MemoryManager, SharedMemory
from .orchestrator import APIAnythingOrchestrator
from .registry.api_registry import APIRegistry, IntegrationRecord
from .security.permissions import (
    Action,
    PermissionManager,
    PermissionRule,
    ResourceType,
)
from .tasks.contracts import (
    DepartmentTask,
    MonitoringEvent,
    PermissionScope,
    ProgressEvent,
    Task,
    TaskResult,
    TaskStatus,
)
from .tasks.scheduler import TaskScheduler

__all__ = [
    # Backward compatibility
    "AGENTS",
    "AGENT_BY_TOOL",
    "AGENT_NAMES",
    # Department interface (backward compatible)
    "APIAgentDepartment",
    # Engine
    "APIAnythingAdapter",
    # New orchestrator
    "APIAnythingOrchestrator",
    # Registry
    "APIRegistry",
    "Action",
    "DepartmentTask",
    # Specialist agents
    "DiscoveryAgent",
    "Dispatch",
    "ExecutionAgent",
    "IntegrationRecord",
    "LearningAgent",
    "MaintenanceAgent",
    "MemoryManager",
    "MonitoringAgent",
    "MonitoringEvent",
    # Security
    "PermissionManager",
    "PermissionRule",
    "PermissionScope",
    "ProgressEvent",
    "ResourceType",
    "ServiceConfig",
    # Memory
    "SharedMemory",
    # Tasks
    "Task",
    "TaskResult",
    "TaskScheduler",
    "TaskStatus",
    "VerificationAgent",
]