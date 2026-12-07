"""Maintenance Agent — detects broken integrations, repairs them, reverifies, and maintains version history."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseAgent, AgentContext
from ..tasks.contracts import Task, TaskResult, TaskStatus, PermissionScope


class MaintenanceAgent(BaseAgent):
    """Detects broken integrations, repairs them, reverifies changes, and maintains version history."""
    
    name = "Maintenance Agent"
    description = "Detects broken integrations, repairs them, reverifies changes, and maintains version history"
    tools = frozenset({"api_anything_learn", "api_anything_call"})
    
    def set_registry(self, registry):
        self._registry = registry
    
    def set_verification_agent(self, agent):
        self._verification_agent = agent
    
    async def _execute(self, task: Task) -> TaskResult:
        task_type = task.type
        
        if task_type == "detect_broken":
            return await self._detect_broken(task)
        elif task_type == "repair":
            return await self._repair(task)
        elif task_type == "reverify":
            return await self._reverify(task)
        elif task_type == "rollback":
            return await self._rollback(task)
        else:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Unknown task type: {task_type}",
            )
    
    async def _detect_broken(self, task: Task) -> TaskResult:
        """Scan registry for broken/unhealthy integrations."""
        registry = getattr(self, '_registry', None)
        if not registry:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Registry not available",
            )
        
        # Get all integrations with low health
        all_integrations = registry.list_all(limit=1000)
        broken = []
        degraded = []
        
        for integration in all_integrations:
            if integration.health_score < 0.3:
                broken.append(integration.to_dict())
            elif integration.health_score < 0.6:
                degraded.append(integration.to_dict())
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMMPLETED,
            data={
                "broken_count": len(broken),
                "degraded_count": len(degraded),
                "broken": broken,
                "degraded": degraded,
            },
        )
    
    async def _repair(self, task: Task) -> TaskResult:
        """Repair a broken integration by relearning."""
        integration_id = task.inputs.get("integration_id", "")
        if not integration_id:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Integration ID is required for repair",
            )
        
        registry = getattr(self, '_registry', None)
        if not registry:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Registry not available",
            )
        
        integration = registry.get(integration_id)
        if not integration:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Integration not found: {integration_id}",
            )
        
        # Get current spec from API Anything
        ops_result = await self.dispatch("api_anything_list_operations", {"site": integration.site})
        if not ops_result.get("ok", True):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Failed to get operations: {ops_result.get('error')}",
            )
        
        # Find the operation
        operations = ops_result.get("operations", [])
        op_spec = None
        for op in operations:
            if op.get("name") == integration.operation:
                op_spec = op
                break
        
        if not op_spec:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Operation {integration.operation} not found in site {integration.site}",
            )
        
        # Build blueprint from current spec for relearning
        blueprint = {
            "trigger_url": op_spec.get("trigger_url", ""),
            "test_args": op_spec.get("test_args", [{}]),
            "fields": op_spec.get("fields", []),
            "auth_strategy": op_spec.get("auth_strategy", "none"),
        }
        
        # Attempt relearning
        learn_result = await self.dispatch("api_anything_learn", {"blueprint": blueprint})
        
        success = learn_result.get("ok", True)
        
        # Record repair attempt
        await registry.record_heal(
            integration_id,
            "relearn",
            f"Relearned {integration.site}/{integration.operation}",
            success
        )
        
        if success:
            # Register new version
            new_integration = await registry.register_from_api_anything(
                integration.site,
                integration.operation,
                "maintenance_repair"
            )
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.COMPLETED,
                data={
                    "repaired": True,
                    "new_integration_id": new_integration.id,
                    "new_version": new_integration.version,
                },
            )
        else:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=learn_result.get("error", "Repair failed"),
                data={"repaired": False},
            )
    
    async def _reverify(self, task: Task) -> TaskResult:
        """Reverify an integration after repair or periodically."""
        integration_id = task.inputs.get("integration_id", "")
        if not integration_id:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Integration ID is required for reverify",
            )
        
        registry = getattr(self, '_registry', None)
        if not registry:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Registry not available",
            )
        
        integration = registry.get(integration_id)
        if not integration:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Integration not found: {integration_id}",
            )
        
        # Delegate to verification agent
        verification_agent = getattr(self, '_verification_agent', None)
        if not verification_agent:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Verification agent not available",
            )
        
        verify_task = Task(
            type="verify",
            inputs={
                "site": integration.site,
                "operation": integration.operation,
                "test_cases": [{}],
            },
        )
        
        result = await verification_agent.execute_task(verify_task)
        
        if result.status == TaskStatus.COMPLETED and result.data.get("verification_status") == "verified":
            integration.verification_status = "verified"
            integration.last_verified = result.completed_at
            integration.health_score = min(1.0, integration.health_score + 0.1)
            registry._save_record(integration)
        
        return result
    
    async def _rollback(self, task: Task) -> TaskResult:
        """Rollback an integration to a previous version."""
        integration_id = task.inputs.get("integration_id", "")
        target_version = task.inputs.get("target_version")
        
        if not integration_id:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Integration ID is required for rollback",
            )
        
        registry = getattr(self, '_registry', None)
        if not registry:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Registry not available",
            )
        
        integration = registry.get(integration_id)
        if not integration:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Integration not found: {integration_id}",
            )
        
        # Find target version
        current = integration
        while current.previous_version_id and (target_version is None or current.version > target_version):
            prev = registry.get(current.previous_version_id)
            if not prev:
                break
            current = prev
            if target_version is not None and current.version <= target_version:
                break
        
        if current.id == integration_id:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="No previous version found to rollback to",
            )
        
        # Reactivate previous version by creating new record based on it
        rolled_back = await registry.register_from_api_anything(
            current.site,
            current.operation,
            "maintenance_rollback"
        )
        
        # Copy metadata from target version
        rolled_back.input_schema = current.input_schema
        rolled_back.output_schema = current.output_schema
        rolled_back.api_anything_spec_version = current.api_anything_spec_version
        registry._save_record(rolled_back)
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "rolled_back": True,
                "from_version": integration.version,
                "to_version": current.version,
                "new_integration_id": rolled_back.id,
            },
        )