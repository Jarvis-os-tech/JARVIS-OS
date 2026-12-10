"""Memory Department domain adapter for JARVIS OS.
Exposes the Sovereign Memory Department (6 specialized agents) to Jarvis orchestrator and Gemini Live.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional


ADAPTERS = {
    "memory.sync": "_adapter_sync_memory_department",
    "memory.compact": "_adapter_compact_memory_history",
    "memory.prune": "_adapter_prune_memory_vault",
    "memory.reflect": "_adapter_memory_reflect",
}

ADAPTER_COMMANDS = {
    "memory.sync": (),
    "memory.compact": (),
    "memory.prune": (),
    "memory.reflect": (),
}


if TYPE_CHECKING:
    from typing import Literal, Protocol, overload

    class _MemoryDepartmentHost(Protocol):
        """Department receipts exposed through DesktopSkills._memory_operation."""

        @overload
        async def _memory_operation(
            self, method: Literal["memory_department"], /, *,
            operation: Literal["sync_sessions_to_vault", "run_nightly_reflection"],
        ) -> dict[str, Any]: ...

        @overload
        async def _memory_operation(
            self, method: Literal["memory_department"], /, *,
            operation: Literal["compact_date"], target_date: str,
        ) -> dict[str, Any]: ...

        @overload
        async def _memory_operation(
            self, method: Literal["memory_department"], /, *,
            operation: Literal["compact_all_history"],
        ) -> list[dict[str, Any]]: ...

        @overload
        async def _memory_operation(
            self, method: Literal["memory_department"], /, *,
            operation: Literal["prune_empty_files"], dry_run: bool,
        ) -> dict[str, Any]: ...


class MemoryDomain:
    """Domain adapter for Sovereign Memory Department in JARVIS OS."""

    async def _adapter_sync_memory_department(self: _MemoryDepartmentHost) -> Dict[str, Any]:
        return await self._memory_operation("memory_department", operation="sync_sessions_to_vault")

    async def _adapter_compact_memory_history(self: _MemoryDepartmentHost, target_date: Optional[str] = None) -> Dict[str, Any]:
        if target_date:
            return await self._memory_operation("memory_department", operation="compact_date",
                                                target_date=target_date)
        compacted = await self._memory_operation("memory_department", operation="compact_all_history")
        return {"status": "COMPACTED_ALL", "compacted_count": len(compacted),
                "files": [entry["filename"] for entry in compacted]}

    async def _adapter_prune_memory_vault(self: _MemoryDepartmentHost, dry_run: bool = False) -> Dict[str, Any]:
        return await self._memory_operation("memory_department", operation="prune_empty_files",
                                            dry_run=dry_run)

    async def _adapter_memory_reflect(self: _MemoryDepartmentHost) -> Dict[str, Any]:
        return await self._memory_operation("memory_department", operation="run_nightly_reflection")
