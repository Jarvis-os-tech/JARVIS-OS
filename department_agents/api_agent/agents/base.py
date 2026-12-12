"""Base class for API Anything Department specialist agents."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from ..engine.api_anything_adapter import APIAnythingAdapter
from ..memory.shared_memory import SharedMemory
from ..security.permissions import PermissionManager
from ..tasks.contracts import Task, TaskResult, TaskStatus

Dispatch = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class AgentContext:
    """Context provided to each specialist agent."""
    adapter: APIAnythingAdapter
    memory: SharedMemory
    permissions: PermissionManager
    dispatch: Dispatch
    namespace: str  # e.g., "departments/api_anything/discovery"


class BaseAgent(ABC):
    """Base class for all specialist agents in the API Anything Department."""

    name: str
    description: str
    tools: frozenset[str]

    def __init__(self, context: AgentContext):
        self._context = context
        self._adapter = context.adapter
        self._memory = context.memory
        self._permissions = context.permissions
        self._dispatch = context.dispatch
        self._namespace = context.namespace

    @property
    def namespace(self) -> str:
        return self._namespace

    @property
    def adapter(self) -> APIAnythingAdapter:
        return self._adapter

    @property
    def memory(self) -> SharedMemory:
        return self._memory

    @property
    def permissions(self) -> PermissionManager:
        return self._permissions

    async def dispatch(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a tool call through the department's dispatch mechanism."""
        return await self._dispatch(tool, arguments)

    async def execute_task(self, task: Task) -> TaskResult:
        """Execute a task assigned to this agent."""
        # Check permissions
        if not self._permissions.can_execute(self.name, task):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Permission denied for agent {self.name}",
            )

        await self.memory.write_task(task.id, self.permissions.redact_secrets(task.to_dict()))

        try:
            result = await self._execute(task)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as e:
            result = TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=str(e),
            )
        await self.memory.write_result(task.id, self.permissions.redact_secrets(result.to_dict()))
        return result

    @abstractmethod
    async def _execute(self, task: Task) -> TaskResult:
        """Execute the task. Implemented by each specialist."""

    def can_handle(self, tool: str) -> bool:
        """Check if this agent can handle a tool."""
        return tool in self.tools