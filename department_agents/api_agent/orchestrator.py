"""API Anything Department Orchestrator — coordinates specialist agents."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .agents.base import AgentContext, BaseAgent, Dispatch
from .agents.discovery import DiscoveryAgent
from .agents.execution import ExecutionAgent
from .agents.learning import LearningAgent
from .agents.maintenance import MaintenanceAgent
from .agents.monitoring import MonitoringAgent
from .agents.verification import VerificationAgent
from .engine.api_anything_adapter import APIAnythingAdapter, ServiceConfig
from .memory.shared_memory import MemoryManager, SharedMemory
from .registry.api_registry import APIRegistry
from .security.permissions import Action, PermissionManager, ResourceType
from .tasks.contracts import (
    DepartmentTask,
    MonitoringEvent,
    PermissionScope,
    Task,
    TaskResult,
    TaskStatus,
)
from .tasks.scheduler import TaskScheduler


class APIAnythingOrchestrator:
    """
    Department Orchestrator for the API Anything Department.
    
    Responsibilities:
    - Task planning and decomposition
    - Specialist delegation and coordination
    - Progress tracking and failure recovery
    - Memory management
    - Final result delivery to JARVIS Prime Orchestrator
    """
    
    def __init__(
        self,
        storage_dir: Path,
        api_anything_config: ServiceConfig | None = None,
        event_callback: Callable[[MonitoringEvent], Awaitable[None]] | None = None,
    ):
        self.storage_dir = storage_dir
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        
        # Initialize core components
        self.adapter = APIAnythingAdapter(api_anything_config)
        self.registry = APIRegistry(storage_dir / "registry", self.adapter)
        self.memory_manager = MemoryManager(storage_dir / "memory")
        self.permissions = PermissionManager()
        self.scheduler = TaskScheduler(storage_dir / "scheduler", event_callback)
        
        # Initialize specialist agents
        self.agents: dict[str, BaseAgent] = {}
        self._init_agents()
        
        # Cross-agent references
        self._setup_cross_references()
        
        # Event callback for JARVIS
        self.event_callback = event_callback
        
        # Running state
        self._running = False
        self._active_tasks: dict[str, DepartmentTask] = {}
    
    def _init_agents(self):
        """Initialize all specialist agents with their contexts."""
        agent_configs = [
            ("discovery", DiscoveryAgent, "Discovers websites, APIs, and operations"),
            ("learning", LearningAgent, "Learns permitted website operations"),
            ("execution", ExecutionAgent, "Executes verified integrations"),
            ("verification", VerificationAgent, "Validates integrations and schemas"),
            ("maintenance", MaintenanceAgent, "Repairs and maintains integrations"),
            ("monitoring", MonitoringAgent, "Monitors for changes and emits events"),
        ]
        
        for role, agent_class, description in agent_configs:
            agent_id = f"api_anything_{role}"
            namespace = f"departments/api_anything/{role}"
            
            context = AgentContext(
                adapter=self.adapter,
                memory=SharedMemory(self.memory_manager, agent_id, namespace),
                permissions=self.permissions,
                dispatch=self._dispatch_tool,
                namespace=namespace,
            )
            
            agent = agent_class(context)
            self.agents[role] = agent
    
    def _setup_cross_references(self):
        """Set up cross-references between agents and shared components."""
        discovery = self.agents["discovery"]
        self.agents["learning"]
        execution = self.agents["execution"]
        verification = self.agents["verification"]
        maintenance = self.agents["maintenance"]
        monitoring = self.agents["monitoring"]
        
        # Registry access for agents that need it
        for agent in [discovery, execution, verification, maintenance]:
            agent.set_registry(self.registry)
        
        # Verification agent for maintenance
        maintenance.set_verification_agent(verification)
        
        # Scheduler and memory for monitoring
        monitoring.set_scheduler(self.scheduler)
        monitoring.set_memory(self.agents["monitoring"].memory)
        monitoring.set_verification_agent(verification)
    
    async def initialize(self, start_service: bool = True):
        """Initialize the department (start API Anything service, etc.)."""
        await self.adapter.initialize(start_service=start_service)
        await self.scheduler.start()
        self._running = True
    
    async def shutdown(self):
        """Shutdown the department."""
        self._running = False
        await self.scheduler.stop()
        await self.adapter.close()
    
    async def execute_department_task(self, dept_task: DepartmentTask) -> DepartmentTask:
        """Execute a high-level task from JARVIS Prime Orchestrator."""
        dept_task.status = TaskStatus.RUNNING
        self._active_tasks[dept_task.id] = dept_task
        
        try:
            # Plan subtasks
            subtasks = await self._plan_subtasks(dept_task)
            dept_task.subtasks = subtasks
            
            # Execute subtasks in order (with parallelization where possible)
            results = await self._execute_subtasks(subtasks)
            
            # Aggregate results
            final_result = self._aggregate_results(dept_task, results)
            dept_task.result = final_result
            dept_task.status = final_result.status
            
        except (OSError, RuntimeError, TypeError, ValueError):
            dept_task.status = TaskStatus.FAILED
            dept_task.result = TaskResult(
                task_id=dept_task.id,
                status=TaskStatus.FAILED,
                error="Department task failed",
            )
        
        finally:
            self._active_tasks.pop(dept_task.id, None)
        
        return dept_task
    
    async def _plan_subtasks(self, dept_task: DepartmentTask) -> list[Task]:
        """Plan subtasks based on the department task objective."""
        objective = dept_task.objective.lower()
        permission_scope = dept_task.permission_scope
        
        subtasks = []
        
        # Simple heuristic planning based on objective keywords
        if any(kw in objective for kw in ["find", "search", "discover", "look for", "what api"]):
            # Discovery task
            subtasks.append(Task(
                type="discover",
                objective=f"Discover APIs for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={"query": dept_task.objective},
                assigned_agent="discovery",
            ))
        
        elif any(kw in objective for kw in ["learn", "create", "build", "new api", "new integration"]):
            # Learning task - first propose, then learn
            subtasks.append(Task(
                type="propose",
                objective=f"Propose blueprint for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={"problem": dept_task.objective},
                assigned_agent="learning",
            ))
            subtasks.append(Task(
                type="learn",
                objective=f"Learn operation for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={},  # Will be filled from propose result
                assigned_agent="learning",
                parent_task_id=subtasks[-1].id if subtasks else None,
            ))
        
        elif any(kw in objective for kw in ["execute", "run", "call", "get data", "fetch"]):
            # Execution task - first find best integration, then execute
            subtasks.append(Task(
                type="find_best",
                objective=f"Find best integration for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={"query": dept_task.objective},
                assigned_agent="discovery",
            ))
            subtasks.append(Task(
                type="execute",
                objective=f"Execute operation for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={},  # Will be filled from find_best
                assigned_agent="execution",
                parent_task_id=subtasks[-1].id if subtasks else None,
            ))
        
        elif any(kw in objective for kw in ["verify", "validate", "test", "check"]):
            # Verification task
            subtasks.append(Task(
                type="verify",
                objective=f"Verify integration for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={"query": dept_task.objective},
                assigned_agent="verification",
            ))
        
        elif any(kw in objective for kw in ["monitor", "watch", "track", "schedule"]):
            # Monitoring task
            subtasks.append(Task(
                type="schedule_check",
                objective=f"Schedule monitoring for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={"query": dept_task.objective},
                assigned_agent="monitoring",
            ))
        
        else:
            # Default: full workflow - discover -> verify -> execute
            subtasks.append(Task(
                type="discover",
                objective=f"Discover for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={"query": dept_task.objective},
                assigned_agent="discovery",
            ))
            subtasks.append(Task(
                type="find_best",
                objective=f"Find best for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={"query": dept_task.objective},
                assigned_agent="discovery",
                parent_task_id=subtasks[-1].id,
            ))
            subtasks.append(Task(
                type="execute",
                objective=f"Execute for: {dept_task.objective}",
                permission_scope=permission_scope,
                inputs={},
                assigned_agent="execution",
                parent_task_id=subtasks[-1].id if subtasks else None,
            ))
        
        return subtasks
    
    async def _execute_subtasks(self, subtasks: list[Task]) -> dict[str, TaskResult]:
        """Execute subtasks, handling dependencies."""
        results: dict[str, TaskResult] = {}
        completed = set()
        concurrency = asyncio.Semaphore(4)
        
        # Simple topological execution based on parent_task_id
        pending = {t.id: t for t in subtasks}
        
        while pending:
            # Find tasks whose dependencies are met
            ready = []
            for task in pending.values():
                parent_id = task.parent_task_id
                if parent_id is None or parent_id in completed:
                    ready.append(task)
            
            if not ready:
                for task in pending.values():
                    results[task.id] = TaskResult(
                        task_id=task.id, status=TaskStatus.FAILED, error="Unresolved task dependency",
                    )
                break
            
            # Execute ready tasks in parallel
            async def execute_task(task: Task) -> TaskResult:
                agent = self.agents.get(task.assigned_agent) if task.assigned_agent is not None else None
                if not agent:
                    return TaskResult(
                        task_id=task.id,
                        status=TaskStatus.FAILED,
                        error=f"Agent not found: {task.assigned_agent}",
                    )
                
                # Inject parent result without overwriting explicit child inputs.
                if task.parent_task_id and task.parent_task_id in results:
                    parent_result = results[task.parent_task_id]
                    if parent_result.status != TaskStatus.COMPLETED:
                        return TaskResult(
                            task_id=task.id, status=TaskStatus.FAILED, error="Parent task did not complete",
                        )
                    parent_data = parent_result.data
                    if isinstance(parent_data.get("integration"), dict):
                        parent_data = {
                            **{key: value for key, value in parent_data.items() if key != "integration"},
                            **parent_data["integration"],
                        }
                    task.inputs = {**parent_data, **task.inputs}

                try:
                    async with concurrency:
                        return await asyncio.wait_for(agent.execute_task(task), timeout=30)
                except TimeoutError:
                    return TaskResult(task_id=task.id, status=TaskStatus.FAILED, error="Task timed out")
                except (OSError, RuntimeError, TypeError, ValueError):
                    return TaskResult(task_id=task.id, status=TaskStatus.FAILED, error="Task execution failed")

            task_results = await asyncio.gather(*(execute_task(t) for t in ready))
            
            for task, result in zip(ready, task_results):
                results[task.id] = result
                completed.add(task.id)
                del pending[task.id]
        
        return results
    
    def _aggregate_results(self, dept_task: DepartmentTask, results: dict[str, TaskResult]) -> TaskResult:
        """Aggregate subtask results into final result."""
        # Find the last execution result
        failed = any(r.status != TaskStatus.COMPLETED for r in results.values())
        execution_results = [
            r for r in results.values()
            if r.status == TaskStatus.COMPLETED and r.data.get("result") is not None
        ]

        if execution_results:
            last_result = execution_results[-1]
            return TaskResult(
                task_id=dept_task.id,
                status=TaskStatus.FAILED if failed else TaskStatus.COMPLETED,
                data={
                    "objective": dept_task.objective,
                    "subtask_count": len(results),
                    "subtask_results": {k: v.to_dict() for k, v in results.items()},
                    "final_result": last_result.data,
                },
                source_references=last_result.source_references,
            )
        
        # No execution result - return combined info
        all_data = {}
        all_refs = []
        for r in results.values():
            all_data.update(r.data)
            all_refs.extend(r.source_references)
        
        overall_status = TaskStatus.FAILED if failed else TaskStatus.COMPLETED
        
        return TaskResult(
            task_id=dept_task.id,
            status=overall_status,
            data={
                "objective": dept_task.objective,
                "subtask_count": len(results),
                "subtask_results": {k: v.to_dict() for k, v in results.items()},
                "aggregated_data": all_data,
            },
            source_references=all_refs,
        )
    
    async def _dispatch_tool(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a tool call after checking the direct tool permission."""
        actions = {
            "api_anything_search": Action.READ,
            "api_anything_list_operations": Action.READ,
            "api_anything_call": Action.EXECUTE,
            "api_anything_propose": Action.PROPOSE,
            "api_anything_learn": Action.LEARN,
        }
        action = actions.get(tool)
        if action is not None and not self.permissions.can_access(
            ResourceType.API_OPERATION, "*", action,
        )[0]:
            return {"ok": False, "error": "Permission denied"}

        if tool == "api_anything_call":
            site, operation = arguments.get("site", ""), arguments.get("op", "")
            allow_writes = arguments.get("allow_writes", False)
            scope = arguments.get(
                "permission_scope",
                PermissionScope.PUBLIC_WRITE if allow_writes else PermissionScope.PUBLIC_READ,
            )
            if isinstance(scope, str):
                try:
                    scope = PermissionScope(scope)
                except ValueError:
                    return {"ok": False, "error": "Permission denied"}
            if (type(allow_writes) is not bool
                    or not isinstance(scope, PermissionScope)
                    or (allow_writes and scope not in (PermissionScope.PUBLIC_WRITE, PermissionScope.AUTHENTICATED_WRITE))
                    or not self.permissions.validate_api_operation(
                        site, operation, arguments.get("args") or {}, scope,
                    )[0]):
                return {"ok": False, "error": "Permission denied"}
            if allow_writes and not self.permissions.can_access(
                ResourceType.API_OPERATION, f"{site}/{operation}", Action.WRITE,
                {"permission_scope": scope.value},
            )[0]:
                return {"ok": False, "error": "Permission denied"}

        tool_map: dict[str, Callable[[], Awaitable[dict[str, Any]]]] = {
            "api_anything_search": lambda: self.adapter.search(arguments.get("query", "")),
            "api_anything_list_operations": lambda: self.adapter.list_operations(arguments.get("site", "")),
            "api_anything_call": lambda: self.adapter.call_operation(
                arguments.get("site", ""),
                arguments.get("op", ""),
                arguments.get("args"),
                arguments.get("allow_writes", False),
                arguments.get("request_key"),
            ),
            "api_anything_propose": lambda: self.adapter.propose_blueprint(arguments.get("problem", "")),
            "api_anything_learn": lambda: self.adapter.learn_and_activate(arguments.get("blueprint", {})),
            "integrations.status": lambda: self.health_check(),
        }

        handler = tool_map.get(tool)
        if not handler:
            return {"ok": False, "error": f"Unknown tool: {tool}"}

        try:
            return await handler()
        except (OSError, RuntimeError, TypeError, ValueError):
            return {"ok": False, "error": "Tool execution failed"}
    
    # --- Direct tool access for JARVIS integration ---
    
    async def search(self, query: str) -> dict[str, Any]:
        """Search for API operations."""
        return await self._dispatch_tool("api_anything_search", {"query": query})

    async def list_operations(self, site: str) -> dict[str, Any]:
        """List operations for a site."""
        return await self._dispatch_tool("api_anything_list_operations", {"site": site})

    async def call_operation(
        self,
        site: str,
        op: str,
        args: dict[str, Any] | None = None,
        allow_writes: bool = False,
        request_key: str | None = None,
    ) -> dict[str, Any]:
        """Execute an API operation."""
        return await self._dispatch_tool("api_anything_call", {
            "site": site, "op": op, "args": args,
            "allow_writes": allow_writes, "request_key": request_key,
        })

    async def propose_blueprint(self, problem: str) -> dict[str, Any]:
        """Propose an API blueprint."""
        return await self._dispatch_tool("api_anything_propose", {"problem": problem})

    async def learn_and_activate(self, blueprint: dict[str, Any]) -> dict[str, Any]:
        """Learn and activate an API operation."""
        return await self._dispatch_tool("api_anything_learn", {"blueprint": blueprint})
    
    def get_registry_stats(self) -> dict[str, Any]:
        """Get registry statistics."""
        return self.registry.get_stats()
    
    def get_agent(self, role: str) -> BaseAgent | None:
        """Get a specialist agent by role."""
        return self.agents.get(role)
    
    async def health_check(self) -> dict[str, Any]:
        """Check health of all components."""
        adapter_healthy = await self.adapter.health_check()
        
        return {
            "department": "api_anything",
            "status": "healthy" if adapter_healthy else "degraded",
            "adapter": "ok" if adapter_healthy else "unavailable",
            "registry": "ok",
            "memory": "ok",
            "scheduler": "ok" if self._running else "stopped",
            "agents": {role: "ok" for role in self.agents},
            "active_tasks": len(self._active_tasks),
        }


# Compatibility wrapper for existing APIAgentDepartment interface
class APIAgentDepartment:
    """Backward-compatible wrapper for existing APIAgentDepartment interface."""
    
    def __init__(self, dispatch: Dispatch):
        self._orchestrator: APIAnythingOrchestrator | None = None
        self._dispatch = dispatch
    
    def set_orchestrator(self, orchestrator: APIAnythingOrchestrator) -> None:
        self._orchestrator = orchestrator
    
    @staticmethod
    def handles(tool: str, arguments: dict) -> bool:
        return tool in {
            "api_anything_search",
            "api_anything_list_operations",
            "api_anything_call",
            "api_anything_propose",
            "api_anything_learn",
        }
    
    async def execute(self, tool: str, arguments: dict) -> dict:
        if not self.handles(tool, arguments):
            raise ValueError(f"API Agent department does not own tool: {tool}")
        
        if self._orchestrator:
            return await self._orchestrator._dispatch_tool(tool, arguments)
        
        # Fallback to original dispatch
        return await self._dispatch(tool, arguments)