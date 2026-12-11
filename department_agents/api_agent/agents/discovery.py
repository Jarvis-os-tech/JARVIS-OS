"""Discovery Agent — discovers websites, APIs, and available operations."""
from __future__ import annotations

import logging
from typing import Any

from ..tasks.contracts import PermissionScope, Task, TaskResult, TaskStatus
from .base import BaseAgent

logger = logging.getLogger(__name__)


class DiscoveryAgent(BaseAgent):
    """Discovers suitable websites, official APIs, existing integrations, and available operations."""
    
    name = "Discovery Agent"
    description = "Discovers websites, official APIs, existing integrations, and available operations"
    tools = frozenset({"api_anything_search", "api_anything_list_operations", "api_anything_sites"})
    
    async def _execute(self, task: Task) -> TaskResult:
        task_type = task.type
        
        if task_type == "discover":
            return await self._discover(task)
        elif task_type == "list_operations":
            return await self._list_operations(task)
        elif task_type == "list_sites":
            return await self._list_sites(task)
        elif task_type == "find_best":
            return await self._find_best(task)
        else:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Unknown task type: {task_type}",
            )
    
    async def _discover(self, task: Task) -> TaskResult:
        """Search for API operations matching a query."""
        query = task.inputs.get("query", "")
        if not query:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Query is required for discovery",
            )
        
        # Search via API Anything
        result = await self.dispatch("api_anything_search", {"query": query})
        
        if not result.get("ok", True):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=result.get("error", "Search failed"),
            )
        
        # Also check registry for verified integrations
        registry_results = self._search_registry(query, task.permission_scope)
        
        # Combine and deduplicate
        combined = self._combine_results(result.get("results", []), registry_results)
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "query": query,
                "results": combined,
                "count": len(combined),
            },
            source_references=[f"api_anything:search:{query}"],
        )
    
    async def _list_operations(self, task: Task) -> TaskResult:
        """List all operations for a specific site."""
        site = task.inputs.get("site", "")
        if not site:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Site name is required",
            )
        
        result = await self.dispatch("api_anything_list_operations", {"site": site})
        
        if not result.get("ok", True):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=result.get("error", "Failed to list operations"),
            )
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "site": site,
                "operations": result.get("operations", []),
            },
            source_references=[f"api_anything:operations:{site}"],
        )
    
    async def _list_sites(self, task: Task) -> TaskResult:
        """List all available sites (via Python client if available)."""
        # Try via adapter's extended API
        try:
            adapter = self.adapter
            if hasattr(adapter, 'list_sites'):
                sites = await adapter.list_sites()
                return TaskResult(
                    task_id=task.id,
                    status=TaskStatus.COMPLETED,
                    data={"sites": sites},
                )
        except (OSError, RuntimeError, ValueError, TypeError) as error:
            logger.debug("Could not list sites directly; falling back to search: %s", error)
        
        # Fallback: search for all
        result = await self.dispatch("api_anything_search", {"query": ""})
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={"sites": result.get("results", [])},
        )
    
    async def _find_best(self, task: Task) -> TaskResult:
        """Find the best integration for a query using registry intelligent routing."""
        query = task.inputs.get("query", "")
        permission_scope = task.permission_scope
        
        if not query:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Query is required",
            )
        
        # Use registry's intelligent routing
        registry = getattr(self, '_registry', None)
        if registry and hasattr(registry, 'find_best_for_query'):
            best = registry.find_best_for_query(query, permission_scope)
            if best:
                return TaskResult(
                    task_id=task.id,
                    status=TaskStatus.COMPLETED,
                    data={
                        "integration": best.to_dict(),
                        "match_reason": "registry_intelligent_routing",
                    },
                    source_references=[f"registry:{best.unique_key}"],
                )
        
        # Fallback to search
        return await self._discover(task)
    
    def _search_registry(self, query: str, permission_scope: PermissionScope) -> list[dict[str, Any]]:
        """Search the persistent registry for verified integrations."""
        registry = getattr(self, '_registry', None)
        if not registry or not hasattr(registry, 'search'):
            return []
        
        results = registry.search(
            query=query,
            permission_scope=permission_scope,
            min_health=0.5,
            limit=20
        )
        
        return [
            {
                "source": "registry",
                "integration_id": r.id,
                "site": r.site,
                "operation": r.operation,
                "display_name": r.display_name,
                "description": r.description,
                "health_score": r.health_score,
                "success_rate": r.success_rate,
                "permission_scope": r.permission_scope.value,
                "verified": r.verification_status == "verified",
            }
            for r in results
        ]
    
    def _combine_results(
        self,
        api_results: list[dict[str, Any]],
        registry_results: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Combine and deduplicate API Anything and registry results."""
        # Key by site/operation
        combined = {}
        
        for r in api_results:
            key = f"{r.get('site', '')}/{r.get('operation', r.get('name', ''))}"
            if key and key not in combined:
                combined[key] = {**r, "source": "api_anything", "verified": False}
        
        for r in registry_results:
            key = f"{r.get('site', '')}/{r.get('operation', '')}"
            if key:
                if key in combined:
                    # Merge: prefer registry data (verified)
                    combined[key].update(r)
                else:
                    combined[key] = r
        
        # Sort by health/verification
        sorted_results = sorted(
            combined.values(),
            key=lambda x: (x.get("verified", False), x.get("health_score", 0)),
            reverse=True
        )
        
        return sorted_results
    
    def set_registry(self, registry):
        """Set registry reference for intelligent routing."""
        self._registry = registry