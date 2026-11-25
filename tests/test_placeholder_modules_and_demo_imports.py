from __future__ import annotations

import importlib
import sys
import types
from typing import Any

import pytest

from benchmarks.benchmark_cases import REPRESENTATIVE_BATTLEFIELDS
from mase_tools.core import extract_question_scope_filters
from mase_tools.math import calculate
from mase_tools.memory import browse_date, search_memory, write_interaction


def test_compatibility_tool_modules_execute_real_behaviour(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MASE_DB_PATH", str(tmp_path / "compat.sqlite3"))

    assert calculate("1 + 2 * 3") == {"result": 7}
    with pytest.raises(ValueError, match="unsupported"):
        calculate("__import__('os').getcwd()")

    scope = extract_question_scope_filters("budget last week")
    assert scope["query"] == "budget last week"
    assert scope.get("date_hint") or scope.get("date_range")

    assert write_interaction("Juniper-7 is the deployment relay") is not None
    hits = search_memory("Juniper-7", limit=3)
    assert any("Juniper-7" in str(item.get("content")) for item in hits)
    assert browse_date(str(hits[0]["created_at"])[:10])
    assert {case["id"] for case in REPRESENTATIVE_BATTLEFIELDS} >= {
        "memory-updated-port",
        "math-word-problem",
    }


def test_memory_test_db_demo_import_runs_against_fake_db_core(monkeypatch) -> None:
    fake_db = types.ModuleType("db_core")
    events: list[dict[str, Any]] = []
    facts: dict[str, dict[str, str]] = {}

    def add_event_log(thread_id: str, role: str, content: str) -> None:
        events.append({"thread_id": thread_id, "role": role, "content": content})

    def search_event_log(terms: list[str]) -> list[dict[str, Any]]:
        return [
            {"score": -index, "content": event["content"]}
            for index, event in enumerate(events, start=1)
            if any(term in event["content"] for term in terms)
        ]

    def upsert_entity_fact(category: str, entity_key: str, entity_value: str) -> None:
        facts.setdefault(category, {})[entity_key] = entity_value

    def get_entity_facts(category: str) -> list[dict[str, str]]:
        return [
            {
                "entity_key": key,
                "entity_value": value,
                "updated_at": "2023-01-01T00:00:00",
            }
            for key, value in facts.get(category, {}).items()
        ]

    fake_db.add_event_log = add_event_log
    fake_db.search_event_log = search_event_log
    fake_db.upsert_entity_fact = upsert_entity_fact
    fake_db.get_entity_facts = get_entity_facts
    monkeypatch.setitem(sys.modules, "db_core", fake_db)
    sys.modules.pop("mase_tools.memory.test_db", None)

    importlib.import_module("mase_tools.memory.test_db")

    assert len(events) == 3
    assert facts["finance_budget"]["project_budget"] == "$1000"
