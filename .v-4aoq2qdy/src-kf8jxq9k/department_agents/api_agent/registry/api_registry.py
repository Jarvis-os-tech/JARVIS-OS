"""Persistent API Registry layer on top of API Anything's native storage."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..engine.api_anything_adapter import APIAnythingAdapter
from ..tasks.contracts import PermissionScope


@dataclass
class IntegrationRecord:
    """A verified API integration in the registry."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    site: str = ""                    # API Anything site name (e.g., "youtube")
    operation: str = ""               # Operation name (e.g., "search_videos")
    domain: str = ""                  # Website domain (e.g., "youtube.com")
    display_name: str = ""            # Human-readable name
    description: str = ""
    
    # Schemas (from API Anything Operation spec)
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    
    # API Anything reference
    api_anything_spec_version: str = ""  # Template hash from API Anything
    api_anything_site: str = ""          # Site name in API Anything
    
    # Authentication & permissions
    auth_required: bool = False
    auth_type: str = ""                  # "none", "api_key", "oauth", "cookie", "header"
    permission_scope: PermissionScope = PermissionScope.PUBLIC_READ
    
    # Verification & health
    verification_status: str = "pending"  # "pending", "verified", "failed", "deprecated"
    verification_source: str = ""         # "api_anything_learn", "manual", "imported"
    health_score: float = 1.0             # 0.0 to 1.0
    last_verified: str | None = None
    last_used: str | None = None
    use_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    
    # Version & history
    version: int = 1
    previous_version_id: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).replace(tzinfo=None).isoformat())
    
    # Failure & repair history
    last_failure: str | None = None
    last_failure_reason: str = ""
    repair_count: int = 0
    last_repaired: str | None = None
    
    # Metadata
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IntegrationRecord:
        data = data.copy()
        if "permission_scope" in data and isinstance(data["permission_scope"], str):
            data["permission_scope"] = PermissionScope(data["permission_scope"])
        return cls(**data)
    
    @property
    def success_rate(self) -> float:
        total = self.success_count + self.failure_count
        return self.success_count / total if total > 0 else 1.0
    
    @property
    def unique_key(self) -> str:
        """Unique key for deduplication: site/operation."""
        return f"{self.site}/{self.operation}"


