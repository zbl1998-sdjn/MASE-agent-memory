"""Meaning-preservation and source-only generation contract; no model or DB calls."""
from __future__ import annotations

import pytest

from mase.answer_normalization import extract_answer
from mase.engine_execution import EngineExecutionMixin
from mase.source_grounded_generation import (
    extract_source_only_answer,
    long_memory_source_only_enabled,
    source_grounded_system_prompt,
)

FENCE = chr(96) * 3


@pytest.fixture(autouse=True)
def clean_flags(monkeypatch):
    for name in (
        "MASE_LONG_MEMORY_SOURCE_ONLY", "MASE_LONG_MEMORY_LEGACY_CONTEXT",
        "MASE_TASK_TYPE", "MASE_QTYPE", "MASE_LONG_MEMORY_QTYPE",
        "MASE_LME_QTYPE_ROUTING", "MASE_LME_VERIFY",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("answer", [
    "Before: Oslo. Now: Bergen - the move happened after training.",
    "Yes, the earlier plan was cancelled; the replacement is still pending.",
    "Noon is the recorded start time.",
    "First the archive opened. Therefore the later event happened in May.",
    "The mixture is 1:5, with a total volume of 300 ml.",
    "A: cedar\nB: maple\nC: birch",
    "I know the first date, but the records do not contain the second date.",
    "",
])
def test_source_extraction_preserves_meaning_and_ignores_ledger(monkeypatch, answer):
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "1")
    result = extract_answer(
        "grounded_long_memory_english", answer,
        "What were the earlier and later values, with their qualifications?",
        "Deterministic answer: an unsupported substitute\n[C1] name=another substitute",
    )
    assert result == answer


@pytest.mark.parametrize("content, expected", [
    ('{"final_answer": "Oslo - Bergen; both are required.", "reasoning": "ignored"}',
     '{"final_answer": "Oslo - Bergen; both are required.", "reasoning": "ignored"}'),
    (FENCE + 'json\n{"final_answer": "A\\nB"}\n' + FENCE, "A\nB"),
    (FENCE + "text\nfirst - second\n" + FENCE, "first - second"),
    ('{"answer": 0}', "0"),
    ('{"final_answer": false}', "false"),
    ('{"final_answer": ""}', ""),
    ('prefix {"final_answer": "do not extract embedded JSON"}', 'prefix {"final_answer": "do not extract embedded JSON"}'),
    ('{"final_answer": "unfinished', '{"final_answer": "unfinished'),
    ('["first", "second"]', '["first", "second"]'),
])
def test_only_complete_format_wrappers_are_removed(content, expected):
    assert extract_source_only_answer(content) == expected


def test_default_long_memory_and_explicit_legacy(monkeypatch):
    assert not long_memory_source_only_enabled()
    assert long_memory_source_only_enabled("grounded_long_memory_english")
    monkeypatch.setenv("MASE_TASK_TYPE", "long_memory")
    assert long_memory_source_only_enabled()
    monkeypatch.setenv("MASE_LONG_MEMORY_LEGACY_CONTEXT", "1")
    assert not long_memory_source_only_enabled("grounded_long_memory_english")
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "1")
    assert long_memory_source_only_enabled()


def test_explicit_legacy_retains_legacy_extraction(monkeypatch):
    monkeypatch.setenv("MASE_LONG_MEMORY_LEGACY_CONTEXT", "1")
    assert extract_answer(
        "grounded_long_memory_english", "model value", "What was recorded?",
        "- Deterministic answer: legacy value",
    ) == "legacy value"


class FakeModel:
    def __init__(self, outputs):
        self.outputs = iter(outputs)
        self.calls = []

    def chat(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return {"message": {"content": next(self.outputs)}}

    def get_agent_config(self, _role):
        return {"routing": {}}


def reader(monkeypatch, outputs):
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "1")
    monkeypatch.setattr(
        "mase.engine_execution.select_executor_mode",
        lambda *_: "grounded_long_memory_english",
    )
    instance = EngineExecutionMixin()
    instance.model_interface = FakeModel(outputs)
    return instance


def test_default_single_call_uses_clean_prompt_and_no_legacy_workspace(monkeypatch):
    instance = reader(monkeypatch, ["Old A - current B."])
    answer = instance.call_executor(
        "Where was I before and where am I now?",
        "[row=1] User: old A.\n[row=2] User: current B.",
        instruction_package="FORBIDDEN_DERIVED_ANSWER",
    )
    assert answer == "Old A - current B."
    assert len(instance.model_interface.calls) == 1
    _, kwargs = instance.model_interface.calls[0]
    assert kwargs["override_system_prompt"] == source_grounded_system_prompt("en")
    assert "FORBIDDEN_DERIVED_ANSWER" not in kwargs["messages"][0]["content"]
    assert "current B" in kwargs["messages"][0]["content"]


@pytest.mark.parametrize("collaboration", ["verify", "split"])
def test_explicit_revision_preserves_complete_answer(monkeypatch, collaboration):
    instance = reader(monkeypatch, ["Old A", '{"final_answer":"Old A - current B."}'])
    monkeypatch.setattr("mase.engine_execution.verify_mode_for_question", lambda *_: "grounded_verify_english_reasoning")
    monkeypatch.setattr("mase.engine_execution.generalizer_mode_for_question", lambda *_: "grounded_long_memory_aggregate_generalizer_local_english")
    answer = instance.call_executor(
        "Where was I before and where am I now?", "[row=1] User: old A - current B.",
        collaboration_mode=collaboration, instruction_package="FORBIDDEN_DERIVED_ANSWER",
    )
    assert answer == "Old A - current B."
    assert len(instance.model_interface.calls) == 2
    _, final_kwargs = instance.model_interface.calls[-1]
    assert "candidate answer" in final_kwargs["override_system_prompt"]
    assert "FORBIDDEN_DERIVED_ANSWER" not in final_kwargs["messages"][0]["content"]


def test_generic_prompt_independent_of_question_type(monkeypatch):
    expected = source_grounded_system_prompt("en")
    for label in ("knowledge-update", "single-session-assistant", "temporal-reasoning"):
        monkeypatch.setenv("MASE_QTYPE", label)
        assert source_grounded_system_prompt("en") == expected
    assert "QUESTION_DATE" in expected
    assert "assistant turn" in expected
    assert "latest applicable explicit" in expected
    assert "完整" in source_grounded_system_prompt("zh")


@pytest.mark.parametrize("payload", [
    {"answer": "3", "qualification": "Partial count; the total is unknown."},
    {"final_answer": "old value", "answer": "different value"},
    {"answer": "0", "complete": False},
    {"final_answer": "A", "required_second_part": "B"},
])
def test_json_with_qualifications_or_multiple_answer_fields_is_preserved(payload):
    import json
    content = json.dumps(payload)
    assert extract_source_only_answer(content) == content
