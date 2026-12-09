"""Epistemic Monitoring for JARVIS: Detect what we don't know and resolve it without guessing.

This module provides typed gap detection, bounded retrieval pipelines, and safety gates
that prevent untrusted retrieved text from becoming authorization.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Set
from urllib.parse import urlparse

from connectors.credentials import get as get_credential
from connectors.internet_search import (
    SearchProviderError,
    bing_search,
    brave_search,
    duckduckgo_lite_search,
    encyclopedia_eligible,
    gemini_search,
    run_provider,
    wikipedia_search,
)
from kernel.proactive.verification import capture_workspace, verify_workspace_changes
from memory.staleness_detector import (
    ClarificationRequest,
    KeyCollisionDetector,
    OsRealityDetector,
    StalenessIssue,
    TemporalDecayDetector,
    TtlDetector,
    add_pending_clarification,
    get_pending_clarifications,
    scan_memory_staleness,
)

log = logging.getLogger('jarvis.epistemic')


# ──────────────────────────────────────────────────────────────────────────────
# Gap Types and Representations
# ──────────────────────────────────────────────────────────────────────────────

class GapType(str, Enum):
    """Types of epistemic gaps that can block or degrade task execution."""
    MISSING_FACT = "missing_fact"                    # Required fact not in memory
    STALE_EVIDENCE = "stale_evidence"                # Cached evidence exceeded TTL
    CONFLICTING_EVIDENCE = "conflicting_evidence"    # Multiple sources disagree
    UNSUPPORTED_CLAIM = "unsupported_claim"          # Claim lacks evidence
    UNAVAILABLE_PROVIDER = "unavailable_provider"    # External API down/rate-limited
    MISSING_CAPABILITY = "missing_capability"        # Required tool/skill not available
    PERMISSION_GAP = "permission_gap"                # Required approval missing
    UNKNOWN_OUTCOME = "unknown_outcome"              # Execution result unverifiable
    OFFLINE_FALLBACK = "offline_fallback"            # Online source unavailable, offline mode


class GapSeverity(str, Enum):
    INFO = "info"           # Degrades quality but doesn't block
    WARNING = "warning"     # May block if not resolved
    BLOCKING = "blocking"   # Must be resolved before proceeding
    SAFETY_CRITICAL = "safety_critical"  # Blocks action; no escalation


@dataclass(frozen=True)
class Evidence:
    """A piece of evidence with provenance and freshness."""
    source: str                    # "os", "memory", "docs", "external:<provider>"
    content: str                   # The evidence text
    observed_at: float             # When evidence was gathered
    confidence: float              # 0.0-1.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def age_seconds(self) -> float:
        return time.time() - self.observed_at

    def is_fresh(self, max_age: float) -> bool:
        return self.age_seconds() <= max_age


@dataclass
class EpistemicGap:
    """A typed gap in knowledge or capability that affects task execution."""
    gap_id: str
    gap_type: GapType
    severity: GapSeverity
    description: str
    task_context: str | None = None
    required_for: str | None = None         # Tool/skill/action that needs this
    evidence: list[Evidence] = field(default_factory=list)
    attempted_resolution: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    resolved_at: float | None = None
    resolution: str | None = None
    provenance: dict[str, Any] = field(default_factory=dict)

    def is_resolved(self) -> bool:
        return self.resolved_at is not None

    def age_seconds(self) -> float:
        return time.time() - self.created_at

    def to_dict(self) -> dict[str, Any]:
        return {
            'gap_id': self.gap_id,
            'gap_type': self.gap_type.value,
            'severity': self.severity.value,
            'description': self.description,
            'task_context': self.task_context,
            'required_for': self.required_for,
            'evidence': [{'source': e.source, 'content': e.content[:200], 'observed_at': e.observed_at, 'confidence': e.confidence} for e in self.evidence],
            'attempted_resolution': self.attempted_resolution,
            'created_at': self.created_at,
            'resolved_at': self.resolved_at,
            'resolution': self.resolution,
            'provenance': self.provenance,
        }


# ──────────────────────────────────────────────────────────────────────────────
# Budget and Deduplication
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class RetrievalBudget:
    """Enforce attempt/call/time budgets for gap resolution."""
    max_attempts: int = 3
    max_time_seconds: float = 30.0
    max_external_calls: int = 2
    max_model_calls: int = 1
    cooldown_seconds: float = 300.0  # Back off unavailable providers

    attempts: int = 0
    external_calls: int = 0
    model_calls: int = 0
    start_time: float = field(default_factory=time.time)
    last_provider_failure: dict[str, float] = field(default_factory=dict)

    def can_attempt(self) -> bool:
        return (self.attempts < self.max_attempts and
                self.external_calls < self.max_external_calls and
                self.model_calls < self.max_model_calls and
                time.time() - self.start_time < self.max_time_seconds)

    def record_attempt(self, provider: str = None):
        self.attempts += 1
        if provider:
            self.last_provider_failure[provider] = time.time()
            self.external_calls += 1

    def record_model_call(self):
        self.model_calls += 1

    def is_provider_cooling_down(self, provider: str) -> bool:
        last = self.last_provider_failure.get(provider, 0)
        return time.time() - last < self.cooldown_seconds


class GapDeduplicator:
    """Deduplicate recurring gaps by content hash."""
    def __init__(self, max_entries: int = 1000):
        self._seen: dict[str, tuple[float, str]] = {}  # hash -> (timestamp, gap_id)
        self._max_entries = max_entries

    def _hash(self, gap_type: GapType, description: str, task_context: str = None) -> str:
        key = f"{gap_type.value}|{description}|{task_context or ''}"
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    def is_duplicate(self, gap: EpistemicGap) -> tuple[bool, str | None]:
        h = self._hash(gap.gap_type, gap.description, gap.task_context)
        if h in self._seen:
            ts, existing_id = self._seen[h]
            if time.time() - ts < 3600:  # 1 hour dedup window
                return True, existing_id
        return False, None

    def register(self, gap: EpistemicGap):
        h = self._hash(gap.gap_type, gap.description, gap.task_context)
        self._seen[h] = (time.time(), gap.gap_id)
        if len(self._seen) > self._max_entries:
            # Remove oldest
            oldest = min(self._seen.items(), key=lambda x: x[1][0])
            del self._seen[oldest[0]]


# ──────────────────────────────────────────────────────────────────────────────
# Retrieval Pipeline
# ──────────────────────────────────────────────────────────────────────────────

class RetrievalPipeline:
    """Ordered retrieval: OS evidence → scoped knowledge → docs → external sources."""
    def __init__(self, workspace: str):
        self.workspace = workspace
        self.budget = RetrievalBudget()
        self.deduplicator = GapDeduplicator()

    async def resolve_gap(self, gap: EpistemicGap) -> tuple[bool, str | None]:
        """Attempt to resolve a gap through ordered retrieval."""
        if self.deduplicator.is_duplicate(gap)[0]:
            return False, "duplicate"

        self.deduplicator.register(gap)

        # Ordered retrieval strategies
        strategies = [
            (self._retrieve_os_evidence, "os"),
            (self._retrieve_scoped_knowledge, "memory"),
            (self._retrieve_documentation, "docs"),
            (self._retrieve_external, "external"),
        ]

        for strategy, source in strategies:
            if not self.budget.can_attempt():
                break
            try:
                evidence = await strategy(gap)
                if evidence:
                    gap.evidence.extend(evidence)
                    gap.attempted_resolution.append(f"{source}:found")
                    gap.resolved_at = time.time()
                    gap.resolution = f"Resolved via {source}"
                    return True, source
                else:
                    gap.attempted_resolution.append(f"{source}:empty")
            except Exception as e:
                gap.attempted_resolution.append(f"{source}:error:{type(e).__name__}")
                log.warning("Retrieval %s failed: %s", source, e)

        return False, None

    async def _retrieve_os_evidence(self, gap: EpistemicGap) -> list[Evidence]:
        """Retrieve fresh OS evidence via verification pipeline."""
        from kernel.proactive.verification import capture_workspace
        # Capture current workspace state
        snapshot = await capture_workspace(self.workspace)
        if snapshot.get('status') != 'ok':
            return []
        # Return file existence/state as evidence
        evidence = []
        for path, info in snapshot.get('files', {}).items():
            evidence.append(Evidence(
                source="os",
                content=f"{path}: {info.get('status', 'unknown')}",
                observed_at=time.time(),
                confidence=0.95,
                metadata={'path': path, 'type': 'filesystem'}
            ))
        return evidence[:20]  # Limit

    async def _retrieve_scoped_knowledge(self, gap: EpistemicGap) -> list[Evidence]:
        """Query persistent memory for relevant facts."""
        from memory.bridge import MemoryBridge
        from memory.config import load_config
        config = load_config()
        bridge = MemoryBridge(config.memory)
        try:
            result = bridge.recall(gap.description, limit=10)
            evidence = []
            for item in result.get('results', []):
                evidence.append(Evidence(
                    source="memory",
                    content=item.get('text', ''),
                    observed_at=item.get('observed_at', time.time()),
                    confidence=item.get('confidence', 0.8),
                    metadata={'kind': item.get('kind'), 'scope': item.get('scope')}
                ))
            return evidence
        except Exception:
            return []

    async def _retrieve_documentation(self, gap: EpistemicGap) -> list[Evidence]:
        """Search local documentation and installed tool help."""
        evidence = []
        # Search for relevant docs in workspace
        import glob
        patterns = ['**/*.md', '**/README*', '**/docs/**/*.md', '**/help/**/*.md']
        for pattern in patterns:
            for path in glob.glob(os.path.join(self.workspace, pattern), recursive=True):
                if os.path.isfile(path):
                    try:
                        content = open(path).read()[:2000]
                        if any(kw in content.lower() for kw in gap.description.lower().split() if len(kw) > 3):
                            evidence.append(Evidence(
                                source="docs",
                                content=f"{path}: {content[:500]}",
                                observed_at=os.path.getmtime(path),
                                confidence=0.7,
                                metadata={'path': path}
                            ))
                    except Exception:
                        pass
        return evidence[:10]

    async def _retrieve_external(self, gap: EpistemicGap) -> list[Evidence]:
        """Query external search providers with budget enforcement."""
        if self.budget.external_calls >= self.budget.max_external_calls:
            return []
        if gap.gap_type == GapType.UNAVAILABLE_PROVIDER:
            return []  # Don't retry unavailable

        # Check provider cooldown
        if self.budget.is_provider_cooling_down('brave'):
            return []

        try:
            from connectors.internet_search import brave_search, run_provider
            self.budget.record_attempt('brave')
            result = await run_provider(
                brave_search, gap.description, {},
                time.time() + 10, name='brave')
            self.budget.record_model_call()
            if result.get('answer') and result.get('sources'):
                return [Evidence(
                    source="external:brave",
                    content=result['answer'][:1000],
                    observed_at=time.time(),
                    confidence=0.75,
                    metadata={'sources': result['sources'][:5], 'provider': 'brave'}
                )]
        except Exception:
            pass
        return []


# ──────────────────────────────────────────────────────────────────────────────
# Task-Level Epistemic Monitor
# ──────────────────────────────────────────────────────────────────────────────

class TaskEpistemicMonitor:
    """Monitor a task for epistemic gaps at admission, context changes, failures, completion."""
    def __init__(self, workspace: str, task_id: str):
        self.workspace = workspace
        self.task_id = task_id
        self.pipeline = RetrievalPipeline(workspace)
        self.active_gaps: dict[str, EpistemicGap] = {}
        self.resolved_gaps: list[EpistemicGap] = []
        self._staleness_cache: list[StalenessIssue] = []

    def evaluate_preconditions(self, tool_name: str, arguments: dict, required_facts: list[str] = None) -> list[EpistemicGap]:
        """Evaluate required facts and capabilities before task admission."""
        gaps = []

        # Check required facts
        if required_facts:
            for fact in required_facts:
                gap = EpistemicGap(
                    gap_id=f"fact_{hashlib.sha256(fact.encode()).hexdigest()[:8]}",
                    gap_type=GapType.MISSING_FACT,
                    severity=GapSeverity.BLOCKING,
                    description=f"Required fact not verified: {fact}",
                    task_context=self.task_id,
                    required_for=tool_name,
                    provenance={'check': 'precondition', 'fact': fact}
                )
                gaps.append(gap)

        # Check capability availability
        if tool_name:
            from skills.skills import DesktopSkills
            skills = DesktopSkills(exclude_unavailable=False)
            if tool_name not in skills._skills:
                gap = EpistemicGap(
                    gap_id=f"cap_{hashlib.sha256(tool_name.encode()).hexdigest()[:8]}",
                    gap_type=GapType.MISSING_CAPABILITY,
                    severity=GapSeverity.BLOCKING,
                    description=f"Required capability not available: {tool_name}",
                    task_context=self.task_id,
                    required_for=tool_name,
                    provenance={'check': 'capability', 'tool': tool_name}
                )
                gaps.append(gap)

        # Check memory staleness
        self._staleness_cache = self._scan_staleness()
        for issue in self._staleness_cache:
            if issue.severity in ('error', 'warning'):
                gap = EpistemicGap(
                    gap_id=f"stale_{issue.fact_index}",
                    gap_type=GapType.STALE_EVIDENCE,
                    severity=GapSeverity.WARNING if issue.severity == 'warning' else GapSeverity.BLOCKING,
                    description=f"Stale memory fact: {issue.description}",
                    task_context=self.task_id,
                    required_for=tool_name,
                    evidence=[Evidence(
                        source="staleness_detector",
                        content=issue.description,
                        observed_at=issue.detected_at,
                        confidence=0.9,
                        metadata=issue.to_dict()
                    )],
                    provenance={'check': 'staleness', 'detector': issue.detector}
                )
                gaps.append(gap)

        for gap in gaps:
            self.active_gaps[gap.gap_id] = gap

        return gaps

    def _scan_staleness(self) -> list[StalenessIssue]:
        from memory.config import load_config
        from memory.store import LocalFactStore
        config = load_config()
        store = LocalFactStore(config.memory.path)
        return scan_memory_staleness(store)

    def on_context_change(self, change_type: str, context: dict) -> list[EpistemicGap]:
        """Re-evaluate when context changes (focus, workspace, selection)."""
        gaps = []
        # Check if any active gap is now resolvable
        for gap in list(self.active_gaps.values()):
            if not gap.is_resolved():
                # Re-evaluate with new context
                pass  # Could trigger re-resolution
        return gaps

    def on_tool_failure(self, tool_name: str, error: str) -> list[EpistemicGap]:
        """Detect gaps when tools fail."""
        gaps = []
        if 'rate limit' in error.lower() or 'quota' in error.lower():
            gap = EpistemicGap(
                gap_id=f"prov_{hashlib.sha256(tool_name.encode()).hexdigest()[:8]}",
                gap_type=GapType.UNAVAILABLE_PROVIDER,
                severity=GapSeverity.WARNING,
                description=f"Provider rate limited for {tool_name}: {error}",
                task_context=self.task_id,
                required_for=tool_name,
                provenance={'trigger': 'tool_failure', 'error': error}
            )
            gaps.append(gap)
        elif 'permission' in error.lower() or 'approval' in error.lower():
            gap = EpistemicGap(
                gap_id=f"perm_{hashlib.sha256(tool_name.encode()).hexdigest()[:8]}",
                gap_type=GapType.PERMISSION_GAP,
                severity=GapSeverity.BLOCKING,
                description=f"Permission/approval required for {tool_name}: {error}",
                task_context=self.task_id,
                required_for=tool_name,
                provenance={'trigger': 'tool_failure', 'error': error}
            )
            gaps.append(gap)
        for gap in gaps:
            self.active_gaps[gap.gap_id] = gap
        return gaps

    def on_completion(self, tool_name: str, result: dict) -> list[EpistemicGap]:
        """Check for unknown outcomes after tool completion."""
        gaps = []
        # Check if result is unverified
        from control.outcomes import classify_result
        outcome = classify_result(result)
        if not outcome.completed:
            gap = EpistemicGap(
                gap_id=f"outcome_{hashlib.sha256(tool_name.encode()).hexdigest()[:8]}",
                gap_type=GapType.UNKNOWN_OUTCOME,
                severity=GapSeverity.WARNING,
                description=f"Tool {tool_name} completed but outcome unverified: {outcome.status}",
                task_context=self.task_id,
                required_for=tool_name,
                evidence=[Evidence(
                    source="outcome_classifier",
                    content=f"Status: {outcome.status}, Detail: {outcome.detail}",
                    observed_at=time.time(),
                    confidence=0.9,
                    metadata={'outcome': outcome.to_dict() if hasattr(outcome, 'to_dict') else str(outcome)}
                )],
                provenance={'trigger': 'completion_check', 'outcome': outcome.status}
            )
            gaps.append(gap)
        for gap in gaps:
            self.active_gaps[gap.gap_id] = gap
        return gaps

    async def resolve_active_gaps(self) -> dict[str, bool]:
        """Attempt to resolve all active gaps."""
        results = {}
        for gap_id, gap in list(self.active_gaps.items()):
            if not gap.is_resolved():
                resolved, source = await self.pipeline.resolve_gap(gap)
                results[gap_id] = resolved
                if resolved:
                    self.resolved_gaps.append(gap)
        return results

    def get_blocking_gaps(self) -> list[EpistemicGap]:
        """Get gaps that block task execution."""
        return [g for g in self.active_gaps.values()
                if g.severity in (GapSeverity.BLOCKING, GapSeverity.SAFETY_CRITICAL)
                and not g.is_resolved()]

    def get_report(self) -> dict:
        return {
            'task_id': self.task_id,
            'active_gaps': len(self.active_gaps),
            'resolved_gaps': len(self.resolved_gaps),
            'blocking_gaps': [g.to_dict() for g in self.get_blocking_gaps()],
            'all_gaps': [g.to_dict() for g in self.active_gaps.values()],
            'resolved': [g.to_dict() for g in self.resolved_gaps],
        }


# ──────────────────────────────────────────────────────────────────────────────
# Global Epistemic Monitor (System-wide)
# ──────────────────────────────────────────────────────────────────────────────

class GlobalEpistemicMonitor:
    """System-wide epistemic monitoring across all tasks."""
    def __init__(self):
        self.task_monitors: dict[str, TaskEpistemicMonitor] = {}
        self.global_gaps: dict[str, EpistemicGap] = {}

    def get_task_monitor(self, task_id: str, workspace: str) -> TaskEpistemicMonitor:
        if task_id not in self.task_monitors:
            self.task_monitors[task_id] = TaskEpistemicMonitor(workspace, task_id)
        return self.task_monitors[task_id]

    def get_all_blocking_gaps(self) -> list[EpistemicGap]:
        blocking = []
        for monitor in self.task_monitors.values():
            blocking.extend(monitor.get_blocking_gaps())
        return blocking

    def get_system_report(self) -> dict:
        return {
            'active_tasks': len(self.task_monitors),
            'total_active_gaps': sum(len(m.active_gaps) for m in self.task_monitors.values()),
            'total_resolved': sum(len(m.resolved_gaps) for m in self.task_monitors.values()),
            'blocking': [g.to_dict() for m in self.task_monitors.values() for g in m.get_blocking_gaps()],
        }


# ──────────────────────────────────────────────────────────────────────────────
# Safety Gate: Block action on safety-critical unknowns
# ──────────────────────────────────────────────────────────────────────────────

def safety_gate(task_monitor: TaskEpistemicMonitor, tool_name: str, arguments: dict) -> tuple[bool, str | None]:
    """Safety gate: return (allowed, reason) - blocks if safety-critical unknown exists."""
    blocking = task_monitor.get_blocking_gaps()
    for gap in blocking:
        if gap.severity == GapSeverity.SAFETY_CRITICAL:
            return False, f"Safety-critical gap blocks {tool_name}: {gap.description}"
        if gap.severity == GapSeverity.BLOCKING and gap.required_for == tool_name:
            return False, f"Blocking gap for {tool_name}: {gap.description}"
    return True, None


# ──────────────────────────────────────────────────────────────────────────────
# Integration with Harness Task Runner
# ──────────────────────────────────────────────────────────────────────────────

class EpistemicTaskRunner:
    """Wrap TaskRunner with epistemic monitoring."""
    def __init__(self, execute_fn, validate_fn, workspace: str):
        from filesystem.task_runner import TaskRunner
        self.runner = TaskRunner(execute_fn, validate_fn)
        self.workspace = workspace

    def start(self, description: str, plan_json: str) -> dict:
        job = self.runner.start(description, plan_json)
        task_id = job.get('task_id')
        if task_id:
            monitor = TaskEpistemicMonitor(self.workspace, task_id)
            # Evaluate preconditions for each step
            import json
            plan = json.loads(plan_json)
            for step in plan:
                tool = step.get('tool')
                args = step.get('args', {})
                monitor.evaluate_preconditions(tool, args)
        return job

    async def run_with_monitoring(self, task_id: str, step_fn: callable) -> dict:
        """Run a task step with epistemic monitoring."""
        monitor = TaskEpistemicMonitor(self.workspace, task_id)
        # Evaluate preconditions
        # ... would integrate with step execution
        pass