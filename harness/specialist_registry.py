"""Specialist role registry for JARVIS multi-agent orchestration.

Extends the existing AgentOrchestrator with bounded specialist roles:
- perception: OS awareness, desktop context, sensor fusion
- knowledge_retrieval: memory queries, document indexing, semantic search
- services_processes: systemd, process supervision, service health
- packages: pacman/AUR, dependency resolution, version management
- files_storage: filesystem operations, Btrfs/Snapper, backup/restore
- networking: NetworkManager, DNS, firewall, connectivity
- desktop_control: Hyprland, window management, input, display
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SpecialistRole(str, Enum):
    """Registered specialist roles for task delegation."""
    PERCEPTION = "perception"
    KNOWLEDGE_RETRIEVAL = "knowledge_retrieval"
    SERVICES_PROCESSES = "services_processes"
    PACKAGES = "packages"
    FILES_STORAGE = "files_storage"
    NETWORKING = "networking"
    DESKTOP_CONTROL = "desktop_control"


@dataclass
class SpecialistCapability:
    """A single capability offered by a specialist."""
    name: str
    description: str
    tool_name: str
    parameters_json_schema: dict[str, Any]
    acceptance_predicate: Callable[[dict[str, Any]], Awaitable[bool]] | None = None
    resource_budget: dict[str, Any] = field(default_factory=dict)
    model_preference: str = "auto"  # "small", "strong", "auto"


@dataclass
class SpecialistRegistration:
    """Registration record for a specialist."""
    role: SpecialistRole
    name: str
    description: str
    capabilities: list[SpecialistCapability]
    executor: str  # agent CLI name (codex, claude, etc.)
    model_budget: dict[str, Any] = field(default_factory=dict)
    max_parallel: int = 1
    requires_approval: bool = False


@dataclass
class BoundedTask:
    """A decomposed task with all execution constraints."""
    task_id: str
    specialist_role: SpecialistRole
    capability: str
    prompt: str
    arguments: dict[str, Any]
    dependencies: list[str] = field(default_factory=list)
    deadline_seconds: float | None = None
    resource_budget: dict[str, Any] = field(default_factory=dict)
    acceptance_predicate: Callable[[dict[str, Any]], Awaitable[bool]] | None = None
    context_references: list[str] = field(default_factory=list)
    checkpoint_data: dict[str, Any] = field(default_factory=dict)
    max_retries: int = 1
    priority: int = 0


class SpecialistRegistry:
    """Registry of specialist roles and their capabilities."""

    def __init__(self):
        self._specialists: dict[SpecialistRole, SpecialistRegistration] = {}
        self._capability_index: dict[str, SpecialistRole] = {}

    def register(self, registration: SpecialistRegistration) -> None:
        """Register a specialist role."""
        if registration.role in self._specialists:
            raise ValueError(f"Specialist role {registration.role} already registered")
        self._specialists[registration.role] = registration
        for cap in registration.capabilities:
            self._capability_index[cap.tool_name] = registration.role

    def get_specialist(self, role: SpecialistRole) -> SpecialistRegistration | None:
        return self._specialists.get(role)

    def find_specialist_for_tool(self, tool_name: str) -> SpecialistRole | None:
        return self._capability_index.get(tool_name)

    def list_specialists(self) -> list[SpecialistRegistration]:
        return list(self._specialists.values())

    def get_capabilities(self, role: SpecialistRole) -> list[SpecialistCapability]:
        specialist = self._specialists.get(role)
        return specialist.capabilities if specialist else []


async def _accept_successful_receipt(result: dict[str, Any]) -> bool:
    """Require an explicit success status in an awaitable predicate."""
    return result.get("status") == "success"


# Default specialist registrations matching roadmap Phase 4
def create_default_registry() -> SpecialistRegistry:
    registry = SpecialistRegistry()

    # Perception specialist
    registry.register(SpecialistRegistration(
        role=SpecialistRole.PERCEPTION,
        name="OS Perception",
        description="Desktop awareness, workspace context, sensor fusion, active window metadata",
        capabilities=[
            SpecialistCapability(
                name="workspace_status",
                description="Get current workspace snapshot (OS, window, selection, terminal)",
                tool_name="workspace_awareness",
                parameters_json_schema={"type": "object", "properties": {"action": {"type": "string", "enum": ["status", "pause", "resume"]}}, "required": []},
                model_preference="small"
            ),
            SpecialistCapability(
                name="desktop_context",
                description="Get compact read-only desktop state (audio, battery, brightness, network, workspace)",
                tool_name="system.context",
                parameters_json_schema={"type": "object", "properties": {}},
                model_preference="small"
            ),
            SpecialistCapability(
                name="hypr_query",
                description="Query Hyprland state (active window, workspaces, monitors, clients)",
                tool_name="hypr_query",
                parameters_json_schema={"type": "object", "properties": {"kind": {"type": "string", "enum": ["activewindow", "activeworkspace", "monitors", "workspaces", "clients"]}}, "required": ["kind"]},
                model_preference="small"
            ),
        ],
        executor="codex",
        model_budget={"max_tokens": 2048, "prefer_small": True},
        max_parallel=2,
        requires_approval=False
    ))

    # Knowledge Retrieval specialist
    registry.register(SpecialistRegistration(
        role=SpecialistRole.KNOWLEDGE_RETRIEVAL,
        name="Memory & Knowledge",
        description="Persistent memory queries, document indexing, semantic search, conversation recall",
        capabilities=[
            SpecialistCapability(
                name="recall_memory",
                description="Search persistent memory across conversations, facts, preferences",
                tool_name="recall_memory",
                parameters_json_schema={"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 50}, "category": {"type": "string", "enum": ["all", "preferences", "personal", "facts", "instructions", "projects", "decisions", "goals", "conversations", "documents"]}, "scope": {"type": "string"}}, "required": ["query"]},
                model_preference="auto"
            ),
            SpecialistCapability(
                name="recall_conversation",
                description="Recall past conversation turns and dialogue history",
                tool_name="recall_conversation",
                parameters_json_schema={"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 50}, "device": {"type": "string", "enum": ["all", "pc", "mobile"]}}, "required": ["query"]},
                model_preference="auto"
            ),
            SpecialistCapability(
                name="index_document",
                description="Index a document into memory for later retrieval",
                tool_name="index_memory_document",
                parameters_json_schema={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
                model_preference="auto"
            ),
            SpecialistCapability(
                name="memory_status",
                description="Get memory system status and statistics",
                tool_name="memory_status",
                parameters_json_schema={"type": "object", "properties": {}},
                model_preference="small"
            ),
            SpecialistCapability(
                name="sync_vault",
                description="Sync memory with Obsidian vault",
                tool_name="sync_memory_vault",
                parameters_json_schema={"type": "object", "properties": {}},
                model_preference="small"
            ),
        ],
        executor="codex",
        model_budget={"max_tokens": 4096},
        max_parallel=1,
        requires_approval=False
    ))

    # Services & Processes specialist
    registry.register(SpecialistRegistration(
        role=SpecialistRole.SERVICES_PROCESSES,
        name="System Services",
        description="Systemd service management, process supervision, service health monitoring",
        capabilities=[
            SpecialistCapability(
                name="system_query",
                description="Query systemd service status and journal",
                tool_name="system_query",
                parameters_json_schema={"type": "object", "properties": {"service": {"type": "string"}, "action": {"type": "string", "enum": ["status", "logs", "is-active", "is-enabled"]}}, "required": ["service"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="system_control",
                description="Control system services (start/stop/restart/enable/disable)",
                tool_name="system_control",
                parameters_json_schema={"type": "object", "properties": {"service": {"type": "string"}, "action": {"type": "string", "enum": ["start", "stop", "restart", "enable", "disable", "reload"]}}, "required": ["service", "action"]},
                model_preference="small",
                acceptance_predicate=_accept_successful_receipt,
                resource_budget={"requires_confirmation": True}
            ),
        ],
        executor="codex",
        model_budget={"max_tokens": 2048},
        max_parallel=1,
        requires_approval=True
    ))

    # Packages specialist
    registry.register(SpecialistRegistration(
        role=SpecialistRole.PACKAGES,
        name="Package Management",
        description="Pacman/AUR package operations, dependency resolution, version management",
        capabilities=[
            SpecialistCapability(
                name="package_search",
                description="Search packages in repositories",
                tool_name="omarchy_cli",
                parameters_json_schema={"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="package_install",
                description="Install packages via pacman/AUR",
                tool_name="omarchy_cli",
                parameters_json_schema={"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
                model_preference="small",
                acceptance_predicate=_accept_successful_receipt,
                resource_budget={"requires_confirmation": True}
            ),
        ],
        executor="codex",
        model_budget={"max_tokens": 2048},
        max_parallel=1,
        requires_approval=True
    ))

    # Files & Storage specialist
    registry.register(SpecialistRegistration(
        role=SpecialistRole.FILES_STORAGE,
        name="Filesystem & Storage",
        description="File operations, Btrfs/Snapper snapshots, backup/restore, disk management",
        capabilities=[
            SpecialistCapability(
                name="file_operation",
                description="Read, write, list, search, copy, move, delete files and directories",
                tool_name="file_operation",
                parameters_json_schema={"type": "object", "properties": {"action": {"type": "string", "enum": ["read", "write", "append", "list", "make_dir", "copy", "move", "delete", "search", "grep", "inspect", "navigate", "recent"]}, "path": {"type": "string"}, "content": {"type": "string"}, "destination": {"type": "string"}, "query": {"type": "string"}}, "required": ["action", "path"]},
                model_preference="auto"
            ),
            SpecialistCapability(
                name="btrfs_snapshot",
                description="Create/manage Btrfs snapshots via Snapper",
                tool_name="omarchy_cli",
                parameters_json_schema={"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
                model_preference="small",
                acceptance_predicate=_accept_successful_receipt
            ),
        ],
        executor="codex",
        model_budget={"max_tokens": 2048},
        max_parallel=2,
        requires_approval=False
    ))

    # Networking specialist
    registry.register(SpecialistRegistration(
        role=SpecialistRole.NETWORKING,
        name="Network Management",
        description="NetworkManager, DNS, firewall, connectivity diagnostics",
        capabilities=[
            SpecialistCapability(
                name="network_status",
                description="Query NetworkManager status and connections",
                tool_name="omarchy_cli",
                parameters_json_schema={"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="firewall_control",
                description="UFW firewall rule management",
                tool_name="omarchy_cli",
                parameters_json_schema={"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
                model_preference="small",
                acceptance_predicate=_accept_successful_receipt,
                resource_budget={"requires_confirmation": True}
            ),
        ],
        executor="codex",
        model_budget={"max_tokens": 2048},
        max_parallel=1,
        requires_approval=True
    ))

    # Desktop Control specialist
    registry.register(SpecialistRegistration(
        role=SpecialistRole.DESKTOP_CONTROL,
        name="Desktop Control",
        description="Hyprland window management, input, display, launcher, clipboard",
        capabilities=[
            SpecialistCapability(
                name="launch_app",
                description="Launch application by desktop entry ID",
                tool_name="launch_app",
                parameters_json_schema={"type": "object", "properties": {"app": {"type": "string"}, "url": {"type": "string"}}, "required": ["app"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="close_app",
                description="Close application windows",
                tool_name="close_app",
                parameters_json_schema={"type": "object", "properties": {"app": {"type": "string"}}, "required": ["app"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="switch_workspace",
                description="Switch Hyprland workspace",
                tool_name="switch_workspace",
                parameters_json_schema={"type": "object", "properties": {"workspace": {"oneOf": [{"type": "integer", "minimum": 1, "maximum": 10}, {"type": "string", "enum": ["next", "previous"]}]}}, "required": ["workspace"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="send_shortcut",
                description="Send key combination to window",
                tool_name="send_shortcut",
                parameters_json_schema={"type": "object", "properties": {"mods": {"type": "string"}, "key": {"type": "string"}, "window": {"type": "string"}}, "required": ["mods", "key"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="compose_windows",
                description="Open multiple windows in organized layout",
                tool_name="compose_windows",
                parameters_json_schema={"type": "object", "properties": {"panes": {"type": "array", "items": {"type": "object", "properties": {"kind": {"type": "string", "enum": ["terminal", "app", "web"]}, "app": {"type": "string"}, "url": {"type": "string"}}, "required": ["kind"]}}}, "required": ["panes"]},
                model_preference="small"
            ),
            SpecialistCapability(
                name="clipboard",
                description="Read/write clipboard",
                tool_name="clipboard",
                parameters_json_schema={"type": "object", "properties": {"action": {"type": "string", "enum": ["read", "write"]}, "text": {"type": "string"}}, "required": ["action"]},
                model_preference="small"
            ),
        ],
        executor="codex",
        model_budget={"max_tokens": 2048},
        max_parallel=2,
        requires_approval=False
    ))

    return registry


# Global registry instance
_default_registry: SpecialistRegistry | None = None


def get_specialist_registry() -> SpecialistRegistry:
    """Get or create the default specialist registry."""
    global _default_registry
    if _default_registry is None:
        _default_registry = create_default_registry()
    return _default_registry


def decompose_goal(goal: str, registry: SpecialistRegistry) -> list[BoundedTask]:
    """Decompose a high-level goal into bounded specialist tasks.

    Uses keyword matching and capability analysis to break down goals into
    specialist tasks with dependencies, deadlines, resource budgets, and
    acceptance predicates.
    """
    import re
    goal_lower = goal.lower()
    tasks = []
    task_id = 0

    def next_id():
        nonlocal task_id
        task_id += 1
        return f"task_{task_id}"

    # Keyword -> specialist role mapping
    role_keywords = {
        SpecialistRole.PERCEPTION: [
            'observe', 'monitor', 'watch', 'status', 'context', 'awareness',
            'desktop', 'window', 'workspace', 'active', 'selection', 'terminal'
        ],
        SpecialistRole.KNOWLEDGE_RETRIEVAL: [
            'search', 'find', 'recall', 'remember', 'memory', 'knowledge',
            'document', 'index', 'conversation', 'history', 'fact', 'preference'
        ],
        SpecialistRole.SERVICES_PROCESSES: [
            'service', 'daemon', 'process', 'systemd', 'status', 'start', 'stop',
            'restart', 'enable', 'disable', 'journal', 'log'
        ],
        SpecialistRole.PACKAGES: [
            'install', 'package', 'pacman', 'aur', 'update', 'upgrade', 'remove',
            'dependency', 'version'
        ],
        SpecialistRole.FILES_STORAGE: [
            'file', 'directory', 'folder', 'read', 'write', 'copy', 'move',
            'delete', 'search', 'grep', 'backup', 'snapshot', 'btrfs', 'snapper'
        ],
        SpecialistRole.NETWORKING: [
            'network', 'wifi', 'ethernet', 'dns', 'firewall', 'ufw', 'connection',
            'ip', 'port', 'connectivity'
        ],
        SpecialistRole.DESKTOP_CONTROL: [
            'launch', 'close', 'switch', 'workspace', 'shortcut', 'compose',
            'clipboard', 'app', 'window', 'focus', 'layout', 'keyboard'
        ],
    }

    # Capability -> tool_name mapping for quick lookup
    capability_tools = {}
    for reg in registry.list_specialists():
        for cap in reg.capabilities:
            capability_tools[cap.name] = (reg.role, cap)

    # Score each specialist role based on keyword matches
    role_scores = {}
    for role, keywords in role_keywords.items():
        score = sum(1 for kw in keywords if kw in goal_lower)
        if score > 0:
            role_scores[role] = score

    if not role_scores:
        return []

    # Sort roles by score (highest first)
    sorted_roles = sorted(role_scores.keys(), key=lambda r: role_scores[r], reverse=True)

    # For each relevant role, create tasks matching their capabilities
    for role in sorted_roles:
        specialist = registry.get_specialist(role)
        if not specialist:
            continue

        # Match capabilities to goal keywords
        for cap in specialist.capabilities:
            cap_keywords = re.findall(r'\b\w+\b', cap.description.lower())
            match_score = sum(1 for kw in cap_keywords if kw in goal_lower and len(kw) > 3)

            if match_score >= 1:  # At least one meaningful keyword match
                # Build arguments based on goal and capability
                arguments = _build_arguments_for_capability(goal, cap, role)

                # Determine dependencies - tasks from higher-scored roles come first
                dependencies = []
                for dep_role in sorted_roles:
                    if role_scores[dep_role] > role_scores[role]:
                        dep_specialist = registry.get_specialist(dep_role)
                        if dep_specialist:
                            for dep_cap in dep_specialist.capabilities:
                                dependencies.append(f"{dep_role.value}/{dep_cap.name}")

                task = BoundedTask(
                    task_id=next_id(),
                    specialist_role=role,
                    capability=cap.name,
                    prompt=f"Execute {cap.name} for {role.value} specialist",
                    arguments=arguments,
                    dependencies=dependencies,
                    deadline_seconds=300.0,
                    resource_budget=cap.resource_budget.copy(),
                    acceptance_predicate=cap.acceptance_predicate,
                    context_references=[goal],
                    checkpoint_data={},
                    max_retries=cap.resource_budget.get('max_retries', 1),
                    priority=role_scores[role]
                )
                tasks.append(task)

    return tasks


def _build_arguments_for_capability(goal: str, cap: SpecialistCapability, role: SpecialistRole) -> dict:
    """Build default arguments for a capability based on the goal."""
    import re
    goal_lower = goal.lower()
    args = {}

    # Extract paths from goal
    paths = re.findall(r'[/~][\w\-.~/]+', goal)
    if paths and 'path' in cap.parameters_json_schema.get('properties', {}):
        args['path'] = paths[0]

    # Extract app names
    apps = re.findall(r'\b(foot|kitty|alacritty|firefox|chrome|code|vim|nvim|btop|htop|ncdu)\b', goal_lower)
    if apps and 'app' in cap.parameters_json_schema.get('properties', {}):
        args['app'] = apps[0]

    # Extract workspace numbers
    ws_match = re.search(r'workspace\s+(\d+)', goal_lower)
    if ws_match and 'workspace' in cap.parameters_json_schema.get('properties', {}):
        args['workspace'] = int(ws_match.group(1))

    # Extract queries for search/recall
    query_match = re.search(r'(?:search|find|recall|remember)\s+(.+)', goal_lower)
    if query_match and 'query' in cap.parameters_json_schema.get('properties', {}):
        args['query'] = query_match.group(1).strip()

    # Default arguments based on capability
    if cap.name == 'workspace_awareness' and 'action' not in args:
        args['action'] = 'status'
    elif cap.name == 'recall_memory' and 'query' not in args:
        args['query'] = goal
        args['limit'] = 20
    elif cap.name == 'file_operation' and 'action' not in args:
        if any(w in goal_lower for w in ['read', 'view', 'show', 'cat']):
            args['action'] = 'read'
        elif any(w in goal_lower for w in ['write', 'create', 'save']):
            args['action'] = 'write'
        elif any(w in goal_lower for w in ['list', 'ls', 'directory']):
            args['action'] = 'list'
        else:
            args['action'] = 'read'
    elif cap.name == 'launch_app' and 'app' not in args:
        args['app'] = 'foot'  # default
    elif cap.name == 'switch_workspace' and 'workspace' not in args:
        args['workspace'] = 'next'
    elif cap.name == 'system_control' and 'action' not in args:
        args['action'] = 'status'

    return args


async def execute_bounded_task(
    task: BoundedTask,
    registry: SpecialistRegistry,
    execute_fn: Callable[[str, dict[str, Any]], Awaitable[Any]],
    checkpoint_fn: Callable[[BoundedTask, dict[str, Any]], Awaitable[None]] | None = None
) -> dict[str, Any]:
    """Execute a single bounded task with checkpointing and acceptance validation."""
    specialist = registry.get_specialist(task.specialist_role)
    if not specialist:
        return {"status": "failed", "error": f"Specialist {task.specialist_role} not registered"}

    # Find capability
    capability = None
    for cap in specialist.capabilities:
        if cap.tool_name == task.capability:
            capability = cap
            break

    if not capability:
        return {"status": "failed", "error": f"Capability {task.capability} not found in {task.specialist_role}"}

    # Execute via orchestrator
    try:
        result = await execute_fn(task.capability, task.arguments)

        # Validate acceptance predicate if defined
        if capability.acceptance_predicate:
            accepted = await capability.acceptance_predicate(result)
            if not accepted:
                return {"status": "rejected", "reason": "Acceptance predicate failed", "result": result}

        # Checkpoint if callback provided
        if checkpoint_fn:
            await checkpoint_fn(task, result)

        return {"status": "completed", "result": result}

    except Exception as e:  # noqa: BLE001 - capability and acceptance callbacks are extension boundaries.
        return {"status": "failed", "error": str(e)}