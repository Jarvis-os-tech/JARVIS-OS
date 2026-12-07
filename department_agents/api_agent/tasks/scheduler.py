"""Persistent task scheduler for the Internet Intelligence Department."""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
import uuid

from .contracts import Task, TaskResult, TaskStatus, DepartmentTask, MonitoringEvent


class TaskScheduler:
    """Manages persistent scheduling of tasks and monitoring jobs."""
    
    def __init__(self, storage_dir: Path, event_callback: Optional[Callable[[MonitoringEvent], None]] = None):
        self.storage_dir = storage_dir
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.event_callback = event_callback
        self._running = False
        self._tasks: Dict[str, asyncio.Task] = {}
        self._monitoring_jobs: Dict[str, Dict[str, Any]] = {}
    
    async def start(self):
        self._running = True
        await self._load_monitoring_jobs()
        asyncio.create_task(self._monitoring_loop())
    
    async def stop(self):
        self._running = False
        for task in self._tasks.values():
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
    
    async def schedule_task(self, task: Task) -> str:
        """Schedule a one-time task for execution."""
        task.updated_at = datetime.utcnow().isoformat()
        await self._save_task(task)
        return task.id
    
    async def schedule_department_task(self, dept_task: DepartmentTask) -> str:
        """Schedule a department-level task with subtasks."""
        dept_task.status = TaskStatus.RUNNING
        await self._save_department_task(dept_task)
        return dept_task.id
    
    async def add_monitoring_job(
        self,
        job_id: str,
        interval_seconds: int,
        callback: Callable[[], Any],
        metadata: Optional[Dict[str, Any]] = None
    ):
        """Add a recurring monitoring job."""
        self._monitoring_jobs[job_id] = {
            "interval": interval_seconds,
            "callback": callback,
            "metadata": metadata or {},
            "last_run": None,
            "next_run": datetime.utcnow().isoformat(),
        }
        await self._save_monitoring_jobs()
    
    async def remove_monitoring_job(self, job_id: str):
        """Remove a monitoring job."""
        if job_id in self._monitoring_jobs:
            del self._monitoring_jobs[job_id]
            await self._save_monitoring_jobs()
    
    async def update_task_status(self, task_id: str, status: TaskStatus, progress: float = None):
        """Update task status and progress."""
        task = await self._load_task(task_id)
        if task:
            task.status = status
            if progress is not None:
                task.progress = progress
            task.updated_at = datetime.utcnow().isoformat()
            await self._save_task(task)
    
    async def complete_task(self, task_id: str, result: TaskResult):
        """Mark task as completed with result."""
        task = await self._load_task(task_id)
        if task:
            task.status = result.status
            task.progress = 1.0
            task.updated_at = datetime.utcnow().isoformat()
            await self._save_task(task)
            await self._save_result(task_id, result)
    
    async def get_task(self, task_id: str) -> Optional[Task]:
        return await self._load_task(task_id)
    
    async def get_result(self, task_id: str) -> Optional[TaskResult]:
        return await self._load_result(task_id)
    
    async def get_department_task(self, task_id: str) -> Optional[DepartmentTask]:
        return await self._load_department_task(task_id)
    
    async def emit_monitoring_event(self, event: MonitoringEvent):
        """Emit a monitoring event to JARVIS."""
        if self.event_callback:
            await self.event_callback(event)
        await self._save_monitoring_event(event)
    
    async def _monitoring_loop(self):
        while self._running:
            now = datetime.utcnow()
            for job_id, job in list(self._monitoring_jobs.items()):
                next_run = datetime.fromisoformat(job["next_run"])
                if now >= next_run:
                    try:
                        await job["callback"]()
                    except Exception as e:
                        await self.emit_monitoring_event(MonitoringEvent(
                            type="monitoring_job_failed",
                            source_integration=job_id,
                            message=f"Monitoring job {job_id} failed: {e}",
                            severity="warning",
                            data={"job_id": job_id, "error": str(e)},
                        ))
                    job["last_run"] = now.isoformat()
                    job["next_run"] = (now + timedelta(seconds=job["interval"])).isoformat()
            await self._save_monitoring_jobs()
            await asyncio.sleep(10)  # Check every 10 seconds
    
    async def _load_task(self, task_id: str) -> Optional[Task]:
        path = self.storage_dir / "tasks" / f"{task_id}.json"
        if path.exists():
            with open(path) as f:
                return Task.from_dict(json.load(f))
        return None
    
    async def _save_task(self, task: Task):
        path = self.storage_dir / "tasks" / f"{task.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            json.dump(task.to_dict(), f)
    
    async def _load_result(self, task_id: str) -> Optional[TaskResult]:
        path = self.storage_dir / "results" / f"{task_id}.json"
        if path.exists():
            with open(path) as f:
                return TaskResult.from_dict(json.load(f))
        return None
    
    async def _save_result(self, task_id: str, result: TaskResult):
        path = self.storage_dir / "results" / f"{task_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            json.dump(result.to_dict(), f)
    
    async def _load_department_task(self, task_id: str) -> Optional[DepartmentTask]:
        path = self.storage_dir / "department_tasks" / f"{task_id}.json"
        if path.exists():
            with open(path) as f:
                data = json.load(f)
                data["subtasks"] = [Task.from_dict(t) for t in data.get("subtasks", [])]
                if data.get("result"):
                    data["result"] = TaskResult.from_dict(data["result"])
                return DepartmentTask(**data)
        return None
    
    async def _save_department_task(self, task: DepartmentTask):
        path = self.storage_dir / "department_tasks" / f"{task.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            json.dump(task.to_dict(), f)
    
    async def _load_monitoring_jobs(self):
        path = self.storage_dir / "monitoring_jobs.json"
        if path.exists():
            with open(path) as f:
                self._monitoring_jobs = json.load(f)
    
    async def _save_monitoring_jobs(self):
        path = self.storage_dir / "monitoring_jobs.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        # Don't serialize callbacks
        serializable = {
            k: {k2: v2 for k2, v2 in v.items() if k2 != "callback"}
            for k, v in self._monitoring_jobs.items()
        }
        with open(path, "w") as f:
            json.dump(serializable, f)
    
    async def _save_monitoring_event(self, event: MonitoringEvent):
        path = self.storage_dir / "monitoring_events" / f"{event.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as f:
            json.dump(event.to_dict(), f)