class APIRegistry:
    """
    Registry layer providing deduplication, versioning, health tracking,
    and intelligent routing on top of API Anything's native storage.
    """
    
    def __init__(self, storage_dir: Path, adapter: APIAnythingAdapter):
        self.storage_dir = storage_dir
        self.adapter = adapter
        self.db_path = storage_dir / "registry.db"
        self._init_db()
    
    def _init_db(self):
        """Initialize SQLite database for registry metadata."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS integrations (
                    id TEXT PRIMARY KEY,
                    site TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    domain TEXT,
                    display_name TEXT,
                    description TEXT,
                    input_schema TEXT,
                    output_schema TEXT,
                    api_anything_spec_version TEXT,
                    api_anything_site TEXT,
                    auth_required BOOLEAN,
                    auth_type TEXT,
                    permission_scope TEXT,
                    verification_status TEXT,
                    verification_source TEXT,
                    health_score REAL DEFAULT 1.0,
                    last_verified TEXT,
                    last_used TEXT,
                    use_count INTEGER DEFAULT 0,
                    success_count INTEGER DEFAULT 0,
                    failure_count INTEGER DEFAULT 0,
                    version INTEGER DEFAULT 1,
                    previous_version_id TEXT,
                    created_at TEXT,
                    updated_at TEXT,
                    last_failure TEXT,
                    last_failure_reason TEXT,
                    repair_count INTEGER DEFAULT 0,
                    last_repaired TEXT,
                    tags TEXT,
                    metadata TEXT,
                    UNIQUE(site, operation)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_domain ON integrations(domain)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_verification ON integrations(verification_status)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_health ON integrations(health_score)
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS heal_log (
                    id TEXT PRIMARY KEY,
                    integration_id TEXT,
                    timestamp TEXT,
                    heal_type TEXT,
                    details TEXT,
                    success BOOLEAN,
                    FOREIGN KEY(integration_id) REFERENCES integrations(id)
                )
            """)
            conn.commit()
    
    async def register_from_api_anything(
        self,
        site: str,
        operation: str,
        verification_source: str = "api_anything_learn"
    ) -> IntegrationRecord:
        """Register an integration from API Anything's learned spec."""
        # Get operation details from API Anything
        ops_result = await self.adapter.list_operations(site)
        if not ops_result.get("ok", True):
            raise ValueError(f"Failed to get operations for {site}: {ops_result.get('error')}")
        
        # Find the operation
        operations = ops_result.get("operations", [])
        op_spec = None
        for op in operations:
            if op.get("name") == operation:
                op_spec = op
                break
        
        if not op_spec:
            raise ValueError(f"Operation {operation} not found in site {site}")
        
        # Check for existing record
        existing = self._get_by_site_operation(site, operation)
        if existing:
            return await self._update_from_spec(existing, op_spec, verification_source)
        
        # Create new record
        record = IntegrationRecord(
            site=site,
            operation=operation,
            domain=op_spec.get("domain", ""),
            display_name=op_spec.get("display_name", operation),
            description=op_spec.get("description", ""),
            input_schema=op_spec.get("params", {}),
            output_schema=op_spec.get("response", {}),
            api_anything_spec_version=op_spec.get("template_hash", ""),
            api_anything_site=site,
            auth_required=op_spec.get("auth_required", False),
            auth_type=op_spec.get("auth_type", "none"),
            permission_scope=self._infer_permission_scope(op_spec),
            verification_status="verified",
            verification_source=verification_source,
            last_verified=datetime.now(UTC).replace(tzinfo=None).isoformat(),
        )
        
        self._save_record(record)
        return record
    
    def _infer_permission_scope(self, op_spec: dict[str, Any]) -> PermissionScope:
        """Infer permission scope from operation spec."""
        if op_spec.get("is_write", False):
            if op_spec.get("auth_required", False):
                return PermissionScope.AUTHENTICATED_WRITE
            return PermissionScope.PUBLIC_WRITE
        if op_spec.get("auth_required", False):
            return PermissionScope.AUTHENTICATED_READ
        return PermissionScope.PUBLIC_READ
    
    def _get_by_site_operation(self, site: str, operation: str) -> IntegrationRecord | None:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM integrations WHERE site = ? AND operation = ?",
                (site, operation)
            ).fetchone()
            return self._row_to_record(row) if row else None
    
    async def _update_from_spec(
        self,
        existing: IntegrationRecord,
        op_spec: dict[str, Any],
        verification_source: str
    ) -> IntegrationRecord:
        """Update existing record with new spec (new version)."""
        # Create new version
        new_record = IntegrationRecord(
            id=str(uuid.uuid4()),
            site=existing.site,
            operation=existing.operation,
            domain=op_spec.get("domain", existing.domain),
            display_name=op_spec.get("display_name", existing.display_name),
            description=op_spec.get("description", existing.description),
            input_schema=op_spec.get("params", existing.input_schema),
            output_schema=op_spec.get("response", existing.output_schema),
            api_anything_spec_version=op_spec.get("template_hash", existing.api_anything_spec_version),
            api_anything_site=existing.api_anything_site,
            auth_required=op_spec.get("auth_required", existing.auth_required),
            auth_type=op_spec.get("auth_type", existing.auth_type),
            permission_scope=self._infer_permission_scope(op_spec),
            verification_status="verified",
            verification_source=verification_source,
            health_score=existing.health_score,
            last_verified=datetime.now(UTC).replace(tzinfo=None).isoformat(),
            last_used=existing.last_used,
            use_count=existing.use_count,
            success_count=existing.success_count,
            failure_count=existing.failure_count,
            version=existing.version + 1,
            previous_version_id=existing.id,
            created_at=datetime.now(UTC).replace(tzinfo=None).isoformat(),
            tags=existing.tags,
            metadata=existing.metadata,
        )
        
        self._save_record(new_record)
        return new_record
    
    def _save_record(self, record: IntegrationRecord):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO integrations VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
            """, (
                record.id, record.site, record.operation, record.domain,
                record.display_name, record.description,
                json.dumps(record.input_schema), json.dumps(record.output_schema),
                record.api_anything_spec_version, record.api_anything_site,
                record.auth_required, record.auth_type, record.permission_scope.value,
                record.verification_status, record.verification_source,
                record.health_score, record.last_verified, record.last_used,
                record.use_count, record.success_count, record.failure_count,
                record.version, record.previous_version_id,
                record.created_at, record.updated_at,
                record.last_failure, record.last_failure_reason,
                record.repair_count, record.last_repaired,
                json.dumps(record.tags), json.dumps(record.metadata),
            ))
            conn.commit()
    
    def _row_to_record(self, row: sqlite3.Row) -> IntegrationRecord:
        return IntegrationRecord(
            id=row["id"],
            site=row["site"],
            operation=row["operation"],
            domain=row["domain"] or "",
            display_name=row["display_name"] or "",
            description=row["description"] or "",
            input_schema=json.loads(row["input_schema"] or "{}"),
            output_schema=json.loads(row["output_schema"] or "{}"),
            api_anything_spec_version=row["api_anything_spec_version"] or "",
            api_anything_site=row["api_anything_site"] or "",
            auth_required=bool(row["auth_required"]),
            auth_type=row["auth_type"] or "",
            permission_scope=PermissionScope(row["permission_scope"]),
            verification_status=row["verification_status"],
            verification_source=row["verification_source"] or "",
            health_score=row["health_score"],
            last_verified=row["last_verified"],
            last_used=row["last_used"],
            use_count=row["use_count"],
            success_count=row["success_count"],
            failure_count=row["failure_count"],
            version=row["version"],
            previous_version_id=row["previous_version_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_failure=row["last_failure"],
            last_failure_reason=row["last_failure_reason"] or "",
            repair_count=row["repair_count"],
            last_repaired=row["last_repaired"],
            tags=json.loads(row["tags"] or "[]"),
            metadata=json.loads(row["metadata"] or "{}"),
        )
    
    def get(self, integration_id: str) -> IntegrationRecord | None:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM integrations WHERE id = ?", (integration_id,)).fetchone()
            return self._row_to_record(row) if row else None
    
    def get_by_site_operation(self, site: str, operation: str) -> IntegrationRecord | None:
        return self._get_by_site_operation(site, operation)
    
    def search(
        self,
        query: str = "",
        domain: str = "",
        verification_status: str = "",
        permission_scope: PermissionScope | None = None,
        min_health: float = 0.0,
        limit: int = 50
    ) -> list[IntegrationRecord]:
        """Search registry with filters."""
        conditions = []
        params: list[str | float | int] = []
        
        if query:
            conditions.append("(site LIKE ? OR operation LIKE ? OR display_name LIKE ? OR description LIKE ?)")
            q = f"%{query}%"
            params.extend([q, q, q, q])
        
        if domain:
            conditions.append("domain LIKE ?")
            params.append(f"%{domain}%")
        
        if verification_status:
            conditions.append("verification_status = ?")
            params.append(verification_status)
        
        if permission_scope:
            conditions.append("permission_scope = ?")
            params.append(permission_scope.value)
        
        conditions.append("health_score >= ?")
        params.append(min_health)
        
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        params.append(limit)
        
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"SELECT * FROM integrations{where} ORDER BY health_score DESC, last_used DESC LIMIT ?",
                params
            ).fetchall()
        
        return [self._row_to_record(row) for row in rows]
    
    def find_best_for_query(self, query: str, permission_scope: PermissionScope) -> IntegrationRecord | None:
        """Find the best integration for a query (intelligent routing)."""
        results = self.search(
            query=query,
            permission_scope=permission_scope,
            min_health=0.5,
            limit=10
        )
        
        if not results:
            return None
        
        # Score by: health_score * success_rate * recency_bonus
        now = time.time()
        best = None
        best_score: float = -1
        
        for record in results:
            recency_days: float = 0
            if record.last_used:
                try:
                    last_used = datetime.fromisoformat(record.last_used).timestamp()
                    recency_days = (now - last_used) / 86400
                except ValueError:
                    pass
            
            recency_bonus = max(0, 1 - recency_days / 30)  # Decay over 30 days
            score = record.health_score * record.success_rate * (0.7 + 0.3 * recency_bonus)
            
            if score > best_score:
                best_score = score
                best = record
        
        return best
    
    async def record_execution(self, integration_id: str, success: bool, error: str = ""):
        """Record an execution result for health tracking."""
        record = self.get(integration_id)
        if not record:
            return
        
        record.use_count += 1
        record.last_used = datetime.now(UTC).replace(tzinfo=None).isoformat()
        
        if success:
            record.success_count += 1
        else:
            record.failure_count += 1
            record.last_failure = datetime.now(UTC).replace(tzinfo=None).isoformat()
            record.last_failure_reason = error
        
        # Update health score (exponential moving average)
        alpha = 0.1
        record.health_score = (1 - alpha) * record.health_score + alpha * record.success_rate
        
        record.updated_at = datetime.now(UTC).replace(tzinfo=None).isoformat()
        self._save_record(record)
    
    async def record_heal(self, integration_id: str, heal_type: str, details: str, success: bool):
        """Record a heal/repair attempt."""
        record = self.get(integration_id)
        if not record:
            return
        
        if success:
            record.repair_count += 1
            record.last_repaired = datetime.now(UTC).replace(tzinfo=None).isoformat()
            record.verification_status = "verified"
            record.last_verified = datetime.now(UTC).replace(tzinfo=None).isoformat()
            record.health_score = min(1.0, record.health_score + 0.1)
        else:
            record.verification_status = "failed"
            record.health_score = max(0.0, record.health_score - 0.2)
        
        record.updated_at = datetime.now(UTC).replace(tzinfo=None).isoformat()
        self._save_record(record)
        
        # Log heal attempt
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT INTO heal_log (id, integration_id, timestamp, heal_type, details, success)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (str(uuid.uuid4()), integration_id, datetime.now(UTC).replace(tzinfo=None).isoformat(), heal_type, details, success))
            conn.commit()
    
    def get_heal_history(self, integration_id: str) -> list[dict[str, Any]]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM heal_log WHERE integration_id = ? ORDER BY timestamp DESC",
                (integration_id,)
            ).fetchall()
            return [dict(row) for row in rows]
    
    def list_all(self, limit: int = 100) -> list[IntegrationRecord]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM integrations ORDER BY created_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
        return [self._row_to_record(row) for row in rows]
    
    def get_stats(self) -> dict[str, Any]:
        with sqlite3.connect(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM integrations").fetchone()[0]
            verified = conn.execute("SELECT COUNT(*) FROM integrations WHERE verification_status = 'verified'").fetchone()[0]
            failed = conn.execute("SELECT COUNT(*) FROM integrations WHERE verification_status = 'failed'").fetchone()[0]
            by_domain = conn.execute("SELECT domain, COUNT(*) FROM integrations GROUP BY domain").fetchall()
            by_scope = conn.execute("SELECT permission_scope, COUNT(*) FROM integrations GROUP BY permission_scope").fetchall()
        
        return {
            "total": total,
            "verified": verified,
            "failed": failed,
            "by_domain": dict(by_domain),
            "by_permission_scope": dict(by_scope),
        }