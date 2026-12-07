"""Route API Agent tools through existing validated skill dispatchers."""
from .agents import AGENTS, AGENT_BY_TOOL, Dispatch
from .orchestrator import APIAgentDepartment as NewAPIAgentDepartment


# Re-export the new department class as the main one
APIAgentDepartment = NewAPIAgentDepartment

# Keep old AGENTS, AGENT_BY_TOOL, AGENT_NAMES for backward compatibility
from .agents import AGENTS, AGENT_BY_TOOL, AGENT_NAMES

__all__ = ["APIAgentDepartment", "AGENTS", "AGENT_BY_TOOL", "AGENT_NAMES", "Dispatch"]