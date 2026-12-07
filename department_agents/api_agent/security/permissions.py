"""Permission enforcement for the Internet Intelligence Department."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlparse

from ..tasks.contracts import PermissionScope


class ResourceType(str, Enum):
    API_OPERATION = "api_operation"
    WEBSITE = "website"
    NETWORK = "network"
    CREDENTIAL = "credential"
    BROWSER_SESSION = "browser_session"
    FILE_SYSTEM = "file_system"


class Action(str, Enum):
    READ = "read"
    WRITE = "write"
    EXECUTE = "execute"
    LEARN = "learn"
    PROPOSE = "propose"
    MONITOR = "monitor"
    ADMIN = "admin"


@dataclass
class PermissionRule:
    """A permission rule for resource access."""
    resource_type: ResourceType
    resource_pattern: str  # Glob pattern or exact match
    action: Action
    allowed: bool = True
    conditions: Dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    
    def matches(self, resource_type: ResourceType, resource: str, action: Action) -> bool:
        if self.resource_type != resource_type:
            return False
        if self.action != action:
            return False
        
        # Match pattern (supports * and ** wildcards)
        pattern = self.resource_pattern
        if pattern == "*" or pattern == "**":
            return True
        if pattern.endswith("**"):
            prefix = pattern[:-2]
            return resource.startswith(prefix)
        if "*" in pattern:
            regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
            return bool(re.match(regex, resource))
        return pattern == resource


class PermissionManager:
    """
    Enforces security policies for the Internet Intelligence Department.
    
    Implements:
    - Least-privilege execution
    - SSRF protection (network destination validation)
    - Prompt-injection protection (input validation)
    - Input/output/spec validation
    - Rate limits and timeouts
    - Secret redaction
    """
    
    # Default deny-all rules, then explicit allows
    DEFAULT_RULES: List[PermissionRule] = [
        # Public read operations allowed
        PermissionRule(ResourceType.API_OPERATION, "*", Action.READ, allowed=True, 
                       reason="Public API reads allowed"),
        PermissionRule(ResourceType.API_OPERATION, "*", Action.EXECUTE, allowed=True,
                       reason="Public API execution allowed"),
        
        # Learning/proposing requires explicit permission
        PermissionRule(ResourceType.API_OPERATION, "*", Action.LEARN, allowed=False,
                       reason="Learning requires authorization"),
        PermissionRule(ResourceType.API_OPERATION, "*", Action.PROPOSE, allowed=False,
                       reason="Proposing requires authorization"),
        
        # Write operations denied by default
        PermissionRule(ResourceType.API_OPERATION, "*", Action.WRITE, allowed=False,
                       reason="Write operations disabled by default"),
        
        # Network access restricted
        PermissionRule(ResourceType.NETWORK, "*", Action.READ, allowed=False,
                       reason="Network access requires validation"),
        PermissionRule(ResourceType.NETWORK, "*", Action.WRITE, allowed=False,
                       reason="Network writes denied"),
        
        # Credentials never accessible
        PermissionRule(ResourceType.CREDENTIAL, "*", Action.READ, allowed=False,
                       reason="Credentials never exposed"),
        PermissionRule(ResourceType.CREDENTIAL, "*", Action.WRITE, allowed=False,
                       reason="Credentials never written"),
        
        # Browser sessions isolated
        PermissionRule(ResourceType.BROWSER_SESSION, "*", Action.READ, allowed=False,
                       reason="Browser sessions isolated"),
        PermissionRule(ResourceType.BROWSER_SESSION, "*", Action.WRITE, allowed=False,
                       reason="Browser sessions isolated"),
        
        # File system restricted
        PermissionRule(ResourceType.FILE_SYSTEM, "*", Action.READ, allowed=False,
                       reason="File system access restricted"),
        PermissionRule(ResourceType.FILE_SYSTEM, "*", Action.WRITE, allowed=False,
                       reason="File system writes restricted"),
        
        # Monitoring allowed for department
        PermissionRule(ResourceType.API_OPERATION, "*", Action.MONITOR, allowed=True,
                       reason="Monitoring allowed"),
    ]
    
    # Allowed domains for SSRF protection
    ALLOWED_DOMAINS: Set[str] = {
        "api.github.com",
        "api.twitter.com",
        "api.linkedin.com",
        "www.youtube.com",
        "www.reddit.com",
        "news.ycombinator.com",
        "api.nvidia.com",
        "generativelanguage.googleapis.com",
    }
    
    # Blocked domains (always denied)
    BLOCKED_DOMAINS: Set[str] = {
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "169.254.169.254",  # AWS metadata
        "metadata.google.internal",  # GCP metadata
    }
    
    # Private IP ranges (blocked for SSRF)
    PRIVATE_IP_RANGES = [
        "10.",
        "172.16.", "172.17.", "172.18.", "172.19.", "172.20.", "172.21.", "172.22.", "172.23.",
        "172.24.", "172.25.", "172.26.", "172.27.", "172.28.", "172.29.", "172.30.", "172.31.",
        "192.168.",
        "127.",
        "169.254.",
        "::1",
        "fc00:",  # ULA
        "fe80:",  # Link-local
    ]
    
    def __init__(self, custom_rules: List[PermissionRule] = None):
        self.rules = self.DEFAULT_RULES.copy()
        if custom_rules:
            self.rules.extend(custom_rules)
        
        # Rate limiting
        self._rate_limits: Dict[str, List[float]] = {}  # key -> timestamps
        self._rate_limit_config: Dict[str, tuple[int, int]] = {}  # key -> (max_requests, window_seconds)
    
    def add_rule(self, rule: PermissionRule):
        """Add a custom permission rule (evaluated before defaults)."""
        self.rules.insert(0, rule)
    
    def set_rate_limit(self, key: str, max_requests: int, window_seconds: int):
        """Set rate limit for a key (e.g., 'api:youtube', 'domain:example.com')."""
        self._rate_limit_config[key] = (max_requests, window_seconds)
    
    def check_rate_limit(self, key: str) -> bool:
        """Check if request is within rate limit. Returns True if allowed."""
        import time
        now = time.time()
        config = self._rate_limit_config.get(key)
        if not config:
            return True
        
        max_requests, window = config
        if key not in self._rate_limits:
            self._rate_limits[key] = []
        
        # Remove old entries
        cutoff = now - window
        self._rate_limits[key] = [ts for ts in self._rate_limits[key] if ts > cutoff]
        
        if len(self._rate_limits[key]) >= max_requests:
            return False
        
        self._rate_limits[key].append(now)
        return True
    
    def can_access(
        self,
        resource_type: ResourceType,
        resource: str,
        action: Action,
        context: Dict[str, Any] = None
    ) -> tuple[bool, str]:
        """Check if access is allowed. Returns (allowed, reason)."""
        context = context or {}
        
        # Check explicit rules (first match wins)
        for rule in self.rules:
            if rule.matches(resource_type, resource, action):
                if rule.allowed:
                    # Check conditions
                    if self._check_conditions(rule.conditions, context):
                        return True, rule.reason
                    return False, f"Condition failed: {rule.reason}"
                else:
                    return False, rule.reason
        
        # Default deny
        return False, "No matching rule: default deny"
    
    def _check_conditions(self, conditions: Dict[str, Any], context: Dict[str, Any]) -> bool:
        """Check rule conditions against context."""
        for key, expected in conditions.items():
            actual = context.get(key)
            if actual != expected:
                return False
        return True
    
    def validate_url(self, url: str) -> tuple[bool, str]:
        """Validate URL for SSRF protection. Returns (allowed, reason)."""
        try:
            parsed = urlparse(url)
        except Exception as e:
            return False, f"Invalid URL: {e}"
        
        # Must be HTTPS
        if parsed.scheme != "https":
            return False, "Only HTTPS URLs allowed"
        
        hostname = parsed.hostname or ""
        
        # Check blocked domains
        if hostname in self.BLOCKED_DOMAINS:
            return False, f"Blocked domain: {hostname}"
        
        # Check private IP ranges
        for prefix in self.PRIVATE_IP_RANGES:
            if hostname.startswith(prefix):
                return False, f"Private IP range blocked: {hostname}"
        
        # Check if domain is explicitly allowed (if not in allowed list, deny by default for external)
        # For now, allow if not blocked - can be tightened
        return True, "URL validation passed"
    
    def validate_api_operation(
        self,
        site: str,
        operation: str,
        args: Dict[str, Any],
        permission_scope: PermissionScope
    ) -> tuple[bool, str]:
        """Validate an API operation request."""
        # Check if operation is a write operation
        write_indicators = ["post_", "create_", "update_", "delete_", "write", "put_", "patch_", "send_", "publish_", "submit_"]
        is_write_op = any(op in operation.lower() for op in write_indicators)
        
        # Check permission scope matches operation type
        if permission_scope == PermissionScope.PUBLIC_READ:
            if is_write_op:
                return False, f"Write operation '{operation}' not allowed with PUBLIC_READ scope"
            resource_type = ResourceType.API_OPERATION
            action = Action.READ
        elif permission_scope == PermissionScope.AUTHENTICATED_READ:
            if is_write_op:
                return False, f"Write operation '{operation}' not allowed with AUTHENTICATED_READ scope"
            resource_type = ResourceType.API_OPERATION
            action = Action.READ
        elif permission_scope in (PermissionScope.PUBLIC_WRITE, PermissionScope.AUTHENTICATED_WRITE):
            resource_type = ResourceType.API_OPERATION
            action = Action.WRITE
        else:
            return False, f"Unknown permission scope: {permission_scope}"
        
        # Check permission
        allowed, reason = self.can_access(resource_type, f"{site}/{operation}", action, {
            "permission_scope": permission_scope.value,
        })
        
        if not allowed:
            return False, reason
        
        # Validate arguments for prompt injection
        if not self._validate_inputs(args):
            return False, "Input validation failed: potential injection detected"
        
        return True, "Operation validated"
    
    def _validate_inputs(self, inputs: Dict[str, Any]) -> bool:
        """Validate inputs for prompt injection and other attacks."""
        dangerous_patterns = [
            r"ignore\s+(previous|above|all)\s+instructions",
            r"system\s*:\s*you\s+are",
            r"<\|.*?\|>",  # Special tokens
            r"\[INST\].*?\[/INST\]",
            r"<<.*?>>",
            r"###\s*Instruction",
            r"pretend\s+to\s+be",
            r"act\s+as\s+(a\s+)?(?!assistant)",
        ]
        
        def check_value(value: Any) -> bool:
            if isinstance(value, str):
                lower = value.lower()
                for pattern in dangerous_patterns:
                    if re.search(pattern, lower, re.IGNORECASE):
                        return False
            elif isinstance(value, dict):
                return all(check_value(v) for v in value.values())
            elif isinstance(value, list):
                return all(check_value(v) for v in value)
            return True
        
        return check_value(inputs)
    
    def redact_secrets(self, data: Any) -> Any:
        """Redact secrets from data for logging."""
        secret_keys = {
            "api_key", "apikey", "api-key",
            "token", "access_token", "refresh_token",
            "password", "passwd", "secret",
            "authorization", "auth",
            "cookie", "session",
            "private_key", "privatekey",
        }
        
        def redact(value: Any) -> Any:
            if isinstance(value, dict):
                return {
                    k: "[REDACTED]" if k.lower() in secret_keys else redact(v)
                    for k, v in value.items()
                }
            elif isinstance(value, list):
                return [redact(v) for v in value]
            elif isinstance(value, str):
                # Redact potential tokens in strings (Bearer tokens, API keys)
                if re.match(r"^(sk-|pk-|Bearer\s+|eyJ)", value):
                    return "[REDACTED]"
            return value
        
        return redact(data)
    
    def can_execute(self, agent_name: str, task: Any) -> bool:
        """Check if an agent can execute a task."""
        # Base permission - can be extended with agent-specific rules
        permission_scope = getattr(task, "permission_scope", PermissionScope.PUBLIC_READ)
        
        if permission_scope in (PermissionScope.PUBLIC_WRITE, PermissionScope.AUTHENTICATED_WRITE):
            # Write operations require explicit authorization
            # Check if agent has write permission
            return self.can_access(
                ResourceType.API_OPERATION, "*", Action.WRITE,
                {"agent": agent_name, "permission_scope": permission_scope.value}
            )[0]
        
        return True
    
    def validate_spec(self, spec: Dict[str, Any]) -> tuple[bool, str]:
        """Validate an API Anything spec for safety."""
        # Check for dangerous patterns in spec
        spec_str = str(spec)
        
        # No eval/exec in specs
        if "eval(" in spec_str or "exec(" in spec_str:
            return False, "Spec contains eval/exec"
        
        # No arbitrary code execution
        if "__import__" in spec_str or "subprocess" in spec_str:
            return False, "Spec contains code execution"
        
        return True, "Spec validated"