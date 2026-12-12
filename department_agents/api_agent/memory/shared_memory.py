"""Shared memory system with hierarchical namespaces and permission enforcement."""
from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any


class AccessLevel(str, Enum):
    NONE = "none"
    READ = "read"
    WRITE = "write"
    FULL = "full"  # read, write, delete


_ACCESS_RANK = {level: rank for rank, level in enumerate(AccessLevel)}


@dataclass
class MemoryEntry:
    """A single memory entry."""
    key: str
    value: Any
    namespace: str
    owner: str  # Agent identity that created it
    created_at: str = ""
    updated_at: str = ""
    version: int = 1
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(UTC).replace(tzinfo=None).isoformat()
        if not self.updated_at:
            self.updated_at = self.created_at
        if self.tags is None:
            self.tags = []
        if self.metadata is None:
            self.metadata = {}


@dataclass
class AgentIdentity:
    """Trusted agent identity for permission enforcement."""
    agent_id: str
    agent_type: str  # "prime_orchestrator", "department_orchestrator", "specialist"
    department: str
    role: str  # e.g., "discovery", "learning", "orchestrator"
    permissions: dict[str, AccessLevel] = field(default_factory=dict)
    
    def __post_init__(self):
        if self.permissions is None:
            self.permissions = {}


class MemoryManager:
    """
    Centralized memory manager with permission enforcement.
    
    Enforces the approved permission hierarchy:
    - JARVIS Prime Orchestrator: Full access to all memory
    - Department Orchestrator: Full access to own department, authorized read-only to others
    - Specialist Agent: Full access to own namespace, authorized read-only to others
    """
    
    # Predefined namespaces
    PRIME_ORCHESTRATOR_NS = "prime_orchestrator"
    DEPARTMENTS_NS = "departments"
    
    def __init__(self, storage_dir: Path):
        self.storage_dir = storage_dir
        self.db_path = storage_dir / "shared_memory.db"
        self._identities: dict[str, AgentIdentity] = {}
        self._init_db()
        self._register_default_identities()
    
    def _init_db(self):
        """Initialize SQLite database for shared memory."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memory_entries (
                    key TEXT NOT NULL,
                    namespace TEXT NOT NULL,
                    value TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER DEFAULT 1,
                    tags TEXT,
                    metadata TEXT,
                    PRIMARY KEY (namespace, key)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_namespace ON memory_entries(namespace)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_owner ON memory_entries(owner)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS agent_identities (
                    agent_id TEXT PRIMARY KEY,
                    agent_type TEXT NOT NULL,
                    department TEXT NOT NULL,
                    role TEXT NOT NULL,
                    permissions TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS access_log (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    requester TEXT NOT NULL,
                    target_namespace TEXT NOT NULL,
                    target_key TEXT,
                    operation TEXT NOT NULL,
                    granted BOOLEAN NOT NULL,
                    reason TEXT
                )
            """)
            conn.commit()
    
    def _register_default_identities(self):
        """Register default JARVIS identities."""
        # JARVIS Prime Orchestrator
        self.register_identity(AgentIdentity(
            agent_id="jarvis_prime",
            agent_type="prime_orchestrator",
            department="core",
            role="prime_orchestrator",
            permissions={"**": AccessLevel.FULL}
        ))
        
        # API Anything Department Orchestrator
        self.register_identity(AgentIdentity(
            agent_id="api_anything_orchestrator",
            agent_type="department_orchestrator",
            department="api_anything",
            role="orchestrator",
            permissions={
                "departments/api_anything/**": AccessLevel.FULL,
                "departments/**": AccessLevel.READ,
                "prime_orchestrator/**": AccessLevel.READ,
            }
        ))
        
        # Specialist agents
        for role in ["discovery", "learning", "execution", "verification", "maintenance", "monitoring"]:
            self.register_identity(AgentIdentity(
                agent_id=f"api_anything_{role}",
                agent_type="specialist",
                department="api_anything",
                role=role,
                permissions={
                    f"departments/api_anything/{role}/**": AccessLevel.FULL,
                    "departments/api_anything/**": AccessLevel.READ,
                    "prime_orchestrator/**": AccessLevel.READ,
                }
            ))
    
    def register_identity(self, identity: AgentIdentity):
        """Register a trusted agent identity."""
        self._identities[identity.agent_id] = identity
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO agent_identities (agent_id, agent_type, department, role, permissions)
                VALUES (?, ?, ?, ?, ?)
            """, (
                identity.agent_id,
                identity.agent_type,
                identity.department,
                identity.role,
                json.dumps({k: v.value for k, v in identity.permissions.items()}),
            ))
            conn.commit()
    
    def get_identity(self, agent_id: str) -> AgentIdentity | None:
        return self._identities.get(agent_id)
    
    def _match_namespace(self, pattern: str, namespace: str) -> bool:
        """Match namespace against pattern (supports ** wildcard)."""
        if pattern == "**":
            return True
        if pattern.endswith("/**"):
            prefix = pattern[:-3]
            return namespace == prefix or namespace.startswith(prefix + "/")
        return pattern == namespace
    
    def _check_permission(self, agent_id: str, namespace: str, required: AccessLevel) -> tuple[bool, str]:
        """Check if agent has required permission for namespace."""
        identity = self._identities.get(agent_id)
        if not identity:
            return False, f"Unknown agent: {agent_id}"
        
        # Prime orchestrator has full access
        if identity.agent_type == "prime_orchestrator":
            return True, "Prime orchestrator full access"
        
        # Check explicit permissions
        max_level = AccessLevel.NONE
        for pattern, level in identity.permissions.items():
            if self._match_namespace(pattern, namespace) and _ACCESS_RANK[level] > _ACCESS_RANK[max_level]:
                max_level = level
        
        granted = _ACCESS_RANK[max_level] >= _ACCESS_RANK[required]
        reason = f"Agent {agent_id} has {max_level.value} on {namespace}, required {required.value}"
        return granted, reason
    
    def _log_access(self, requester: str, namespace: str, key: str | None, operation: str, granted: bool, reason: str):
        """Log access attempt for audit."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO access_log (id, timestamp, requester, target_namespace, target_key, operation, granted, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                str(uuid.uuid4()),
                datetime.now(UTC).replace(tzinfo=None).isoformat(),
                requester,
                namespace,
                key,
                operation,
                granted,
                reason,
            ))
            conn.commit()
    
    async def read(self, agent_id: str, namespace: str, key: str) -> Any | None:
        """Read a memory entry (requires READ access)."""
        granted, reason = self._check_permission(agent_id, namespace, AccessLevel.READ)
        self._log_access(agent_id, namespace, key, "read", granted, reason)
        
        if not granted:
            raise PermissionError(f"Read denied: {reason}")
        
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT value FROM memory_entries WHERE namespace = ? AND key = ?",
                (namespace, key)
            ).fetchone()
            if row:
                return json.loads(row[0])
        return None
    
    async def write(self, agent_id: str, namespace: str, key: str, value: Any, tags: list[str] | None = None, metadata: dict[str, Any] | None = None) -> bool:
        """Write a memory entry (requires WRITE access)."""
        granted, reason = self._check_permission(agent_id, namespace, AccessLevel.WRITE)
        self._log_access(agent_id, namespace, key, "write", granted, reason)
        
        if not granted:
            raise PermissionError(f"Write denied: {reason}")
        
        now = datetime.now(UTC).replace(tzinfo=None).isoformat()
        with sqlite3.connect(self.db_path) as conn:
            # Check existing
            row = conn.execute(
                "SELECT version FROM memory_entries WHERE namespace = ? AND key = ?",
                (namespace, key)
            ).fetchone()
            version = (row[0] + 1) if row else 1
            
            conn.execute("""
                INSERT OR REPLACE INTO memory_entries (key, namespace, value, owner, created_at, updated_at, version, tags, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                key, namespace, json.dumps(value), agent_id,
                now if not row else conn.execute("SELECT created_at FROM memory_entries WHERE namespace = ? AND key = ?", (namespace, key)).fetchone()[0],
                now, version,
                json.dumps(tags or []),
                json.dumps(metadata or {}),
            ))
            conn.commit()
        return True
    
    async def delete(self, agent_id: str, namespace: str, key: str) -> bool:
        """Delete a memory entry (requires FULL access)."""
        granted, reason = self._check_permission(agent_id, namespace, AccessLevel.FULL)
        self._log_access(agent_id, namespace, key, "delete", granted, reason)
        
        if not granted:
            raise PermissionError(f"Delete denied: {reason}")
        
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "DELETE FROM memory_entries WHERE namespace = ? AND key = ?",
                (namespace, key)
            )
            conn.commit()
        return True
    
    async def list_keys(self, agent_id: str, namespace: str, prefix: str = "") -> list[str]:
        """List keys in a namespace (requires READ access)."""
        granted, reason = self._check_permission(agent_id, namespace, AccessLevel.READ)
        self._log_access(agent_id, namespace, None, "list", granted, reason)
        
        if not granted:
            raise PermissionError(f"List denied: {reason}")
        
        with sqlite3.connect(self.db_path) as conn:
            if prefix:
                rows = conn.execute(
                    "SELECT key FROM memory_entries WHERE namespace = ? AND key LIKE ?",
                    (namespace, f"{prefix}%")
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT key FROM memory_entries WHERE namespace = ?",
                    (namespace,)
                ).fetchall()
        return [row[0] for row in rows]
    
    async def list_namespaces(self, agent_id: str) -> list[str]:
        """List namespaces the agent has access to."""
        identity = self._identities.get(agent_id)
        if not identity:
            return []
        
        accessible = set()
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute("SELECT DISTINCT namespace FROM memory_entries").fetchall()
            all_namespaces = [row[0] for row in rows]
        
        for ns in all_namespaces:
            for pattern, level in identity.permissions.items():
                if self._match_namespace(pattern, ns) and level != AccessLevel.NONE:
                    accessible.add(ns)
                    break
        
        return sorted(accessible)
    
    async def get_entry_metadata(self, agent_id: str, namespace: str, key: str) -> dict[str, Any] | None:
        """Get entry metadata without the value (requires READ access)."""
        granted, reason = self._check_permission(agent_id, namespace, AccessLevel.READ)
        self._log_access(agent_id, namespace, key, "metadata", granted, reason)
        
        if not granted:
            raise PermissionError(f"Metadata read denied: {reason}")
        
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("""
                SELECT owner, created_at, updated_at, version, tags, metadata
                FROM memory_entries WHERE namespace = ? AND key = ?
            """, (namespace, key)).fetchone()
            
            if row:
                return {
                    "owner": row[0],
                    "created_at": row[1],
                    "updated_at": row[2],
                    "version": row[3],
                    "tags": json.loads(row[4] or "[]"),
                    "metadata": json.loads(row[5] or "{}"),
                }
        return None
    
    def get_access_log(self, limit: int = 100) -> list[dict[str, Any]]:
        """Get access audit log (prime orchestrator only)."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM access_log ORDER BY timestamp DESC LIMIT ?",
                (limit,)
            ).fetchall()
        return [dict(row) for row in rows]


