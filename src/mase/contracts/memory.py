"""Unified memory-kind and scope contracts over existing MASE stores."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any


class MemoryKind(str, Enum):
    """Stable memory categories shared by facts, events, procedures and sessions."""

    SEMANTIC = "semantic"
    EPISODIC = "episodic"
    PROCEDURAL = "procedural"
    WORKING = "working"


@dataclass(frozen=True)
class MemoryScope:
    """Namespace scope plus optional runtime attachment scope."""

    tenant_id: str = ""
    workspace_id: str = ""
    visibility: str = "private"
    session_id: str = ""
    thread_id: str = ""
    agent_id: str = ""

    def to_filters(self) -> dict[str, str]:
        """Return filters supported by existing persistence APIs."""
        filters = {"visibility": self.visibility or "private"}
        if self.tenant_id:
            filters["tenant_id"] = self.tenant_id
        if self.workspace_id:
            filters["workspace_id"] = self.workspace_id
        return filters

    def to_dict(self) -> dict[str, str]:
        """Return the complete namespace and attachment scope."""
        return asdict(self)


@dataclass(frozen=True)
class MemoryRecordDescriptor:
    """Normalized view of one existing storage surface."""

    record_type: str
    kind: MemoryKind
    scope: MemoryScope
    metadata: dict[str, Any]


_RECORD_KINDS = {
    "fact": MemoryKind.SEMANTIC,
    "entity_state": MemoryKind.SEMANTIC,
    "event": MemoryKind.EPISODIC,
    "memory_log": MemoryKind.EPISODIC,
    "snapshot": MemoryKind.EPISODIC,
    "episodic_snapshot": MemoryKind.EPISODIC,
    "procedure": MemoryKind.PROCEDURAL,
    "procedure_registry": MemoryKind.PROCEDURAL,
    "session_context": MemoryKind.WORKING,
}


def describe_memory_record(
    record_type: str,
    *,
    claim_type: str | None = None,
    scope: MemoryScope | None = None,
    metadata: dict[str, Any] | None = None,
) -> MemoryRecordDescriptor:
    """Describe an existing MASE record without changing its storage schema."""
    normalized = str(record_type or "").strip().lower()
    if normalized not in _RECORD_KINDS:
        raise ValueError(f"unsupported memory record type: {record_type!r}")
    kind = _RECORD_KINDS[normalized]
    if normalized in {"fact", "entity_state"} and claim_type == "tool_state":
        kind = MemoryKind.WORKING
    details = dict(metadata or {})
    if claim_type:
        details["claim_type"] = claim_type
    return MemoryRecordDescriptor(
        record_type=normalized,
        kind=kind,
        scope=scope or MemoryScope(),
        metadata=details,
    )


__all__ = ["MemoryKind", "MemoryRecordDescriptor", "MemoryScope", "describe_memory_record"]
