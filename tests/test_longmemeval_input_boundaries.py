from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks import adapters, registry


@pytest.fixture(autouse=True)
def no_dataset_downloads(monkeypatch):
    attempts = []

    def denied(*args, **kwargs):
        attempts.append((args, kwargs))
        raise AssertionError("This unit test must not invoke a dataset backend")

    monkeypatch.setattr(registry, "load_dataset", denied)
    monkeypatch.setattr(registry, "hf_hub_download", denied)
    yield
    assert attempts == []


def test_complete_haystack_wins_over_full_and_focused_text() -> None:
    record = {
        "id": "synthetic-history-priority",
        "question": "Which setting is current?",
        "answer": "new",
        "haystack_sessions": [
            [{"role": "user", "content": "The setting was old."}, {"role": "assistant", "content": "Noted."}],
            [{"role": "user", "content": "Unrelated weather note."}, {"role": "user", "content": "The setting is now new."}],
        ],
        "haystack_session_ids": ["opaque-a", "opaque-b"],
        "haystack_dates": ["2025/01/02", "2025/04/03"],
        "full_input": "User: Alternate full text.",
        "history": "User: Alternate history text.",
        "focused_input": "User: Answer-focused subset.",
    }
    sample = adapters.adapt_longmemeval_record(record, "longmemeval_s")

    assert [(turn.role, turn.content, turn.timestamp, turn.session_id) for turn in sample.history] == [
        ("user", "The setting was old.", "2025/01/02", "opaque-a"),
        ("assistant", "Noted.", "2025/01/02", "opaque-a"),
        ("user", "Unrelated weather note.", "2025/04/03", "opaque-b"),
        ("user", "The setting is now new.", "2025/04/03", "opaque-b"),
    ]
    assert sample.metadata["history_shape"] == "haystack_sessions"
    assert sample.metadata["history_source_field"] == "haystack_sessions"
    assert sample.metadata["history_is_focused"] is False
    assert sample.metadata["history_turn_count"] == 4
    assert adapters._detect_longmemeval_history_shape(record) == "haystack_sessions"


@pytest.mark.parametrize(
    ("record", "source"),
    [
        ({"full_input": "User: Complete text.", "history": "User: Other full text."}, "full_input"),
        ({"history": "User: Complete text."}, "history"),
        ({"full_input": " \r\n ", "history": "User: Complete text."}, "history"),
    ],
)
def test_full_text_sources_precede_focused_compatibility(record: dict[str, Any], source: str) -> None:
    record = {**record, "focused_input": "User: Selected answer clue."}
    sample = adapters.adapt_longmemeval_record(record, "longmemeval_s")

    assert [turn.content for turn in sample.history] == ["Complete text."]
    assert sample.metadata["history_shape"] == "full_input"
    assert sample.metadata["history_source_field"] == source
    assert sample.metadata["history_is_focused"] is False
    assert adapters._detect_longmemeval_history_shape(record) == "full_input"


@pytest.mark.parametrize("haystack", [None, [], [[]], ["invalid"], [[{"role": "system", "content": "ignored"}]]])
def test_unusable_haystack_reports_the_actual_fallback(haystack: Any) -> None:
    record = {"haystack_sessions": haystack, "full_input": "User: Complete text."}
    sample = adapters.adapt_longmemeval_record(record, "longmemeval_s")

    assert [turn.content for turn in sample.history] == ["Complete text."]
    assert sample.metadata["history_shape"] == "full_input"
    assert sample.metadata["history_source_field"] == "full_input"
    assert adapters._detect_longmemeval_history_shape(record) == "full_input"


def test_focused_only_input_remains_explicitly_identifiable() -> None:
    record = {"haystack_sessions": [[]], "full_input": " ", "focused_input": "User: Selected subset."}
    sample = adapters.adapt_longmemeval_record(record, "longmemeval_s")

    assert [turn.content for turn in sample.history] == ["Selected subset."]
    assert sample.metadata["history_shape"] == "focused_input"
    assert sample.metadata["history_source_field"] == "focused_input"
    assert sample.metadata["history_is_focused"] is True
    assert adapters._detect_longmemeval_history_shape(record) == "focused_input"


