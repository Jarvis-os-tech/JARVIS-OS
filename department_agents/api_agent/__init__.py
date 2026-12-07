"""Internet Intelligence Department — API Agent Department for JARVIS OS."""
from .department import APIAgentDepartment
from .orchestrator import InternetIntelligenceOrchestrator
from .agents import (
    DiscoveryAgent,
    LearningAgent,
    ExecutionAgent,
    VerificationAgent,
    MaintenanceAgent,
    MonitoringAgent,
    # Backward compatibility
    AGENTS,
    AGENT_BY_TOOL,
    AGENT_NAMES,
    Dispatch,
)
from .engine.api_anything_adapter import APIAnythingAdapter, ServiceConfig
from .registry.api_registry import APIRegistry, IntegrationRecord
from .memory.shared_memory import SharedMemory, MemoryManager
from .security.permissions import PermissionManager, PermissionRule, ResourceType, Action
from .tasks.contracts import (
    Task, TaskResult, TaskStatus, DepartmentTask,
    PermissionScope, ProgressEvent, MonitoringEvent
)
from .tasks.scheduler import TaskScheduler

__all__ = [
    # Department interface (backward compatible)
    "APIAgentDepartment",
    # New orchestrator
    "InternetIntelligenceOrchestrator",
    # Specialist agents
    "DiscoveryAgent",
    "LearningAgent",
    "ExecutionAgent",
    "VerificationAgent",
    "MaintenanceAgent",
    "MonitoringAgent",
    # Backward compatibility
    "AGENTS",
    "AGENT_BY_TOOL",
    "AGENT_NAMES",
    "Dispatch",
    # Engine
    "APIAnythingAdapter",
    "ServiceConfig",
    # Registry
    "APIRegistry",
    "IntegrationRecord",
    # Memory
    "SharedMemory",
    "MemoryManager",
    # Security
    "PermissionManager",
    "PermissionRule",
    "ResourceType",
    "Action",
    # Tasks
    "Task",
    "TaskResult",
    "TaskStatus",
    "DepartmentTask",
    "PermissionScope",
    "ProgressEvent",
    "MonitoringEvent",
    "TaskScheduler",
]