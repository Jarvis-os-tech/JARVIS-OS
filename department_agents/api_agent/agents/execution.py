"""Execution Agent — executes verified integrations with pagination, caching, and structured data."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseAgent, AgentContext
from ..tasks.contracts import Task, TaskResult, TaskStatus, PermissionScope


class ExecutionAgent(BaseAgent):
    """Executes verified integrations and handles parameters, pagination, caching, and structured data retrieval."""
    
    name = "Execution Agent"
    description = "Executes verified integrations with pagination, caching, and structured data retrieval"
    tools = frozenset({"api_anything_call", "api_anything_batch"})
    
    def set_registry(self, registry):
        self._registry = registry
    
    async def _execute(self, task: Task) -> TaskResult:
        task_type = task.type
        
        if task_type == "execute":
            return await self._execute_operation(task)
        elif task_type == "batch_execute":
            return await self._batch_execute(task)
        elif task_type == "paginated_execute":
            return await self._paginated_execute(task)
        else:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Unknown task type: {task_type}",
            )
    
    async def _execute_operation(self, task: Task) -> TaskResult:
        """Execute a single verified API operation."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        args = task.inputs.get("args", {})
        allow_writes = task.inputs.get("allow_writes", False)
        request_key = task.inputs.get("request_key")
        
        if not site or not operation:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Both 'site' and 'operation' are required",
            )
        
        # Check permission for writes
        if allow_writes and task.permission_scope not in (PermissionScope.PUBLIC_WRITE, PermissionScope.AUTHENTICATED_WRITE):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Write operation requires write permission scope",
            )
        
        result = await self.dispatch("api_anything_call", {
            "site": site,
            "op": operation,
            "args": args,
            "allow_writes": allow_writes,
            "request_key": request_key,
        })
        
        if not result.get("ok", True):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=result.get("error") or result.get("reason") or "API call failed",
                data={"raw_result": result},
            )
        
        # Record execution for health tracking
        registry = getattr(self, '_registry', None)
        if registry:
            integration = registry.get_by_site_operation(site, operation)
            if integration:
                await registry.record_execution(integration.id, True)
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "site": site,
                "operation": operation,
                "result": result.get("data"),
                "metadata": result.get("metadata", {}),
            },
            source_references=[f"api_anything:call:{site}:{operation}"],
        )
    
    async def _batch_execute(self, task: Task) -> TaskResult:
        """Execute multiple operations in batch."""
        calls = task.inputs.get("calls", [])
        if not calls:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Calls list is required for batch execution",
            )
        
        # Use adapter's batch capability if available
        adapter = self.adapter
        if hasattr(adapter, 'batch_call'):
            result = await adapter.batch_call(calls)
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.COMPLETED if result.get("ok") else TaskStatus.FAILED,
                data=result,
            )
        
        # Fallback: sequential execution
        results = []
        for call in calls:
            site = call.get("site")
            op = call.get("operation")
            args = call.get("args", {})
            
            result = await self.dispatch("api_anything_call", {
                "site": site,
                "op": op,
                "args": args,
            })
            results.append(result)
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={"results": results},
        )
    
    async def _paginated_execute(self, task: Task) -> TaskResult:
        """Execute an operation with pagination support."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        args = task.inputs.get("args", {})
        max_pages = task.inputs.get("max_pages", 10)
        page_param = task.inputs.get("page_param", "page")
        
        if not site or not operation:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Both 'site' and 'operation' are required",
            )
        
        all_results = []
        current_args = args.copy()
        
        for page in range(max_pages):
            current_args[page_param] = page + 1
            
            result = await self.dispatch("api_anything_call", {
                "site": site,
                "op": operation,
                "args": current_args,
            })
            
            if not result.get("ok", True):
                break
            
            data = result.get("data", [])
            if not data:
                break
            
            all_results.extend(data if isinstance(data, list) else [data])
            
            # Check for pagination info
            metadata = result.get("metadata", {})
            if not metadata.get("has_next_page", True):
                break
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "site": site,
                "operation": operation,
                "results": all_results,
                "total_pages": len(all_results) > 0 and page + 1 or 0,
            },
            source_references=[f"api_anything:call:{site}:{operation}"],
        )