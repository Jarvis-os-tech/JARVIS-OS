"""Permission enforcement for the API Anything Department."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, ClassVar
from urllib.parse import urlparse

from ..tasks.contracts import PermissionScope, Task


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
    conditions: dict[str, Any] = field(default_factory=dict)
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
    Enforces security policies for the API Anything Department.
    
    Implements:
    - Least-privilege execution
    - SSRF protection (network destination validation)
    - Prompt-injection protection (input validation)
    - Input/output/spec validation
    - Rate limits and timeouts
    - Secret redaction
    """
    
    # Default deny-all rules, then explicit allows
    DEFAULT_RULES: ClassVar[list[PermissionRule]] = [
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
    ALLOWED_DOMAINS: ClassVar[set[str]] = {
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
    BLOCKED_DOMAINS: ClassVar[set[str]] = {
        "localhost",
        "127.0.0.1",
        "0.0.0.0",
        "169.254.169.254",  # AWS metadata
        "metadata.google.internal",  # GCP metadata
    }
    
    # Private IP ranges (blocked for SSRF)
    PRIVATE_IP_RANGES: ClassVar[list[str]] = [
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
    
    def __init__(self, custom_rules: list[PermissionRule] | None = None):
        self.rules = [*(custom_rules or ()), *self.DEFAULT_RULES]
        
        # Rate limiting
        self._rate_limits: dict[str, list[float]] = {}  # key -> timestamps
        self._rate_limit_config: dict[str, tuple[int, int]] = {}  # key -> (max_requests, window_seconds)
    
    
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
        context: dict[str, Any] | None = None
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
    
    def _check_conditions(self, conditions: dict[str, Any], context: dict[str, Any]) -> bool:
        """Check rule conditions against context."""
        for key, expected in conditions.items():
            actual = context.get(key)
            if actual != expected:
                return False
        return True
    
    def validate_url(self, url: str) -> tuple[bool, str]:
        """Validate URL for SSRF protection. Returns (allowed, reason)."""
        if not isinstance(url, str):
            return False, "Invalid URL"
        try:
            parsed = urlparse(url)
        except ValueError:
            return False, "Invalid URL"
        
        if parsed.scheme.casefold() != "https":
            return False, "Only HTTPS URLs allowed"
        try:
            hostname = (parsed.hostname or "").casefold().rstrip(".")
            port = parsed.port
        except ValueError:
            return False, "Invalid URL authority"
        if parsed.username is not None or parsed.password is not None or not hostname:
            return False, "Invalid URL authority"
        if port not in (None, 443):
            return False, "Only the HTTPS port is allowed"
        if hostname in self.BLOCKED_DOMAINS:
            return False, f"Blocked domain: {hostname}"
        if hostname not in self.ALLOWED_DOMAINS:
            return False, f"Domain is not allowlisted: {hostname}"
        return True, "URL validation passed"
    
    def validate_api_operation(
        self,
        site: str,
        operation: str,
        args: dict[str, Any],
        permission_scope: PermissionScope
    ) -> tuple[bool, str]:
        if (not isinstance(site, str) or not site.strip()
                or not isinstance(operation, str) or not operation.strip()
                or not isinstance(args, dict)):
            return False, "Site, operation, and arguments are required"
        # Check if operation is a write operation
        write_indicators = (
            "post_", "create_", "update_", "delete_", "write", "put_", "patch_",
            "send_", "publish_", "submit_", "remove_", "destroy_", "set_", "reset_",
            "transfer_", "upload_", "approve_",
        )
        is_write_op = any(indicator in operation.lower() for indicator in write_indicators)
        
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
    
    def _validate_inputs(self, inputs: dict[str, Any]) -> bool:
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
            if isinstance(value, str) and re.match(r"^(sk-|pk-|Bearer\s+|eyJ)", value):
                return "[REDACTED]"
            return value
        
        return redact(data)
    
    _TASK_ACTIONS: ClassVar[dict[str, tuple[Action, ...]]] = {
        "discover": (Action.READ,),
        "list_operations": (Action.READ,),
        "list_sites": (Action.READ,),
        "find_best": (Action.READ,),
        "propose": (Action.PROPOSE,),
        "learn": (Action.LEARN,),
        "propose_and_learn": (Action.PROPOSE, Action.LEARN),
        "repair": (Action.LEARN,),
        "rollback": (Action.WRITE,),
        "schedule_check": (Action.MONITOR,),
        "run_check": (Action.MONITOR,),
        "execute": (Action.EXECUTE,),
        "batch_execute": (Action.EXECUTE,),
        "verify": (Action.EXECUTE,),
    }

    def can_execute(self, agent_name: str, task: Task) -> bool:
        """Authorize the task before storing inputs or dispatching any batch member."""
        scope = task.permission_scope
        if (not isinstance(scope, PermissionScope) or not isinstance(task.type, str)
                or task.type not in self._TASK_ACTIONS or not isinstance(task.inputs, dict)):
            return False
        context = {"agent": agent_name, "permission_scope": scope.value}
        writing = scope in (PermissionScope.PUBLIC_WRITE, PermissionScope.AUTHENTICATED_WRITE)
        actions = self._TASK_ACTIONS[task.type]
        if writing:
            actions += (Action.WRITE,)
        if any(not self.can_access(ResourceType.API_OPERATION, "*", action, context)[0] for action in actions):
            return False

        calls = task.inputs.get("calls") if task.type == "batch_execute" else [task.inputs]
        if (not isinstance(calls, list)
                or (task.type == "batch_execute" and not calls)):
            return False
        for call in calls:
            if not isinstance(call, dict) or type(call.get("allow_writes", False)) is not bool:
                return False
            if call.get("allow_writes") and not writing:
                return False
            site = call.get("site", "")
            operation = call.get("operation", call.get("op", ""))
            if not isinstance(site, str) or not isinstance(operation, str):
                return False
            if task.type in {"execute", "batch_execute", "verify"} and (not site or not operation):
                return False
            if task.type == "batch_execute" and call.get("op", operation) != operation:
                return False
            if operation:
                if not self.can_access(ResourceType.API_OPERATION, f"{site}/{operation}", Action.EXECUTE, context)[0]:
                    return False
                args = call.get("args", {})
                if not isinstance(args, dict) or not self.validate_api_operation(site, operation, args, scope)[0]:
                    return False
        return True
    
    def validate_spec(self, spec: dict[str, Any]) -> tuple[bool, str]:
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