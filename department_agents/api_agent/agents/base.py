"""Base class for Internet Intelligence Department specialist agents."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Optional
from collections.abc import Awaitable, Callable

from ..engine.api_anything_adapter import APIAnythingAdapter
from ..memory.shared_memory import SharedMemory
from ..security.permissions import PermissionManager
from ..tasks.contracts import Task, TaskResult, TaskStatus


Dispatch = Callable[[str, Dict[str, Any]], Awaitable[Dict[str, Any]]]


@dataclass(frozen=True)
class AgentContext:
    """Context provided to each specialist agent."""
    adapter: APIAnythingAdapter
    memory: SharedMemory
    permissions: PermissionManager
    dispatch: Dispatch
    namespace: str  # e.g., "departments/internet_intelligence/discovery"


class BaseAgent(ABC):
    """Base class for all specialist agents in the Internet Intelligence Department."""
    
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
    
    async def dispatch(self, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatch a tool call through the department's dispatch mechanism."""
        return await self._dispatch(tool, arguments)
    
    async def execute_task(self, task: Task) -> TaskResult:
        """Execute a task assigned to this agent."""
        # Check permissions
        if not await self._permissions.can_execute(self.name, task):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Permission denied for agent {self.name}",
            )
        
        # Store task in memory
        await self._memory.write(f"{self._namespace}/tasks/{task.id}", task.to_dict())
        
        try:
            result = await self._execute(task)
            
            # Store result
            await self._memory.write(f"{self._namespace}/results/{task.id}", result.to_dict())
            return result
            
        except Exception as e:
            error_result = TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=str(e),
            )
            await self._memory.write(f"{self._namespace}/results/{task.id}", error_result.to_dict())
            return error_result
    
    @abstractmethod
    async def _execute(self, task: Task) -> TaskResult:
        """Execute the task. Implemented by each specialist."""
        pass
    
    def can_handle(self, tool: str) -> bool:
        """Check if this agent can handle a tool."""
        return tool in self.tools