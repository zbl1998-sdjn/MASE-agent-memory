"""Behavioral checks for bounded, source-preserving evidence assembly."""
from __future__ import annotations

import pytest

from mase.context_budget import ContextBlock, pack_context_blocks
from mase.fact_sheet_long_memory import build_long_memory_full_fact_sheet



@pytest.fixture
def legacy_long_memory_format(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise explicitly supported legacy scan and answer-rewrite contracts."""
    monkeypatch.delenv("MASE_LONG_MEMORY_SOURCE_ONLY", raising=False)
    monkeypatch.setenv("MASE_LONG_MEMORY_LEGACY_CONTEXT", "1")


def test_evidence_is_not_cut_into_an_opposite_partial_statement() -> None:
    block = ContextBlock("source:1", "The supplier is not verified.")
    pack = pack_context_blocks([block], max_chars=20)
    assert pack.text == ""
    assert pack.selected_keys == ()
    assert pack.omitted == (("source:1", "character_budget"),)


def test_display_chronology_does_not_override_retrieval_priority() -> None:
    blocks = [
        ContextBlock("new", "New address: Hobart.", priority=0, order=2),
        ContextBlock("old", "Old address: Perth.", priority=1, order=1),
    ]
    small = pack_context_blocks(blocks, max_chars=25)
    assert small.selected_keys == ("new",)
    large = pack_context_blocks(blocks, max_chars=100)
    assert large.selected_keys == ("old", "new")
    assert large.text.startswith("Old address")


def test_one_source_returned_twice_cannot_claim_two_evidence_slots() -> None:
    blocks = [
        ContextBlock("event:12", "same evidence"),
        ContextBlock("event:12", "same evidence"),
        ContextBlock("event:13", "independent evidence"),
    ]
    pack = pack_context_blocks(blocks, max_chars=100)
    assert pack.selected_keys == ("event:12", "event:13")
    assert ("event:12", "duplicate") in pack.omitted


def test_every_header_and_separator_counts_against_the_limit() -> None:
    pack = pack_context_blocks(
        [ContextBlock("a", "123"), ContextBlock("b", "456")],
        prefix="S", separator="\n\n", max_chars=8,
    )
    assert pack.text == "S\n\n123"
    assert pack.selected_keys == ("a",)


def test_utf8_fallback_discloses_conservative_accounting() -> None:
    pack = pack_context_blocks(
        [ContextBlock("a", "供货商已经核验。"), ContextBlock("b", "第二条独立证据。")],
        max_chars=1000, max_tokens=30, prefix="证据",
    )
    assert pack.used_tokens == len(pack.text.encode("utf-8"))
    assert pack.used_tokens <= 30
    assert pack.token_count_method == "utf8_bytes_conservative"


def test_provided_counter_sees_the_final_serialization() -> None:
    def counter(text: str) -> int:
        # A tokenizer may merge across block boundaries; count the whole text.
        return len(text.replace("ab", "x"))

    pack = pack_context_blocks(
        [ContextBlock("a", "a"), ContextBlock("b", "b")],
        max_chars=10, max_tokens=1, separator="", token_counter=counter,
    )
    assert pack.text == "ab"
    assert pack.used_tokens == 1


@pytest.mark.parametrize("kwargs", [{"max_chars": -1}, {"max_chars": 10, "max_tokens": -1}])
def test_negative_budgets_are_rejected(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        pack_context_blocks([], **kwargs)


@pytest.mark.usefixtures("legacy_long_memory_format")
def test_derived_conclusion_is_removed_when_its_evidence_does_not_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MASE_LOCAL_ONLY", raising=False)
    monkeypatch.delenv("MASE_LME_LOCAL_ONLY", raising=False)
    monkeypatch.delenv("MASE_CONTEXT_TOKEN_BUDGET", raising=False)
    monkeypatch.setattr(
        "mase.fact_sheet_long_memory._build_long_memory_evidence_scan",
        lambda *a, **k: [
            "Question-focused evidence scan:",
            "Direct lookup ledger:",
            "- deterministic_answer=unsupported combined conclusion",
            "[E1] row=1 | supported first source.",
            "[E2] row=2 | " + "large source " * 200,
        ],
    )
    diagnostics: dict = {}
    sheet = build_long_memory_full_fact_sheet(
        "Recall the evidence",
        [
            {"id": 1, "content": "supported first source."},
            {"id": 2, "content": "large source " * 200},
        ],
        priority_ids={1},
        char_budget=600,
        diagnostics=diagnostics,
    )
    assert "supported first source." in sheet
    assert "deterministic_answer" not in sheet
    assert len(sheet) <= 600
    assert {"key": "scan:guidance", "reason": "incomplete_source_evidence"} in diagnostics["omitted"]
