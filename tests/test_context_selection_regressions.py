"""Regression cases for evidence selection and bounded memory context."""
from __future__ import annotations

from pathlib import Path

import pytest

from mase.fact_sheet import build_long_context_fact_sheet
from mase.fact_sheet_common import _parse_metadata, extract_focused_window
from mase.fact_sheet_long_memory import build_long_memory_full_fact_sheet
from mase.memory_service import MemoryService


@pytest.fixture(autouse=True)
def clean_context_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MASE_LOCAL_ONLY", "MASE_LME_LOCAL_ONLY", "MASE_CONTEXT_TOKEN_BUDGET"):
        monkeypatch.delenv(name, raising=False)


def _no_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mase.fact_sheet_long_memory._build_long_memory_evidence_scan", lambda *a, **k: [])


def test_timeline_filters_thread_before_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MASE_DB_PATH", str(tmp_path / "timeline.sqlite3"))
    service = MemoryService()
    scope = {"tenant_id": "alpha", "workspace_id": "project"}
    for index in range(6):
        service.remember_event("noise", "user", f"noise {index}", scope_filters=scope)
    service.remember_event("target", "user", "first target fact", scope_filters=scope)
    service.remember_event("target", "user", "second target fact", scope_filters=scope)
    rows = service.recall_timeline(thread_id="target", limit=2, scope_filters=scope)
    assert [row["content"] for row in rows] == ["first target fact", "second target fact"]


@pytest.mark.parametrize("method", ["recall_timeline", "recall_thread_tail"])
def test_timeline_negative_limit_cannot_expand_to_unbounded_scan(method: str) -> None:
    with pytest.raises(ValueError, match="limit"):
        getattr(MemoryService(), method)(thread_id="target", limit=-1)


def test_focused_windows_do_not_let_one_repeated_term_hide_other_evidence() -> None:
    text = ("budget irrelevant filler. " * 100) + "The invoice belongs to Meridian."
    result = extract_focused_window(text, ["budget", "invoice"], radius=45, max_windows=2)
    assert "invoice belongs to Meridian" in result
    assert "budget" in result


def test_focused_window_keeps_the_complete_matched_term() -> None:
    term = "antidisestablishmentarianism"
    result = extract_focused_window(f"before {term} after", [term], radius=3, max_windows=1)
    assert term in result


def test_focused_window_uses_original_unicode_offsets() -> None:
    text = ("İ" * 30) + " invoice=8472."
    result = extract_focused_window(text, ["invoice"], radius=10, max_windows=1)
    assert "invoice=8472" in result


@pytest.mark.parametrize("raw", ["[]", "null", '"text"', "42"])
def test_metadata_json_must_be_an_object(raw: str) -> None:
    assert _parse_metadata({"metadata": raw}) == {}


def test_long_memory_context_preserves_user_statement_with_assistant_acknowledgement() -> None:
    class Terms:
        @staticmethod
        def _extract_terms(*args, **kwargs):
            return ["city"]

    sheet = build_long_context_fact_sheet(
        "What is my city?",
        [{"content": "User: My city is Hobart.\nAssistant: Noted.", "id": 8}],
        Terms(),
        multidoc=False,
        long_memory=True,
    )
    assert "My city is Hobart" in sheet
    assert "Assistant: Noted." in sheet


def test_long_memory_budget_includes_header_and_evidence_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "mase.fact_sheet_long_memory._build_long_memory_evidence_scan",
        lambda *a, **k: ["Question-focused evidence scan:", "[E1] row=1 | " + ("oversized " * 100)],
    )
    sheet = build_long_memory_full_fact_sheet(
        "What is the delivery code?",
        [{"id": 1, "content": "delivery code is 821."}],
        priority_ids={1},
        char_budget=430,
    )
    assert len(sheet) <= 430
    assert "delivery code is 821." in sheet


def test_oversized_record_does_not_starve_later_short_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_scan(monkeypatch)
    rows = [
        {"id": 1, "content": "large " * 100},
        {"id": 2, "content": "SMALL_REQUIRED_FACT=912."},
    ]
    sheet = build_long_memory_full_fact_sheet(
        "Recall stored evidence", rows, priority_ids={1, 2}, char_budget=390
    )
    assert len(sheet) <= 390
    assert "SMALL_REQUIRED_FACT=912." in sheet


@pytest.mark.parametrize(
    ("question", "needle", "filler"),
    [
        ("What is the renewal passphrase?", "The renewal passphrase is cobalt-orchid.", "background note "),
        ("续费口令是什么？", "续费口令是蓝色海棠。", "这是一段无关的日常聊天。"),
    ],
)
def test_long_record_retains_query_evidence_beyond_initial_slice(
    question: str, needle: str, filler: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_scan(monkeypatch)
    row = {"id": 91, "content": filler * 400 + needle, "metadata": {"session_id": "full-session-identifier-91"}}
    sheet = build_long_memory_full_fact_sheet(
        question, [row], priority_ids={91}, char_budget=5000
    )
    assert needle in sheet
    assert "row=91" in sheet
    assert "full-session-identifier-91" in sheet


def test_priority_rank_survives_chronological_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_scan(monkeypatch)
    rows = [
        {"id": 1, "content": "LOW_RELEVANCE " + "x" * 180},
        {"id": 2, "content": "HIGH_RELEVANCE " + "y" * 180},
    ]
    sheet = build_long_memory_full_fact_sheet(
        "Recall the matching record",
        rows,
        priority_ids={1, 2},
        priority_order=[2, 1],
        max_priority=1,
        max_session_halo_per_session=0,
        char_budget=550,
    )
    assert "HIGH_RELEVANCE" in sheet
    assert "LOW_RELEVANCE" not in sheet


def test_token_budget_uses_final_serialized_text_and_reports_omissions(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_scan(monkeypatch)
    diagnostics: dict = {}
    rows = [
        {"id": i, "content": f"项目{i}：交付日期为十月二十日。", "metadata": {"session_id": f"session-{i}"}}
        for i in range(1, 20)
    ]
    counter = lambda text: len(text.encode("utf-8"))
    sheet = build_long_memory_full_fact_sheet(
        "项目交付日期是什么？",
        rows,
        priority_ids={1, 2},
        char_budget=5000,
        max_tokens=380,
        token_counter=counter,
        diagnostics=diagnostics,
    )
    assert counter(sheet) <= 380
    assert diagnostics["used_tokens"] == counter(sheet)
    assert diagnostics["omitted"]
    assert diagnostics["selected_keys"]
    assert diagnostics["token_count_method"] == "provided_counter"


@pytest.mark.parametrize("budget", [0, 1, 20])
def test_tiny_character_budget_never_returns_an_oversized_header(
    budget: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_scan(monkeypatch)
    sheet = build_long_memory_full_fact_sheet("Recall my project", [{"id": 1, "content": "project A"}], char_budget=budget)
    assert len(sheet) <= budget
