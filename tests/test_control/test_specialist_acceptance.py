"""Built-in specialist predicates follow the awaitable acceptance contract."""

from unittest.mock import AsyncMock

import pytest

from harness.specialist_registry import (
    BoundedTask,
    SpecialistRole,
    create_default_registry,
    execute_bounded_task,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "capability_name"),
    [
        (SpecialistRole.SERVICES_PROCESSES, "system_control"),
        (SpecialistRole.PACKAGES, "package_install"),
        (SpecialistRole.FILES_STORAGE, "btrfs_snapshot"),
        (SpecialistRole.NETWORKING, "firewall_control"),
    ],
)
async def test_builtin_acceptance_requires_explicit_structured_success(role, capability_name):
    registry = create_default_registry()
    capability = next(cap for cap in registry.get_capabilities(role) if cap.name == capability_name)
    predicate = capability.acceptance_predicate
    assert predicate is not None
    assert await predicate({"status": "success"}) is True
    assert await predicate({"status": "failed"}) is False
    assert await predicate({"status": "completed"}) is False
    assert await predicate({"output": "success"}) is False
    assert await predicate({}) is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("receipt", "expected"),
    [({"status": "success"}, "completed"), ({"status": "failed"}, "rejected"), ({"output": "success"}, "rejected")],
)
async def test_bounded_task_validates_receipt_before_checkpointing(receipt, expected):
    registry = create_default_registry()
    task = BoundedTask(
        task_id="test-task",
        specialist_role=SpecialistRole.SERVICES_PROCESSES,
        capability="system_control",
        prompt="Synthetic runner only",
        arguments={"action": "status", "service": "test.service"},
    )
    execute = AsyncMock(return_value=receipt)
    checkpoint = AsyncMock()
    result = await execute_bounded_task(task, registry, execute, checkpoint)
    execute.assert_awaited_once_with(task.capability, task.arguments)
    assert result["status"] == expected
    assert result["result"] == receipt
    if expected == "completed":
        checkpoint.assert_awaited_once_with(task, receipt)
    else:
        assert result["reason"] == "Acceptance predicate failed"
        checkpoint.assert_not_awaited()
