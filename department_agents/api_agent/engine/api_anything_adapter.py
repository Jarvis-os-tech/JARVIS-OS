"""Unified adapter for API Anything — supports both Python client and Unix socket service."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from collections.abc import AsyncIterator

# Import the Python client if available
try:
    from api_anything.client import Client as APIAnythingClient
    from api_anything.result import Result, BatchResult
    HAS_PYTHON_CLIENT = True
except ImportError:
    HAS_PYTHON_CLIENT = False
    APIAnythingClient = None
    Result = None
    BatchResult = None


@dataclass
class ServiceConfig:
    """Configuration for the API Anything service."""
    # Unix socket service (existing JARVIS integration)
    socket_path: str = ""
    # Python HTTP client (direct connection to api-anything serve)
    http_url: str = "http://127.0.0.1:8787"
    http_token: Optional[str] = None
    # Service management
    daemon_dir: Path = Path.home() / "Projects" / "api-anything" / "daemon"
    cli_script: Path = Path.home() / "Projects" / "api-anything" / "src" / "cli.ts"
    bun_executable: str = "bun"
    # Timeouts (matching api_service.py)
    timeouts: Dict[str, float] = None
    
    def __post_init__(self):
        if not self.socket_path:
            runtime_dir = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            self.socket_path = str(Path(runtime_dir) / "jarvis-api-agent" / "control.sock")
        if self.timeouts is None:
            self.timeouts = {
                "health": 3.0,
                "search": 65.0,
                "operations": 65.0,
                "call": 50.0,
                "propose": 125.0,
                "learn": 185.0,
            }


class APIAnythingAdapter:
    """
    Unified adapter for API Anything operations.
    
    Supports two backends:
    1. Unix socket service (existing JARVIS integration via api_service.py)
    2. Python HTTP client (direct connection to api-anything serve)
    
    The Unix socket service is preferred for production as it's already
    integrated with JARVIS skills and has proper deadline management.
    The Python client provides more control for batch operations and job monitoring.
    """
    
    def __init__(self, config: Optional[ServiceConfig] = None):
        self.config = config or ServiceConfig()
        self._http_client: Optional[APIAnythingClient] = None
        self._service_process: Optional[subprocess.Popen] = None
        self._service_started = False
    
    async def initialize(self, start_service: bool = True):
        """Initialize the adapter, optionally starting the service."""
        if start_service:
            await self.start_service()
        
        # Initialize HTTP client if available
        if HAS_PYTHON_CLIENT:
            self._http_client = APIAnythingClient(
                base_url=self.config.http_url,
                token=self.config.http_token,
            )
    
    async def start_service(self) -> bool:
        """Start the Unix socket service if not already running."""
        if self._service_started:
            return True
        
        # Check if service is already running
        if await self.health_check():
            self._service_started = True
            return True
        
        # Start the service
        try:
            env = os.environ.copy()
            env["API_ANYTHING_DIR"] = str(self.config.daemon_dir.parent)
            
            # Run: bun daemon.ts serve
            self._service_process = subprocess.Popen(
                [self.config.bun_executable, "daemon.ts", "serve"],
                cwd=str(self.config.daemon_dir),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            
            # Wait for service to be ready
            for _ in range(30):  # 30 second timeout
                await asyncio.sleep(1)
                if await self.health_check():
                    self._service_started = True
                    return True
            
            # Timeout
            await self.stop_service()
            return False
            
        except Exception:
            return False
    
    async def stop_service(self):
        """Stop the Unix socket service."""
        if self._service_process:
            self._service_process.terminate()
            try:
                self._service_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._service_process.kill()
                self._service_process.wait()
            self._service_process = None
        self._service_started = False
    
    async def health_check(self) -> bool:
        """Check if the service is healthy."""
        # Try Unix socket first
        if await self._socket_health_check():
            return True
        
        # Fallback to HTTP
        if self._http_client:
            try:
                result = await asyncio.wait_for(
                    asyncio.get_event_loop().run_in_executor(None, self._http_client.health),
                    timeout=self.config.timeouts["health"]
                )
                return result.get("status") == "ok"
            except Exception:
                pass
        
        return False
    
    async def _socket_health_check(self) -> bool:
        """Health check via Unix socket."""
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(self.config.socket_path),
                timeout=self.config.timeouts["health"]
            )
            writer.close()
            await writer.wait_closed()
            return True
        except Exception:
            return False
    
    async def _socket_request(self, operation: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Make a request via Unix socket (matching api_service.py)."""
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(self.config.socket_path, limit=1024*1024),
                timeout=2.0
            )
        except (OSError, asyncio.TimeoutError):
            return {"ok": False, "error": "Service unavailable"}
        
        deadline = self.config.timeouts.get(operation, 60.0)
        try:
            packet = json.dumps({"operation": operation, "arguments": arguments}) + "\n"
            writer.write(packet.encode())
            await writer.drain()
            
            # Read response with deadline
            async def read_response():
                data = b""
                while True:
                    chunk = await reader.read(65536)
                    if not chunk:
                        break
                    data += chunk
                    if data.endswith(b"\n"):
                        break
                return data
            
            raw = await asyncio.wait_for(read_response(), deadline)
            return json.loads(raw.decode())
            
        except (OSError, ValueError, asyncio.TimeoutError) as e:
            return {"ok": False, "error": f"Service error: {e}"}
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
    
    # --- Public API (matching skills/domains/api_anything.py adapters) ---
    
    async def search(self, query: str) -> Dict[str, Any]:
        """Search for existing website API operations."""
        if self._service_started:
            return await self._socket_request("search", {"query": query})
        elif self._http_client:
            return await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._http_client.find(query)
            )
        return {"ok": False, "error": "No backend available"}
    
    async def list_operations(self, site: str) -> Dict[str, Any]:
        """List available operations for a site."""
        if self._service_started:
            return await self._socket_request("operations", {"site": site})
        elif self._http_client:
            return await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._http_client.operations(site)
            )
        return {"ok": False, "error": "No backend available"}
    
    async def call_operation(
        self,
        site: str,
        op: str,
        args: Optional[Dict[str, Any]] = None,
        allow_writes: bool = False,
        request_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """Execute a learned API operation."""
        if self._service_started:
            return await self._socket_request("call", {
                "site": site,
                "op": op,
                "args": args or {},
                "allow_writes": allow_writes,
                "request_key": request_key,
            })
        elif self._http_client:
            return await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._http_client.call(site, op, args or {}, allow_writes=allow_writes, request_key=request_key)
            )
        return {"ok": False, "error": "No backend available"}
    
    async def propose_blueprint(self, problem: str) -> Dict[str, Any]:
        """Propose an API blueprint for a new website."""
        if self._service_started:
            return await self._socket_request("propose", {"problem": problem})
        # Propose not available via HTTP client directly, would need MCP
        return {"ok": False, "error": "Propose requires Unix socket service"}
    
    async def learn_and_activate(self, blueprint: Dict[str, Any]) -> Dict[str, Any]:
        """Execute browser learning and validation for an approved blueprint."""
        if self._service_started:
            return await self._socket_request("learn", {"blueprint": blueprint})
        elif self._http_client:
            return await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._http_client.learn(**blueprint)
            )
        return {"ok": False, "error": "No backend available"}
    
    # --- Extended API (Python client only) ---
    
    async def list_sites(self) -> List[Dict[str, Any]]:
        """List all available sites."""
        if self._http_client:
            return await asyncio.get_event_loop().run_in_executor(None, self._http_client.sites)
        return []
    
    async def batch_call(
        self,
        calls: List[Dict[str, Any]],
        concurrency: Optional[int] = None,
        wait: bool = True
    ) -> Dict[str, Any]:
        """Execute multiple operations in batch."""
        if self._http_client:
            return await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._http_client.batch(calls, concurrency=concurrency, wait=wait)
            )
        return {"ok": False, "error": "Batch requires HTTP client"}
    
    async def check_job(self, job_id: str) -> Dict[str, Any]:
        """Check status of a background job."""
        if self._http_client:
            return await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._http_client.job(job_id)
            )
        return {"ok": False, "error": "Job check requires HTTP client"}
    
    async def get_result(self, cursor: str) -> Dict[str, Any]:
        """Get results from a cursor."""
        if self._http_client:
            return await asyncio.get_event_loop().run_in_executor(
                None, lambda: self._http_client.result(cursor)
            )
        return {"ok": False, "error": "Result retrieval requires HTTP client"}
    
    async def close(self):
        """Close the adapter and stop service."""
        if self._http_client:
            self._http_client.close()
        await self.stop_service()
    
    async def __aenter__(self):
        await self.initialize()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()