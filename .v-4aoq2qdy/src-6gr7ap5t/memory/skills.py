"""Memory skills adapter providing clean tool execution and voice integration."""
from __future__ import annotations

import asyncio
import inspect
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from kernel.workers import BoundedWorker, WorkerBusyError

from .bridge import MemoryBridge
from .bridge import MemoryError as BridgeMemoryError
from .categories import CATEGORIES
from .config import Config, MemoryConfig

if TYPE_CHECKING:
    from typing import Literal, NotRequired, TypedDict

    class _PropertySchema(TypedDict):
        type: Literal['string', 'integer', 'array']
        minimum: NotRequired[int]
        maximum: NotRequired[int]
        enum: NotRequired[list[str]]
        items: NotRequired[_PropertySchema]

    class _ParameterSchema(TypedDict):
        type: Literal['object']
        properties: dict[str, _PropertySchema]
        required: list[str]

    class _Declaration(TypedDict):
        name: str
        description: str
        parameters_json_schema: NotRequired[_ParameterSchema]


log = logging.getLogger(__name__)


class SkillError(Exception):
    """Raised when a skill or memory tool fails."""


class MemorySkills:
    """Memory skill router and worker adapter."""

    def __init__(self, config: Config | None = None, api_key: str | None = None):
        self.config = config or Config()
        self._memory_config = getattr(self.config, "memory", MemoryConfig())
        self._memory_api_key = api_key
        self._memory_writes: set[asyncio.Task] = set()
        self._worker = BoundedWorker('jarvis-memory')
        self._closed = False
        self._capture_dropped = 0
        self._capture_failures = 0
        self.memory = MemoryBridge(self._memory_config, api_key=api_key)

        # Declarations matching manifest
        if self._memory_config.enabled:
            self.declarations: list[_Declaration] = [
                {"name": "remember_memory", "description": "Save a verified user preference or fact."},
                {"name": "recall_memory", "description": "Search persistent continuous memory across all past conversations, dialogue history, facts, user preferences, and profile notes."},
                {"name": "recall_conversation", "description": "Recall past conversation turns and dialogue history across continuous memory. Use this to remember what the user and assistant discussed yesterday, earlier, or in previous interactions."},
                {"name": "forget_memory", "description": "Remove a memory fact."},
                {"name": "clear_memory", "description": "Clear all memory facts."},
                {"name": "update_memory_profile", "description": "Update core profile notes."},
                {"name": "index_memory_document", "description": "Index a document into memory."},
                {"name": "memory_status", "description": "Retrieve memory system status."},
                {"name": "sync_memory_vault", "description": "Sync memory with Obsidian vault."},
                {"name": "correct_memory", "description": "Correct an existing memory entry."},
                {"name": "memory_history", "description": "Retrieve revision history for a memory."},
            ]
        else:
            self.declarations = []
        parameters: dict[str, tuple[dict[str, _PropertySchema], list[str]]] = {
            'remember_memory': ({'text': {'type': 'string'}, 'category': {'type': 'string'}, 'scope': {'type': 'string'}}, ['text']),
            'recall_memory': ({'query': {'type': 'string'}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50}, 'device': {'type': 'string', 'enum': ['all', 'pc', 'mobile']}}, []),
            'recall_conversation': ({'query': {'type': 'string'}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50}, 'device': {'type': 'string', 'enum': ['all', 'pc', 'mobile']}}, []),
            'forget_memory': ({'text': {'type': 'string'}, 'scope': {'type': 'string'}}, ['text']),
            'clear_memory': ({}, []),
            'update_memory_profile': ({'name': {'type': 'string'}, 'content': {'type': 'string'}}, ['name', 'content']),
            'index_memory_document': ({'path': {'type': 'string'}}, ['path']),
            'memory_status': ({}, []),
            'sync_memory_vault': ({}, []),
            'correct_memory': ({'memory_id': {'type': 'string'}, 'text': {'type': 'string'}, 'reason': {'type': 'string'}}, ['memory_id', 'text']),
            'memory_history': ({'memory_id': {'type': 'string'}}, ['memory_id']),
        }
        for declaration in self.declarations:
            properties, required = parameters[declaration['name']]
            if declaration['name'] == 'recall_memory':
                properties.update(category={'type': 'string', 'enum': ['all', *CATEGORIES, 'conversations', 'documents']}, scope={'type': 'string'})
            elif declaration['name'] == 'remember_memory':
                properties['category']['enum'] = ['auto', *CATEGORIES]
                properties.update(steps={'type':'array', 'items':{'type':'string'}}, outcome={'type':'string'}, occurred_at={'type':'integer'})
                declaration['description'] = 'Save categorized user-stated memory. Categories include preferences, personal, facts and instructions. Instructions are guidance, not execution authorization. Scope defaults to user; project:NAME is isolated.'
            declaration['parameters_json_schema'] = {
                'type': 'object', 'properties': properties, 'required': required,
            }

    async def start(self) -> None:
        await self._memory_operation('start')

    async def sync_companion(self, records):
        return await self._memory_operation('sync_companion', records=records)

    async def context_async(self) -> str:
        if not self._memory_config.enabled:
            return ''
        return (await self._memory_operation('context'))[:self._memory_config.context_max_chars]

    def memory_context(self) -> str:
        """Render recent relevant memory context within configured character budget."""
        if not self._memory_config.enabled:
            return ""
        try:
            ctx = self.memory.context()
            return ctx[:self._memory_config.context_max_chars]
        except Exception as error:  # noqa: BLE001 - preserve memory-aware responses when any provider fails.
            log.warning("Memory context extraction failed: %s", error)
            return ""

    async def execute(self, tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
        arguments = arguments or {}
        adapter_map: dict[str, Callable[..., Awaitable[Any]]] = {
            "remember_memory": self._adapter_remember_memory,
            "recall_memory": self._adapter_recall_memory,
            "recall_conversation": self._adapter_recall_conversation,
            "forget_memory": self._adapter_forget_memory,
            "clear_memory": self._adapter_clear_memory,
            "update_memory_profile": self._adapter_update_memory_profile,
            "index_memory_document": self._adapter_index_memory_document,
            "memory_status": self._adapter_memory_status,
            "sync_memory_vault": self._adapter_sync_memory_vault,
            "correct_memory": self._adapter_correct_memory,
            "memory_history": self._adapter_memory_history,
        }
        handler = adapter_map.get(tool_name)
        if not handler:
            raise SkillError(f"Unknown memory tool: {tool_name}")
        return await handler(**arguments)

    async def _memory_operation(self, method: str, **kwargs: Any) -> Any:
        try:
            fn = getattr(self.memory, method)
            if inspect.iscoroutinefunction(fn):
                return await fn(**kwargs)
            if self._closed:
                raise SkillError('Memory worker is closed')
            return await self._worker.run(fn, **kwargs)
        except (BridgeMemoryError, OSError, UnicodeError, sqlite3.Error, ValueError, WorkerBusyError) as error:
            raise SkillError(str(error)) from None

    async def _adapter_remember_memory(self, text: str, category='auto', scope='user', steps=None, outcome=None, occurred_at=None) -> dict[str, Any]:
        return await self._memory_operation("remember", text=text, category=category, scope=scope, steps=steps, outcome=outcome, occurred_at=occurred_at)

    async def _adapter_recall_memory(self, query: str = "", limit: int = 20, device: str | None = None, category='all', scope='user') -> dict[str, Any]:
        res = await self._memory_operation("recall", query=query, limit=limit, device=device, category=category, scope=scope)
        status = await self._memory_operation("status")
        res["total_stored_messages"] = status.get("conversation_messages", 0)
        return res

    async def _adapter_recall_conversation(self, query: str = "", limit: int = 20, device: str | None = None) -> dict[str, Any]:
        turns = await self._memory_operation("recall_history", query=query, limit=limit, device=device)
        status = await self._memory_operation("status")
        return {
            "count": len(turns),
            "total_stored_messages": status.get("conversation_messages", len(turns)),
            "pc_messages": status.get("pc_messages", 0),
            "mobile_messages": status.get("mobile_messages", 0),
            "messages": turns,
            "summary": f"Retrieved {len(turns)} conversation turns from continuous memory.",
        }

    async def _adapter_forget_memory(self, text: str, scope='user') -> dict[str, Any]:
        return await self._memory_operation("forget", text=text, scope=scope)

    async def _adapter_clear_memory(self) -> dict[str, Any]:
        return await self._memory_operation("clear")

    async def _adapter_update_memory_profile(self, name: str, content: str) -> dict[str, Any]:
        return await self._memory_operation("update_profile", name=name, content=content)

    async def _adapter_index_memory_document(self, path: str) -> dict[str, Any]:
        return await self._memory_operation("index_document", path=path)

    async def _adapter_memory_status(self) -> dict[str, Any]:
        result = await self._memory_operation("status")
        result['capture_worker'] = {'pending': len(self._memory_writes),
            'dropped_exchanges': self._capture_dropped, 'failed_exchanges': self._capture_failures,
            'counters_scope': 'current_process', 'closed': self._closed}
        return result

    async def _adapter_sync_memory_vault(self) -> dict[str, Any]:
        return await self._memory_operation("sync_obsidian")

    async def _adapter_correct_memory(self, memory_id: str, text: str, reason: str = '') -> dict[str, Any]:
        return await self._memory_operation("correct", memory_id=memory_id, text=text, reason=reason)

    async def _adapter_memory_history(self, memory_id: str) -> dict[str, Any]:
        return await self._memory_operation("memory_history", memory_id=memory_id)

    def queue_memory_exchange(self, user: str, assistant: str, device: str = "pc") -> None:
        if not self._memory_config.enabled:
            return
        if not user and not assistant:
            return
        if len(self._memory_writes) >= 16:
            self._capture_dropped += 1
            log.warning("Memory capture backlog full; dropping exchange")
            return

        if self._closed:
            return

        async def _do_record():
            await self._memory_operation('record_exchange', user_text=user, assistant_text=assistant, device=device)
            log.info("Continuous memory saved exchange (device=%s, user=%d chars, assistant=%d chars)", device, len(user), len(assistant))

        task = asyncio.create_task(_do_record())
        self._memory_writes.add(task)

        def finished(done: asyncio.Task) -> None:
            self._memory_writes.discard(done)
            try:
                done.result()
            except asyncio.CancelledError:
                pass
            except Exception as error:  # noqa: BLE001 - background capture failures must be counted and logged.
                self._capture_failures += 1
                log.warning("Memory capture failed: %s", type(error).__name__)

        task.add_done_callback(finished)

    async def close_agent_jobs(self) -> None:
        if self._memory_writes:
            await asyncio.gather(*tuple(self._memory_writes), return_exceptions=True)
        self._closed = True
        await self._worker.close(finalizer=self.memory.close)


# Compatibility alias for tests and legacy callers
DesktopSkills = MemorySkills
