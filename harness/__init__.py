"""Orchestration feature package: sub-agent discovery & delegation.

Integration owner for shared policy, schema and configuration boundaries:
`harness/` is the single integration owner for all shared contracts.
"""
from __future__ import annotations

__all__ = ['AgentOrchestrator', 'OrchestrationError']

def __getattr__(name: str):
    if name in __all__:
        from .agent_orchestrator import AgentOrchestrator, OrchestrationError
        return {'AgentOrchestrator': AgentOrchestrator, 'OrchestrationError': OrchestrationError}[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
