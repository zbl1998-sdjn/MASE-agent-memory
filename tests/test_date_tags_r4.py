"""Opt-in deterministic date labels on invented records, without model calls."""
from __future__ import annotations

import hashlib

import pytest

from mase import source_memory_context as m
from mase.source_grounded_generation import source_grounded_system_prompt

FLAG = "MASE_LONG_MEMORY_DATE_TAGS"


def snapshot_rows():
    return [
        {"id": 7, "content": "User: The quartz code is Q17.",
         "metadata": {"session_id": "alpha", "timestamp": "2023/05/20 (Sat) 02:21"}},
        {"id": 9, "content": "Assistant: Yesterday was the inspection.",
         "metadata": {"session_id": "beta", "timestamp": "2024-01-02T00:30:00+02:00",
                      "event_timestamp": "2023-12-31T23:15:00Z"}, "superseded_at": "yes"},
        {"content": "A note without a date."},
    ]


def row(date):
    return {"id": 1, "content": "User: The quartz inspection was yesterday.",
            "metadata": {"session_id": "quartz", "timestamp": date}}


@pytest.mark.parametrize("flag", [None, "0", "true", "yes", " 1"])
def test_disabled_render_matches_baseline_bytes(monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv(FLAG, raising=False)
    else:
        monkeypatch.setenv(FLAG, flag)
    expected = [
        "[1] (row=7, sid=alpha, date=2023/05/20 (Sat) 02:21, role=user, span=0:29) User: The quartz code is Q17.",
        "[2] (row=9, sid=beta, date=2024-01-02T00:30:00+02:00, event_date=2023-12-31T23:15:00Z, "
        "status=superseded; historical_only, role=assistant, span=0:40) Assistant: Yesterday was the inspection.",
        "[3] (row_index=2, role=source, span=0:22) A note without a date.",
    ]
    for source, snapshot in zip(m._sources(snapshot_rows()), expected, strict=True):
        assert m._render_source(source, [(0, len(source.text))]).encode() == snapshot.encode()
    # SHA256 snapshots captured from b00cd787, including the ranked/budgeted path.
    for budget, digest in [
        (400, "24eaad652fa9e8c00fb050e975c5529e3f0afec4d478bed7fb0efd2881c9fcb8"),
        (1000, "98380ba2813697c66d87cab607fc5b19e53e0f662c871de9755385e70c6b9676"),
    ]:
        text = m.build_source_memory_context(
            "What is the current quartz code?", snapshot_rows(),
            char_budget=budget, reference_time="2024-01-03",
        )
        assert hashlib.sha256(text.encode()).hexdigest() == digest


@pytest.mark.parametrize("date,reference,labels", [
    ("2024-01-02T23:59:00Z", "2024-01-02T00:01:00Z",
     "iso=2024-01-02 23:59, weekday=Tue, days_before_question=0"),
    ("2024-01-01T23:59:00Z", "2024-01-02T00:01:00Z",
     "iso=2024-01-01 23:59, weekday=Mon, days_before_question=1"),
    ("2023-12-31", "2024-01-02",
     "iso=2023-12-31 00:00, weekday=Sun, days_before_question=2"),
    ("2024-01-03", "2024-01-02",
     "iso=2024-01-03 00:00, weekday=Wed, days_after_question=1"),
    ("2024-02-29", "2024-03-01",
     "iso=2024-02-29 00:00, weekday=Thu, days_before_question=1"),
    ("2023/05/20 (Sat) 02:21", "2023/05/21 (Sun) 00:01",
     "iso=2023-05-20 02:21, weekday=Sat, days_before_question=1"),
    ("2023/05/20 (Mon) 02:21", "2023-05-21",
     "iso=2023-05-20 02:21, weekday=Sat, days_before_question=1"),
    ("2024-01-02T00:30:00+02:00", "2024-01-02T23:30:00-02:00",
     "iso=2024-01-01 22:30, weekday=Mon, days_before_question=2"),
])
def test_enabled_calendar_date_labels(monkeypatch, date, reference, labels):
    monkeypatch.setenv(FLAG, "1")
    text = m.build_source_memory_context(
        "When was the quartz inspection?", [row(date)], reference_time=reference,
    )
    assert f"date={date}, {labels}, role=user" in text
    assert text.endswith(row(date)["content"])


def test_labels_follow_effective_event_time_and_keep_recorded_date(monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    source = row("2024-01-05")
    source["metadata"]["event_timestamp"] = "2023-12-31T23:15:00Z"
    text = m.build_source_memory_context("When was the inspection?", [source], reference_time="2024-01-02")
    assert ("date=2024-01-05, iso=2023-12-31 23:15, weekday=Sun, days_before_question=2, "
            "event_date=2023-12-31T23:15:00Z") in text


@pytest.mark.parametrize("date,reference", [
    ("not a date", "2024-01-02"), ("2024-02-30", "2024-03-01"),
    ("2023/05/20 (Sat) 25:21", "2024-01-02"), ("", "2024-01-02"),
    ("2024-01-01", None), ("2024-01-01", "unknown"), ("2024-01-01", "2024-02-30"),
])
def test_missing_or_invalid_dates_leave_output_unchanged(monkeypatch, date, reference):
    monkeypatch.delenv(FLAG, raising=False)
    baseline = m.build_source_memory_context("When was the inspection?", [row(date)], reference_time=reference)
    monkeypatch.setenv(FLAG, "1")
    text = m.build_source_memory_context("When was the inspection?", [row(date)], reference_time=reference)
    assert text == baseline
    assert all(tag not in text for tag in ("iso=", "weekday=", "days_before_question=", "days_after_question="))


@pytest.mark.parametrize("budget", [0, 1, 180, 300, 500, 900, 3000])
def test_date_labels_count_toward_final_budget(monkeypatch, budget):
    monkeypatch.setenv(FLAG, "1")
    rows = [
        {**row("2024-01-01"), "id": i, "content": "User: The quartz inspection was yesterday. " * 40}
        for i in range(4)
    ]
    diag = {}
    counted = []

    def counter(text):
        counted.append(text)
        return len(text.encode())

    text = m.build_source_memory_context(
        "When was the quartz inspection?", rows, char_budget=budget,
        reference_time="2024-01-02", leading_context="Context prefix.\n", diagnostics=diag,
        max_tokens=budget, token_counter=counter,
    )
    assert len(text) <= budget and len(text.encode()) <= budget
    assert diag["used_chars"] == len(text)
    assert diag["used_tokens"] == len(text.encode())
    if text:
        assert text in counted
    else:
        # The existing packer does not call a tokenizer for an omitted prefix.
        assert counted == []
    if "[1]" in text or "[2]" in text or "[3]" in text or "[4]" in text:
        assert text.count("iso=") == text.count("span=")
        assert "days_before_question=1" in text


@pytest.mark.parametrize("language,revision,digest", [
    ("en", False, "53d6c0acb6c2aa16bf7bd537afdb79223ffc580d708cc79dface5b94ab33cda6"),
    ("en", True, "50c1bb76ade3bd1786fe0cf24b45a6df6ff4d8636fd1b0cc1258cc5d1dba9ee7"),
    ("zh", False, "c9e67df5e551de94ce162a1b57e2535428e8bca35b747447962b3813d7c0bdad"),
    ("zh", True, "ff4684854cf062b9c9cb69441986514e0ec3b3868edc40b7e0c64a5fa7fe6e85"),
])
def test_prompt_flag_preserves_baseline_and_appends_policy(monkeypatch, language, revision, digest):
    monkeypatch.delenv(FLAG, raising=False)
    baseline = source_grounded_system_prompt(language, revision=revision)
    assert hashlib.sha256(baseline.encode()).hexdigest() == digest
    for flag in ("0", "true", "yes", " 1"):
        monkeypatch.setenv(FLAG, flag)
        assert source_grounded_system_prompt(language, revision=revision) == baseline
    monkeypatch.setenv(FLAG, "1")
    enabled = source_grounded_system_prompt(language, revision=revision)
    assert enabled.startswith(baseline)
    addition = enabled[len(baseline):]
    assert "days_before_question" in addition and "days_after_question" in addition
    if language == "en":
        assert all(term in addition for term in ("calendar", "subtract", "session", "yesterday", "explicit dates"))
        assert len([part for part in addition.split(".") if part.strip()]) <= 3
    else:
        assert all(term in addition for term in ("日历日", "减法", "会话", "昨天", "显式日期"))
        assert len([part for part in addition.split("。") if part.strip()]) <= 3
