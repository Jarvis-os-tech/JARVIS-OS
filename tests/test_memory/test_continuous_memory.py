"""Tests for Phases 2, 3, 5 (Entity Registry), and 6 (Consolidation)."""

from __future__ import annotations

import pytest

from memory.continuous import ContinuousMemoryStore, OptimisticLockError
from memory.lifecycle import MemoryLifecycle
from memory.session import SessionStore


def test_continuous_namespace_ignores_session_isolation(tmp_path):
    store = ContinuousMemoryStore(tmp_path / "continuous.db")
    try:
        store.put_working_memory("active_branch", "main", session_id="sess-a")
        # Different session_id can read and update the same logical namespace
        entry = store.get_working_memory("active_branch")
        assert entry is not None
        assert entry.value == "main"
        assert entry.session_id == "sess-a"

        updated = store.put_working_memory("active_branch", "feat/x", session_id="sess-b")
        assert updated.state_version == 2
        assert store.get_working_memory("active_branch").value == "feat/x"
    finally:
        store.close()


def test_task_state_optimistic_locking_and_idempotency(tmp_path):
    store = ContinuousMemoryStore(tmp_path / "continuous.db")
    try:
        t1 = store.create_task(
            "task-1",
            "Ship continuous memory",
            related_entities=["ent_1"],
            pending_steps=["step1", "step2"],
            session_id="sess-1",
            idempotency_key="create-task-1",
        )
        assert t1.state_version == 1

        # Idempotent create returns existing task without error
        t1_dup = store.create_task(
            "task-1",
            "Ship continuous memory",
            idempotency_key="create-task-1",
        )
        assert t1_dup.state_version == 1

        # Agent A updates with expected_version=1
        t_a = store.update_task(
            "task-1",
            expected_version=1,
            status="in_progress",
            completed_steps=["step1"],
            pending_steps=["step2"],
            current_step="step2",
            resume_checkpoint="cp-1",
            idempotency_key="upd-1",
        )
        assert t_a.state_version == 2

        # Idempotent retry of upd-1 succeeds without bumping version
        t_a_retry = store.update_task(
            "task-1",
            expected_version=1,
            status="in_progress",
            idempotency_key="upd-1",
        )
        assert t_a_retry.state_version == 2

        # Concurrent Agent B with stale expected_version=1 fails (T08)
        with pytest.raises(OptimisticLockError):
            store.update_task(
                "task-1",
                expected_version=1,
                status="failed",
                idempotency_key="upd-2-stale",
            )
    finally:
        store.close()


def test_entity_registry_resolve_and_rename(tmp_path):
    store = ContinuousMemoryStore(tmp_path / "continuous.db")
    try:
        e1 = store.register_entity(
            "AuthService",
            entity_id="ent_auth",
            aliases=["auth", "login_service"],
            paths=["src/auth.py"],
            relationships={"depends_on": ["ent_db"]},
        )
        e2 = store.register_entity(
            "AuthMiddleware",
            entity_id="ent_mw",
            aliases=["auth_mw"],
            paths=["src/middleware/auth.py"],
        )

        # Exact match
        res = store.resolve_entity("AuthService")
        assert res.status == "matched"
        assert res.entity is not None
        assert res.entity.entity_id == e1.entity_id

        # Ambiguous partial match (T11)
        amb = store.resolve_entity("auth")
        # Exact alias "auth" matches e1 uniquely; partial "src/" matches both
        assert amb.status == "matched"
        amb_multi = store.resolve_entity("src/")
        assert amb_multi.status == "ambiguous"
        assert {c.entity_id for c in amb_multi.candidates} == {e1.entity_id, e2.entity_id}

        # Rename preserves entity_id (T06)
        renamed = store.register_rename("src/auth.py", "src/security/auth.py")
        assert len(renamed) == 1
        assert renamed[0].entity_id == "ent_auth"
        assert "src/security/auth.py" in renamed[0].paths
        assert "src/auth.py" in renamed[0].aliases
    finally:
        store.close()


def test_consolidation_preserves_unfinished_objectives_and_checkpoints(tmp_path):
    # SessionStore.consolidate (T09)
    sstore = SessionStore(tmp_path / "sessions.db", consolidation_threshold=4)
    try:
        sess = sstore.get_or_create("user-1")
        sstore.save_message(sess.session_id, "user", "hi", timestamp=1.0)
        sstore.save_message(
            sess.session_id,
            "system",
            "Objective: migrate DB",
            metadata={"objective": "migrate DB", "status": "in_progress", "resume_checkpoint": "cp-1"},
            timestamp=2.0,
        )
        sstore.save_message(sess.session_id, "assistant", "working", timestamp=3.0)
        sstore.save_message(sess.session_id, "user", "status?", timestamp=4.0)
        sstore.save_message(sess.session_id, "assistant", "almost done", timestamp=5.0)

        loaded = sstore.get_or_create("user-1")
        contents = [m.content for m in loaded.messages]
        assert "Objective: migrate DB" in contents
    finally:
        sstore.close()

    # MemoryLifecycle.save_highlights (T09)
    lc = MemoryLifecycle(tmp_path / "lifecycle.db")
    lc.save_highlights(
        "2026-12-27",
        source_digest="d1",
        model="m1",
        highlights=[
            {"task_id": "t1", "status": "in_progress", "resume_checkpoint": "cp-1", "text": "Unfinished"},
            {"task_id": "t2", "status": "completed", "text": "Done"},
        ],
    )
    lc.save_highlights(
        "2026-12-27",
        source_digest="d2",
        model="m1",
        highlights=[{"task_id": "t3", "status": "completed", "text": "New"}],
    )
    saved = lc.get_highlights("2026-12-27")
    assert saved is not None
    task_ids = {h.get("task_id") for h in saved["highlights"]}
    assert "t1" in task_ids
    assert "t3" in task_ids
    assert "t2" not in task_ids
