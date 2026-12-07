"""Learning Agent — learns permitted website operations via API Anything."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseAgent, AgentContext
from ..tasks.contracts import Task, TaskResult, TaskStatus, PermissionScope


class LearningAgent(BaseAgent):
    """Learns permitted website operations using API Anything and generates reusable API specifications."""
    
    name = "API Learning Agent"
    description = "Learns permitted website operations via API Anything and generates reusable API specifications"
    tools = frozenset({"api_anything_propose", "api_anything_learn"})
    
    async def _execute(self, task: Task) -> TaskResult:
        task_type = task.type
        
        if task_type == "propose":
            return await self._propose(task)
        elif task_type == "learn":
            return await self._learn(task)
        elif task_type == "propose_and_learn":
            return await self._propose_and_learn(task)
        else:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Unknown task type: {task_type}",
            )
    
    async def _propose(self, task: Task) -> TaskResult:
        """Propose an API blueprint for a new website/problem."""
        problem = task.inputs.get("problem", "")
        if not problem:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Problem description is required for proposal",
            )
        
        result = await self.dispatch("api_anything_propose", {"problem": problem})
        
        if not result.get("ok", True):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=result.get("error", "Proposal failed"),
            )
        
        blueprint = result.get("blueprint", {})
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "problem": problem,
                "blueprint": blueprint,
                "requires_review": True,
            },
            source_references=[f"api_anything:propose:{problem[:50]}"],
        )
    
    async def _learn(self, task: Task) -> TaskResult:
        """Execute browser learning for an approved blueprint."""
        blueprint = task.inputs.get("blueprint", {})
        if not blueprint or not isinstance(blueprint, dict):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Valid blueprint object is required for learning",
            )
        
        # Verify blueprint has required fields
        required_fields = ["trigger_url", "test_args", "fields"]
        for field in required_fields:
            if field not in blueprint:
                return TaskResult(
                    task_id=task.id,
                    status=TaskStatus.FAILED,
                    error=f"Blueprint missing required field: {field}",
                )
        
        result = await self.dispatch("api_anything_learn", {"blueprint": blueprint})
        
        if not result.get("ok", True):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=result.get("error", "Learning failed"),
            )
        
        learned_site = result.get("site", "")
        learned_operation = result.get("operation", "")
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "blueprint": blueprint,
                "learned_site": learned_site,
                "learned_operation": learned_operation,
                "spec": result.get("spec", {}),
                "ready_for_verification": True,
            },
            source_references=[f"api_anything:learn:{learned_site}:{learned_operation}"],
        )
    
    async def _propose_and_learn(self, task: Task) -> TaskResult:
        """Propose a blueprint and immediately learn it (for automated workflows)."""
        problem = task.inputs.get("problem", "")
        if not problem:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Problem description is required",
            )
        
        # Step 1: Propose
        propose_result = await self._propose(task)
        if propose_result.status != TaskStatus.COMPLETED:
            return propose_result
        
        blueprint = propose_result.data.get("blueprint", {})
        
        # Step 2: Learn
        learn_task = Task(
            type="learn",
            inputs={"blueprint": blueprint},
            permission_scope=task.permission_scope,
        )
        learn_result = await self._learn(learn_task)
        
        return TaskResult(
            task_id=task.id,
            status=learn_result.status,
            data={
                "problem": problem,
                "blueprint": blueprint,
                "learned": learn_result.data,
            },
            error=learn_result.error,
            source_references=propose_result.source_references + learn_result.source_references,
        )