class SharedMemory:
    """
    Convenience wrapper for a specific agent's memory namespace.
    
    Usage:
        memory = SharedMemory(manager, "my_agent_id", "departments/api_anything/discovery")
        await memory.write("key", {"data": "value"})
        value = await memory.read("key")
    """
    
    def __init__(self, manager: MemoryManager, agent_id: str, namespace: str):
        self.manager = manager
        self.agent_id = agent_id
        self.namespace = namespace
    
    async def read(self, key: str) -> Any | None:
        return await self.manager.read(self.agent_id, self.namespace, key)
    
    async def write(self, key: str, value: Any, tags: list[str] | None = None, metadata: dict[str, Any] | None = None) -> bool:
        return await self.manager.write(self.agent_id, self.namespace, key, value, tags, metadata)
    
    async def delete(self, key: str) -> bool:
        return await self.manager.delete(self.agent_id, self.namespace, key)
    
    async def list_keys(self, prefix: str = "") -> list[str]:
        return await self.manager.list_keys(self.agent_id, self.namespace, prefix)
    
    async def get_metadata(self, key: str) -> dict[str, Any] | None:
        return await self.manager.get_entry_metadata(self.agent_id, self.namespace, key)
    
    # Convenience methods for common patterns
    
    async def write_task(self, task_id: str, task_data: dict[str, Any]) -> bool:
        return await self.write(f"tasks/{task_id}", task_data, tags=["task"])
    
    async def read_task(self, task_id: str) -> dict[str, Any] | None:
        return await self.read(f"tasks/{task_id}")
    
    async def write_result(self, task_id: str, result_data: dict[str, Any]) -> bool:
        return await self.write(f"results/{task_id}", result_data, tags=["result"])
    
    async def read_result(self, task_id: str) -> dict[str, Any] | None:
        return await self.read(f"results/{task_id}")
    
    async def write_knowledge(self, key: str, knowledge: dict[str, Any]) -> bool:
        return await self.write(f"knowledge/{key}", knowledge, tags=["knowledge"])
    
    async def read_knowledge(self, key: str) -> dict[str, Any] | None:
        return await self.read(f"knowledge/{key}")
    
    async def list_knowledge(self) -> list[str]:
        return await self.list_keys("knowledge/")