def test_empty_history_metadata_does_not_claim_full_or_focused_input() -> None:
    record = {"haystack_sessions": [[]], "full_input": "\n", "history": None, "focused_input": " "}
    sample = adapters.adapt_longmemeval_record(record, "longmemeval_s")

    assert sample.history == []
    assert sample.metadata["history_shape"] == "empty"
    assert sample.metadata["history_source_field"] is None
    assert sample.metadata["history_is_focused"] is False
    assert adapters._detect_longmemeval_history_shape(record) == "empty"


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ({"answer": 0, "ground_truth": "must not replace zero"}, "0"),
        ({"answer": False, "ground_truth": "must not replace false"}, "False"),
        ({"answer": "", "ground_truth": "must not replace explicit empty"}, ""),
        ({"answer": None, "ground_truth": 0}, "0"),
        ({"ground_truth": 0}, "0"),
        ({"answer": None, "ground_truth": "fallback"}, "fallback"),
        ({}, ""),
    ],
)
def test_answer_fallback_uses_none_instead_of_truthiness(record: dict[str, Any], expected: str) -> None:
    sample = adapters.adapt_longmemeval_record(record, "longmemeval_s")

    assert sample.ground_truth == expected
    assert sample.answer_keywords == ([expected] if expected else [])


@pytest.mark.parametrize("benchmark", ["longmemeval_s", "mmlu", "gpqa_diamond", "gsm8k", "humaneval", "longbench_v2", "lveval"])
def test_explicit_missing_local_path_never_switches_dataset_source(tmp_path: Path, benchmark: str) -> None:
    missing = tmp_path / "explicit-but-missing.json"

    with pytest.raises(FileNotFoundError):
        registry.load_benchmark_samples(benchmark, path=str(missing), sample_limit=1)


@pytest.mark.parametrize("suffix", [".json", ".jsonl"])
def test_existing_local_longmemeval_keeps_zero_and_complete_history(tmp_path: Path, suffix: str) -> None:
    record = {
        "question_id": "local-zero",
        "question": "How many?",
        "answer": 0,
        "haystack_sessions": [[{"role": "user", "content": "No items were bought."}]],
        "focused_input": "User: Alternative selected text.",
    }
    path = tmp_path / ("local" + suffix)
    path.write_text(json.dumps([record] if suffix == ".json" else record), encoding="utf-8")
    samples = registry.load_benchmark_samples("longmemeval_s", path=str(path), sample_limit=1)

    assert len(samples) == 1
    assert samples[0].id == "local-zero"
    assert samples[0].ground_truth == "0"
    assert samples[0].history[0].content == "No items were bought."
    assert samples[0].metadata["history_shape"] == "haystack_sessions"


def test_empty_local_dataset_stays_empty_without_remote_fallback(tmp_path: Path) -> None:
    path = tmp_path / "empty.json"
    path.write_text("[]", encoding="utf-8")

    assert registry.load_benchmark_samples("longmemeval_s", path=str(path)) == []


@pytest.mark.parametrize("path", [None, ""])
def test_no_local_path_preserves_default_hf_loader(monkeypatch, path: str | None) -> None:
    observed = {}

    def fake_hf(**kwargs):
        observed.update(kwargs)
        return []

    monkeypatch.setattr(registry, "_load_hf_samples", fake_hf)
    assert registry.load_benchmark_samples("longmemeval_s", path=path, config="custom-config", sample_limit=3) == []
    assert observed == {
        "name": "longmemeval_s",
        "path": "kellyhongg/cleaned-longmemeval-s",
        "config": "custom-config",
        "split": "train",
        "sample_limit": 3,
        "adapter": adapters.adapt_longmemeval_record,
    }


def test_local_longbench_does_not_contact_hf(tmp_path: Path) -> None:
    path = tmp_path / "local-longbench.json"
    path.write_text(json.dumps([{"_id": "local", "question": "q", "choice_A": "a", "answer": "A"}]), encoding="utf-8")

    samples = registry.load_benchmark_samples("longbench_v2", path=str(path))
    assert [sample.id for sample in samples] == ["local"]


def test_longbench_without_path_preserves_default_download_route(monkeypatch, tmp_path: Path) -> None:
    cached_path = tmp_path / "synthetic-cache.json"
    cached_path.write_text(json.dumps([{"_id": "cached", "question": "q", "choice_A": "a", "answer": "A"}]), encoding="utf-8")
    observed = []

    def fake_download(**kwargs):
        observed.append(kwargs)
        return str(cached_path)

    monkeypatch.setattr(registry, "hf_hub_download", fake_download)
    samples = registry.load_benchmark_samples("longbench_v2")
    assert [sample.id for sample in samples] == ["cached"]
    assert observed == [{"repo_id": "THUDM/LongBench-v2", "filename": "data.json", "repo_type": "dataset"}]
