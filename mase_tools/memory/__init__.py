from __future__ import annotations

import re
from typing import Any

from .api import mase2_facts_first_recall, mase2_write_interaction
from .db_core import fetch_memory_rows


def _query_terms(query: str) -> list[str]:
    source = str(query or "").strip()
    terms = re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{1,}|[\u4e00-\u9fff]{2,}", source)
    return list(dict.fromkeys(terms)) or ([source] if source else [])


def search_memory(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Run the real facts-first recall path for a free-text query."""
    if limit < 1:
        raise ValueError("limit must be positive")
    return mase2_facts_first_recall(
        _query_terms(query),
        full_query=query,
        limit=limit,
    )


def write_interaction(content: str) -> str:
    """Write a compatibility interaction into the canonical event log."""
    source = str(content or "").strip()
    if not source:
        raise ValueError("content must be non-empty")
    return mase2_write_interaction("default", "user", source)


def browse_date(date_str: str) -> list[dict[str, Any]]:
    """Return canonical event rows whose recorded timestamp starts with YYYY-MM-DD."""
    day = str(date_str or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise ValueError("date_str must use YYYY-MM-DD")
    rows = fetch_memory_rows(chronological=True, include_superseded=True)
    return [
        row
        for row in rows
        if str(row.get("event_timestamp") or row.get("timestamp") or row.get("created_at") or "").startswith(day)
    ]


__all__ = ["browse_date", "search_memory", "write_interaction"]
