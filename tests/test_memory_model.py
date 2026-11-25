from __future__ import annotations

from mase.contracts.memory import MemoryKind, MemoryScope, describe_memory_record


def test_unified_memory_kinds_cover_existing_storage_surfaces() -> None:
    assert describe_memory_record("fact", claim_type="project_fact").kind is MemoryKind.SEMANTIC
    assert describe_memory_record("event").kind is MemoryKind.EPISODIC
    assert describe_memory_record("snapshot").kind is MemoryKind.EPISODIC
    assert describe_memory_record("procedure").kind is MemoryKind.PROCEDURAL
    assert describe_memory_record("session_context").kind is MemoryKind.WORKING


def test_memory_scope_keeps_namespace_and_runtime_scope_separate() -> None:
    scope = MemoryScope(
        tenant_id="tenant-a",
        workspace_id="workspace-b",
        visibility="private",
        session_id="session-c",
        thread_id="thread-d",
        agent_id="agent-e",
    )

    assert scope.to_filters() == {
        "tenant_id": "tenant-a",
        "workspace_id": "workspace-b",
        "visibility": "private",
    }
    assert scope.to_dict()["session_id"] == "session-c"
