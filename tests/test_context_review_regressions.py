"""Regressions found by independent review of final context assembly."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from mase.context_budget import ContextBlock, pack_context_blocks
from mase.fact_sheet_long_memory import build_long_memory_full_fact_sheet
from mase.hybrid_recall import HybridReranker, _detect_temporal_window


@pytest.mark.parametrize("token_budget", [None, 10])
def test_oversized_representation_does_not_block_shorter_same_source(token_budget):
    pack = pack_context_blocks(
        [ContextBlock("source:1", "x" * 100), ContextBlock("source:1", "ok")],
        max_chars=10 if token_budget is None else 1000,
        max_tokens=token_budget,
        token_counter=len,
    )
    assert pack.text == "ok"
    assert pack.selected_keys == ("source:1",)


@pytest.mark.parametrize("needle_position", ["middle", "tail"])
def test_nonliteral_priority_recall_keeps_evidence_when_whole_row_fits(monkeypatch, needle_position):
    monkeypatch.setattr("mase.fact_sheet_long_memory._build_long_memory_evidence_scan", lambda *a: [])
    needle = "The supplier is not verified."
    content = (
        "Background. " * 150 + needle + " Background. " * 300
        if needle_position == "middle" else "Background. " * 450 + needle
    )
    sheet = build_long_memory_full_fact_sheet(
        "Use the indirectly related record",
        [{"id": 1, "content": content}],
        priority_ids={1}, priority_order=[1], char_budget=10_000,
    )
    assert needle in sheet
    assert content.strip() in sheet


def test_nonliteral_priority_fallback_keeps_middle_and_tail(monkeypatch):
    monkeypatch.setattr("mase.fact_sheet_long_memory._build_long_memory_evidence_scan", lambda *a: [])
    content = "Background. " * 150 + "UNVERIFIED_MIDDLE." + " Background. " * 1000 + "TAIL_912."
    diagnostics = {}
    sheet = build_long_memory_full_fact_sheet(
        "Use the indirectly related record", [{"id": 1, "content": content}],
        priority_ids={1}, char_budget=4000, diagnostics=diagnostics,
    )
    assert "UNVERIFIED_MIDDLE." in sheet and "TAIL_912." in sheet
    assert "row:1" in diagnostics["excerpted_keys"]


@pytest.mark.parametrize("ledger", [
    "Direct lookup ledger:", "Structured schedule ledger:",
    "List lookup ledger:", "Update ledger:", "Aggregate ledger:",
])
def test_same_row_id_without_visible_support_cannot_keep_derived_answer(monkeypatch, ledger):
    monkeypatch.setattr(
        "mase.fact_sheet_long_memory._build_long_memory_evidence_scan",
        lambda *a: [
            "Question-focused evidence scan:", ledger,
            "- deterministic_answer=VALUE_FROM_HIDDEN_TAIL",
            "[E1] row=1 | unrelated visible excerpt.",
        ],
    )
    sheet = build_long_memory_full_fact_sheet(
        "Recall the evidence",
        [{"id": 1, "content": "unrelated visible excerpt. " * 300 + "VALUE_FROM_HIDDEN_TAIL"}],
        char_budget=650,
    )
    assert "unrelated visible excerpt." in sheet
    assert "deterministic_answer" not in sheet


@pytest.mark.parametrize("query", ["Where is Chicago?", "What happened in the agora?"])
def test_words_containing_time_cues_do_not_enable_temporal_ranking(query):
    assert _detect_temporal_window(query) == (None, None)


@pytest.mark.parametrize("query", ["What is planned tonight?", "今晚有什么安排？"])
def test_tonight_selects_evening_in_query_timezone(query):
    now = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    candidates = [
        {"id": "yesterday", "content": "arrangement", "timestamp": "2026-10-15T20:00:00Z"},
        {"id": "afternoon", "content": "arrangement", "timestamp": "2026-10-16T15:00:00Z"},
        {"id": "tonight", "content": "arrangement", "timestamp": "2026-10-16T20:00:00Z"},
    ]
    ranked = HybridReranker(alpha=0, beta=0, gamma=1).rerank(query, candidates, query_time=now)
    assert ranked[0]["id"] == "tonight"
    scores = {row["id"]: row["hybrid_components"]["temporal"] for row in ranked}
    assert scores == {"tonight": 1.0, "yesterday": 0.0, "afternoon": 0.0}


@pytest.mark.parametrize("length", [2401, 2501, 3399, 3400, 3401, 3403])
def test_nonliteral_excerpt_fits_when_full_row_just_exceeds_budget(monkeypatch, length):
    monkeypatch.setattr("mase.fact_sheet_long_memory._build_long_memory_evidence_scan", lambda *a: [])
    rows = [{"id": 1, "content": "x" * length}]
    full = build_long_memory_full_fact_sheet("Recall a semantic association", rows, char_budget=10_000)
    diagnostics = {}
    budget = len(full) - 1
    sheet = build_long_memory_full_fact_sheet(
        "Recall a semantic association", rows, priority_ids={1}, char_budget=budget,
        diagnostics=diagnostics,
    )
    assert "row:1" in diagnostics["selected_keys"]
    assert "row:1" in diagnostics["excerpted_keys"]
    assert len(sheet) <= budget
    assert "…" in sheet


def test_sparse_punctuation_does_not_erase_prefix_and_tail_evidence(monkeypatch):
    monkeypatch.setattr("mase.fact_sheet_long_memory._build_long_memory_evidence_scan", lambda *a: [])
    content = "Intro." + "x" * 1795 + "PREFIX_EVIDENCE" + "x" * 5000 + "TAIL_EVIDENCE" + "x" * 800 + ". end"
    diagnostics = {}
    sheet = build_long_memory_full_fact_sheet(
        "Recall a semantic association", [{"id": 1, "content": content}],
        priority_ids={1}, char_budget=4000, diagnostics=diagnostics,
    )
    assert "PREFIX_EVIDENCE" in sheet
    assert "TAIL_EVIDENCE" in sheet
    assert diagnostics["excerpted_keys"] == ["row:1"]
    assert len(sheet) <= 4000
