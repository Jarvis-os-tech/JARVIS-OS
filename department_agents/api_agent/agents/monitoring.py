"""Monitoring Agent — scheduled checks, change detection, and proactive event delivery."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseAgent, AgentContext
from ..tasks.contracts import Task, TaskResult, TaskStatus, PermissionScope, MonitoringEvent


class MonitoringAgent(BaseAgent):
    """Performs scheduled checks, detects meaningful data changes, and delivers proactive events to JARVIS."""
    
    name = "Monitoring Agent"
    description = "Performs scheduled checks, detects meaningful data changes, and delivers proactive events"
    tools = frozenset({"api_anything_call", "api_anything_batch"})
    
    async def _execute(self, task: Task) -> TaskResult:
        task_type = task.type
        
        if task_type == "schedule_check":
            return await self._schedule_check(task)
        elif task_type == "run_check":
            return await self._run_check(task)
        elif task_type == "detect_changes":
            return await self._detect_changes(task)
        elif task_type == "list_scheduled":
            return await self._list_scheduled(task)
        else:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Unknown task type: {task_type}",
            )
    
    async def _schedule_check(self, task: Task) -> TaskResult:
        """Schedule a recurring monitoring check."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        args = task.inputs.get("args", {})
        interval_seconds = task.inputs.get("interval_seconds", 3600)  # Default 1 hour
        change_detection = task.inputs.get("change_detection", True)
        job_id = task.inputs.get("job_id", f"monitor_{site}_{operation}")
        
        if not site or not operation:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Both 'site' and 'operation' are required",
            )
        
        scheduler = getattr(self, '_scheduler', None)
        if not scheduler:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Scheduler not available",
            )
        
        async def monitoring_callback():
            await self._run_scheduled_check(job_id, site, operation, args, change_detection)
        
        await scheduler.add_monitoring_job(
            job_id=job_id,
            interval_seconds=interval_seconds,
            callback=monitoring_callback,
            metadata={
                "site": site,
                "operation": operation,
                "args": args,
                "change_detection": change_detection,
            }
        )
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "job_id": job_id,
                "site": site,
                "operation": operation,
                "interval_seconds": interval_seconds,
                "scheduled": True,
            },
        )
    
    async def _run_check(self, task: Task) -> TaskResult:
        """Run a one-time monitoring check."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        args = task.inputs.get("args", {})
        change_detection = task.inputs.get("change_detection", True)
        
        return await self._run_scheduled_check(
            f"manual_{site}_{operation}",
            site, operation, args, change_detection
        )
    
    async def _run_scheduled_check(
        self,
        job_id: str,
        site: str,
        operation: str,
        args: Dict[str, Any],
        change_detection: bool
    ) -> TaskResult:
        """Execute a monitoring check and detect changes."""
        # Execute the operation
        result = await self.dispatch("api_anything_call", {
            "site": site,
            "op": operation,
            "args": args,
        })
        
        if not result.get("ok", True):
            # Emit failure event
            await self._emit_event(MonitoringEvent(
                type="integration_failed",
                source_integration=f"{site}/{operation}",
                message=f"Monitoring check failed for {site}/{operation}: {result.get('error')}",
                severity="warning",
                data={"job_id": job_id, "error": result.get("error")},
            ))
            return TaskResult(
                task_id=job_id,
                status=TaskStatus.FAILED,
                error=result.get("error"),
            )
        
        current_data = result.get("data")
        
        # Change detection
        changed = False
        change_details = {}
        
        if change_detection:
            changed, change_details = await self._check_for_changes(job_id, current_data)
        
        # Emit event if changed
        if changed:
            await self._emit_event(MonitoringEvent(
                type="change_detected",
                source_integration=f"{site}/{operation}",
                message=f"Change detected in {site}/{operation}",
                severity="info",
                data={
                    "job_id": job_id,
                    "change_details": change_details,
                    "current_data_sample": str(current_data)[:500],
                },
            ))
        
        return TaskResult(
            task_id=job_id,
            status=TaskStatus.COMPLETED,
            data={
                "site": site,
                "operation": operation,
                "changed": changed,
                "change_details": change_details,
                "data": current_data,
            },
        )
    
    async def _check_for_changes(self, job_id: str, current_data: Any) -> tuple[bool, Dict[str, Any]]:
        """Compare current data with previous snapshot."""
        memory = getattr(self, '_memory', None)
        if not memory:
            # First run - store baseline
            return False, {"reason": "baseline_stored"}
        
        # Get previous data
        previous = await memory.read(f"monitoring/{job_id}/last_data")
        
        # Store current as new baseline
        await memory.write(f"monitoring/{job_id}/last_data", current_data)
        
        if previous is None:
            return False, {"reason": "first_run"}
        
        # Simple change detection - can be enhanced
        changed = current_data != previous
        
        if changed:
            # Calculate diff
            diff = self._calculate_diff(previous, current_data)
            return True, diff
        
        return False, {}
    
    def _calculate_diff(self, old: Any, new: Any) -> Dict[str, Any]:
        """Calculate difference between old and new data."""
        if type(old) != type(new):
            return {"type_changed": True, "old_type": type(old).__name__, "new_type": type(new).__name__}
        
        if isinstance(old, dict) and isinstance(new, dict):
            old_keys = set(old.keys())
            new_keys = set(new.keys())
            added = new_keys - old_keys
            removed = old_keys - new_keys
            common = old_keys & new_keys
            modified = {k for k in common if old[k] != new[k]}
            return {
                "type": "dict",
                "added_keys": list(added),
                "removed_keys": list(removed),
                "modified_keys": list(modified),
            }
        
        if isinstance(old, list) and isinstance(new, list):
            return {
                "type": "list",
                "old_length": len(old),
                "new_length": len(new),
                "length_changed": len(old) != len(new),
            }
        
        return {"type": "value", "changed": old != new}
    
    async def _detect_changes(self, task: Task) -> TaskResult:
        """Run change detection on a specific integration."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        args = task.inputs.get("args", {})
        
        job_id = f"detect_{site}_{operation}"
        return await self._run_scheduled_check(job_id, site, operation, args, True)
    
    async def _list_scheduled(self, task: Task) -> TaskResult:
        """List all scheduled monitoring jobs."""
        scheduler = getattr(self, '_scheduler', None)
        if not scheduler:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Scheduler not available",
            )
        
        jobs = []
        for job_id, job in scheduler._monitoring_jobs.items():
            jobs.append({
                "job_id": job_id,
                "interval_seconds": job["interval"],
                "metadata": job["metadata"],
                "last_run": job["last_run"],
                "next_run": job["next_run"],
            })
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={"jobs": jobs},
        )
    
    async def _emit_event(self, event: MonitoringEvent):
        """Emit a monitoring event to JARVIS."""
        scheduler = getattr(self, '_scheduler', None)
        if scheduler and hasattr(scheduler, 'emit_monitoring_event'):
            await scheduler.emit_monitoring_event(event)
        
        # Also store in memory for audit
        memory = getattr(self, '_memory', None)
        if memory:
            await memory.write(f"events/{event.id}", event.to_dict(), tags=["monitoring_event"])
    
    def set_scheduler(self, scheduler):
        self._scheduler = scheduler
    
    def set_memory(self, memory):
        self._memory = memory
    
    def set_verification_agent(self, agent):
        self._verification_agent = agent