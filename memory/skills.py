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
        type: Literal['string', 'integer', 'array', 'boolean']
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

    def __init__(self, config: Config | object | None = None, api_key: str | None = None):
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
                {"name": "erase_memory", "description": "Soft-delete a memory into 7-day recoverable trash (or permanently purge with purge=true)."},
                {"name": "trash_memory", "description": "List, restore, edit, or permanently purge items in the 7-day memory trash."},
                {"name": "memory_consent", "description": "List, approve, or deny pending sensitive-memory consent requests."},
                {"name": "memory_highlights", "description": "Generate or retrieve grounded daily highlights for a date."},
                {"name": "proactive_followup", "description": "Manage proactive follow-up goals, checkpoints, ticks, and inbox cards."},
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
            'erase_memory': ({'target': {'type': 'string'}, 'scope': {'type': 'string'}, 'purge': {'type': 'boolean'}}, ['target']),
            'trash_memory': ({'action': {'type': 'string', 'enum': ['list', 'restore', 'purge', 'edit']}, 'memory_id': {'type': 'string'}, 'text': {'type': 'string'}}, ['action']),
            'memory_consent': ({'action': {'type': 'string', 'enum': ['list', 'approve', 'deny']}, 'event_id': {'type': 'string'}}, ['action']),
            'memory_highlights': ({'day': {'type': 'string'}, 'use_nim': {'type': 'boolean'}}, []),
            'proactive_followup': ({
                'action': {'type': 'string', 'enum': ['add', 'checkpoint', 'inbox', 'tick', 'ack', 'complete', 'cancel', 'status']},
                'goal': {'type': 'string'},
                'due': {'type': 'string'},
                'checkpoint': {'type': 'string'},
                'id': {'type': 'string'},
            }, ['action']),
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

    async def context_async(self) -> str:
        if self._closed or not self._memory_config.enabled:
            return ''
        try:
            return (await self._memory_operation('context'))[:self._memory_config.context_max_chars]
        except SkillError:
            log.warning('Memory context unavailable; continuing without recalled data')
            return ''

    def memory_context(self) -> str:
        """Render recent relevant memory context within configured character budget."""
        if self._closed or not self._memory_config.enabled:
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
            "erase_memory": self._adapter_erase_memory,
            "trash_memory": self._adapter_trash_memory,
            "memory_consent": self._adapter_memory_consent,
            "memory_highlights": self._adapter_memory_highlights,
            "proactive_followup": self._adapter_proactive_followup,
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

    async def _adapter_erase_memory(self, target: str, scope: str = "user", purge: bool = False) -> dict[str, Any]:
        return await self._memory_operation("erase", target=target, scope=scope, purge=purge)

    async def _adapter_trash_memory(self, action: str, memory_id: str = "", text: str = "") -> dict[str, Any]:
        if action == "list":
            items = await self._memory_operation("trash")
            return {"count": len(items), "items": items}
        if not memory_id:
            raise SkillError("memory_id is required")
        if action == "restore":
            return await self._memory_operation("restore", memory_id=memory_id)
        if action == "purge":
            return await self._memory_operation("purge", memory_id=memory_id)
        if action == "edit":
            return await self._memory_operation("edit_trash", memory_id=memory_id, text=text)
        raise SkillError(f"Unknown trash action: {action}")

    async def _adapter_memory_consent(self, action: str, event_id: str = "") -> dict[str, Any]:
        if action == "list":
            items = await self._memory_operation("pending_consent")
            return {"count": len(items), "pending": items}
        if not event_id:
            raise SkillError("event_id is required")
        if action in ("approve", "deny"):
            return await self._memory_operation("approve_consent", event_id=event_id, allow=(action == "approve"))
        raise SkillError(f"Unknown consent action: {action}")

    async def _adapter_memory_highlights(self, day: str | None = None, use_nim: bool = True) -> dict[str, Any]:
        return await self._memory_operation("daily_highlights", day=day, use_nim=use_nim)

    async def _adapter_proactive_followup(
        self,
        action: str,
        goal: str = "",
        due: str = "",
        checkpoint: str = "",
        id: str = "",
    ) -> dict[str, Any]:
        from hashlib import sha256

        from .proactive import ProactiveRuntime, default_root

        def _run() -> dict[str, Any]:
            rt = ProactiveRuntime(default_root(self.memory.root))
            if action == "status":
                return {**rt.control_state(), "inbox": len(rt.inbox()), "sources": len(rt.source_list())}
            if action == "inbox":
                items = rt.inbox()
                return {"count": len(items), "items": items}
            if action == "tick":
                ids = rt.tick()
                return {"ready_ids": ids, "count": len(ids)}
            if action == "add":
                if not goal or not due:
                    raise ValueError("goal and due are required")
                gid = "goal-" + sha256(goal.encode()).hexdigest()[:8]
                try:
                    existing = rt.get_goal(gid)
                except ValueError:
                    rt.add_goal(gid, goal, checkpoint=checkpoint)
                else:
                    if checkpoint and existing["checkpoint"] != checkpoint:
                        rt.set_checkpoint(gid, checkpoint)
                slot = rt.add_slot(gid, due, checkpoint="")
                rt.publish()
                return {"status": "scheduled", "goal_id": gid, "slot": slot}
            if not id:
                raise ValueError("id is required")
            if action == "checkpoint":
                res = rt.checkpoint(id, checkpoint)
                rt.publish()
                return res
            if action == "ack":
                res = rt.ack(id)
                rt.publish()
                return res
            if action == "complete":
                res = rt.complete(id)
                rt.publish()
                return res
            if action == "cancel":
                res = rt.cancel(id)
                rt.publish()
                return res
            raise ValueError(f"Unknown proactive action: {action}")

        if self._closed:
            raise SkillError("Memory worker is closed")
        try:
            return await self._worker.run(_run)
        except (ValueError, OSError, sqlite3.Error, WorkerBusyError) as error:
            raise SkillError(str(error)) from None

    def queue_memory_exchange(self, user: str, assistant: str, device: str = "pc", *, session_id: str = "") -> None:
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

        session_id = session_id or (self.memory.session.session_id if self.memory.session else '')

        async def _do_record():
            await self._memory_operation('record_exchange', user_text=user, assistant_text=assistant,
                                         device=device, session_id=session_id)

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
