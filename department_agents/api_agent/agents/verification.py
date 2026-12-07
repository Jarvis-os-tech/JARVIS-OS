"""Verification Agent — validates integrations, response schemas, data relevance, and reliability."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import BaseAgent, AgentContext
from ..tasks.contracts import Task, TaskResult, TaskStatus, PermissionScope


class VerificationAgent(BaseAgent):
    """Validates learned integrations, response schemas, data relevance, and reliability."""
    
    name = "Verification Agent"
    description = "Validates integrations, response schemas, data relevance, and reliability"
    tools = frozenset({"api_anything_call"})
    
    def set_registry(self, registry):
        self._registry = registry
    
    async def _execute(self, task: Task) -> TaskResult:
        task_type = task.type
        
        if task_type == "verify":
            return await self._verify_integration(task)
        elif task_type == "validate_schema":
            return await self._validate_schema(task)
        elif task_type == "test_reliability":
            return await self._test_reliability(task)
        else:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Unknown task type: {task_type}",
            )
    
    async def _verify_integration(self, task: Task) -> TaskResult:
        """Verify a learned integration by executing test calls."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        test_cases = task.inputs.get("test_cases", [])
        
        if not site or not operation:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Both 'site' and 'operation' are required",
            )
        
        if not test_cases:
            # Use default test cases from registry or generate basic ones
            test_cases = [{}]
        
        results = []
        all_passed = True
        
        for i, test_args in enumerate(test_cases):
            result = await self.dispatch("api_anything_call", {
                "site": site,
                "op": operation,
                "args": test_args,
            })
            
            passed = result.get("ok", True)
            all_passed = all_passed and passed
            
            results.append({
                "test_case": i,
                "args": test_args,
                "passed": passed,
                "result": result.get("data") if passed else None,
                "error": result.get("error") if not passed else None,
            })
        
        # Check response schema consistency
        schema_valid = self._validate_response_schema(results)
        
        verification_status = "verified" if all_passed and schema_valid else "failed"
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED if all_passed else TaskStatus.FAILED,
            data={
                "site": site,
                "operation": operation,
                "verification_status": verification_status,
                "test_results": results,
                "all_passed": all_passed,
                "schema_valid": schema_valid,
            },
            source_references=[f"verification:{site}:{operation}"],
        )
    
    async def _validate_schema(self, task: Task) -> TaskResult:
        """Validate that an operation's response matches its declared schema."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        expected_schema = task.inputs.get("expected_schema", {})
        
        if not site or not operation:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Both 'site' and 'operation' are required",
            )
        
        # Execute a test call
        result = await self.dispatch("api_anything_call", {
            "site": site,
            "op": operation,
            "args": task.inputs.get("test_args", {}),
        })
        
        if not result.get("ok", True):
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error=f"Test call failed: {result.get('error')}",
            )
        
        actual_data = result.get("data")
        schema_match = self._match_schema(actual_data, expected_schema)
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED if schema_match else TaskStatus.FAILED,
            data={
                "site": site,
                "operation": operation,
                "schema_match": schema_match,
                "expected_schema": expected_schema,
                "actual_sample": actual_data,
            },
        )
    
    async def _test_reliability(self, task: Task) -> TaskResult:
        """Test integration reliability over multiple calls."""
        site = task.inputs.get("site", "")
        operation = task.inputs.get("operation", "")
        num_calls = task.inputs.get("num_calls", 5)
        test_args = task.inputs.get("test_args", {})
        
        if not site or not operation:
            return TaskResult(
                task_id=task.id,
                status=TaskStatus.FAILED,
                error="Both 'site' and 'operation' are required",
            )
        
        results = []
        successes = 0
        latencies = []
        
        import time
        for i in range(num_calls):
            start = time.time()
            result = await self.dispatch("api_anything_call", {
                "site": site,
                "op": operation,
                "args": test_args,
            })
            elapsed = time.time() - start
            
            passed = result.get("ok", True)
            if passed:
                successes += 1
            
            latencies.append(elapsed)
            results.append({
                "call": i,
                "passed": passed,
                "latency_ms": elapsed * 1000,
                "error": result.get("error") if not passed else None,
            })
        
        success_rate = successes / num_calls if num_calls > 0 else 0
        avg_latency = sum(latencies) / len(latencies) if latencies else 0
        
        return TaskResult(
            task_id=task.id,
            status=TaskStatus.COMPLETED,
            data={
                "site": site,
                "operation": operation,
                "success_rate": success_rate,
                "avg_latency_ms": avg_latency,
                "total_calls": num_calls,
                "successful_calls": successes,
                "results": results,
                "reliable": success_rate >= 0.8 and avg_latency < 30,
            },
        )
    
    def _validate_response_schema(self, results: List[Dict[str, Any]]) -> bool:
        """Check that successful responses have consistent structure."""
        successful = [r for r in results if r["passed"]]
        if len(successful) < 2:
            return True  # Not enough data to validate
        
        # Simple check: all results should be same type (list vs dict)
        first_type = type(successful[0]["result"])
        return all(type(r["result"]) == first_type for r in successful)
    
    def _match_schema(self, data: Any, expected: Dict[str, Any]) -> bool:
        """Simple schema matching (can be extended with jsonschema)."""
        if not expected:
            return True
        
        if isinstance(expected, dict) and isinstance(data, dict):
            for key, exp_type in expected.items():
                if key not in data:
                    return False
                if not self._check_type(data[key], exp_type):
                    return False
            return True
        
        return self._check_type(data, expected)
    
    def _check_type(self, value: Any, expected_type: Any) -> bool:
        """Check if value matches expected type."""
        if expected_type == "string":
            return isinstance(value, str)
        elif expected_type == "number":
            return isinstance(value, (int, float))
        elif expected_type == "integer":
            return isinstance(value, int)
        elif expected_type == "boolean":
            return isinstance(value, bool)
        elif expected_type == "array":
            return isinstance(value, list)
        elif expected_type == "object":
            return isinstance(value, dict)
        elif isinstance(expected_type, dict):
            return self._match_schema(value, expected_type)
        return True