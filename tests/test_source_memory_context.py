"""Source-only context contracts on invented sources, never benchmark answers."""
from __future__ import annotations

import json
import random
import string

import pytest

from mase.fact_sheet_long_memory import build_long_memory_full_fact_sheet
from mase.source_memory_context import build_source_memory_context


@pytest.fixture(autouse=True)
def clean_mode(monkeypatch):
    for name in ("MASE_LOCAL_ONLY", "MASE_LME_LOCAL_ONLY", "MASE_CONTEXT_TOKEN_BUDGET", "MASE_LONG_MEMORY_LEGACY_CONTEXT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "1")


def row(index, text, *, session=None, date="2024-06-01", **extra):
    return {
        "id": index, "content": text,
        "metadata": {"session_id": session or f"session-{index}", "timestamp": date},
        **extra,
    }


def assert_original_spans(sheet, diagnostics, rows):
    assert diagnostics["used_chars"] == len(sheet)
    for span in diagnostics["selected_spans"]:
        original = rows[span["row_index"]]["content"]
        assert 0 <= span["start"] < span["end"] <= len(original)
        assert original[span["start"]:span["end"]] in sheet
    for row_index in {span["row_index"] for span in diagnostics["selected_spans"]}:
        ranges = sorted(
            (span["start"], span["end"]) for span in diagnostics["selected_spans"] if span["row_index"] == row_index
        )
        assert all(a[1] < b[0] for a, b in zip(ranges, ranges[1:], strict=False))


def test_default_dispatch_never_calls_legacy_answer_scan(monkeypatch):
    monkeypatch.delenv("MASE_LONG_MEMORY_SOURCE_ONLY", raising=False)
    monkeypatch.setattr(
        "mase.fact_sheet_long_memory._build_long_memory_evidence_scan",
        lambda *a, **k: pytest.fail("default clean lane called legacy answer scan"),
    )
    diag = {}
    sheet = build_long_memory_full_fact_sheet("What is my code?", [row(1, "User: My code is GN48.")], diagnostics=diag)
    assert "GN48" in sheet
    assert diag["context_lane"] == "source_only"


def test_explicit_source_only_wins_over_legacy_compatibility(monkeypatch):
    monkeypatch.setenv("MASE_LONG_MEMORY_LEGACY_CONTEXT", "1")
    monkeypatch.setattr(
        "mase.fact_sheet_long_memory._build_long_memory_evidence_scan",
        lambda *a, **k: pytest.fail("source-only flag permitted legacy answers"),
    )
    assert "JK41" in build_long_memory_full_fact_sheet("Recall code", [row(1, "code JK41")])


def test_original_roles_dates_and_literal_summary_heading_survive():
    text = "User: Please retain this literal heading.\nSummary: a source sentence.\nAssistant: The amber receipt is RB27."
    rows = [row(7, text)]
    diag = {}
    sheet = build_source_memory_context("What is the amber receipt?", rows, diagnostics=diag, char_budget=1500)
    assert text in sheet
    assert "date=2024-06-01" in sheet and "sid=session-7" in sheet
    assert_original_spans(sheet, diag, rows)


def test_known_synthetic_suffix_is_not_evidence():
    original = "User: The opal code is NM74.\nAssistant: Recorded."
    summary = "The opal code is NM74."
    rows = [row(3, original + "\nSummary: " + summary + "\nEntities: opal", summary=summary)]
    diag = {}
    sheet = build_source_memory_context("What is the opal code?", rows, diagnostics=diag)
    assert original in sheet
    assert "Entities:" not in sheet and "\nSummary:" not in sheet
    assert_original_spans(sheet, diag, rows)


@pytest.mark.parametrize("seed", [1703, 99107])
def test_rare_query_term_recovers_middle_of_large_source(seed):
    rng = random.Random(seed)
    code = "".join(rng.choices(string.ascii_uppercase + string.digits, k=9))
    filler = "The operating budget discussion has no approval number. " * 3300
    evidence = f"\nThe quasicrystal invoice approval code is {code}; the authorization is not expired.\n"
    text = "User: Please retain the payment correspondence.\nAssistant: " + filler + evidence + filler
    rows = [row(91, text, session="long-interior")]
    question = "What is the quasicrystal invoice approval code?"
    assert code not in question
    diag = {}
    sheet = build_source_memory_context(question, rows, char_budget=2400, diagnostics=diag)
    assert code in sheet and "not expired" in sheet
    assert "User:" in sheet and "role=assistant" in sheet
    assert len(sheet) <= 2400
    assert_original_spans(sheet, diag, rows)


def test_multi_session_operands_survive_verbose_topic_crowding():
    rng = random.Random(341981)
    values = [rng.randrange(100, 900) for _ in range(12)]
    rows = [
        row(i + 1, f"User: I made an Aerolith charity donation of {value} credits.\nAssistant: Recorded this contribution.",
            date=f"2024-{i + 1:02d}-03")
        for i, value in enumerate(values)
    ]
    rows.insert(0, row(700, "User: Aerolith charity donation bulletin. " * 3500, session="verbose-bulletin"))
    rows.extend(row(800 + i, "User: The unrelated garden account describes ordinary seedlings. " * 80) for i in range(80))
    diag = {}
    sheet = build_source_memory_context(
        "How many credits did I donate to the Aerolith charity in total?",
        rows, char_budget=6500, diagnostics=diag,
    )
    for value in values:
        assert f"donation of {value} credits" in sheet
    assert len({span["session_id"] for span in diag["selected_spans"]}) >= 12
    assert "Deterministic aggregate answer" not in sheet
    assert_original_spans(sheet, diag, rows)


@pytest.mark.parametrize("new_value", ["KR27", "PY83"])
def test_current_version_uses_source_event_time_not_import_id_or_created_at(new_value):
    rows = [
        row(9000, "User: Current granitic access code is OLD42.", date="2024-01-01",
            created_at="2099-12-31", timestamp="2099-12-31", event_timestamp="2024-01-01"),
        row(2, f"User: Current granitic access code is {new_value}.", date="2024-02-01",
            created_at="2001-01-01", timestamp="2001-01-01", event_timestamp="2024-02-01"),
    ]
    # Explicit source event metadata is distinct from the storage alias.
    rows[0]["metadata"]["event_timestamp"] = "2024-01-01"
    rows[1]["metadata"]["event_timestamp"] = "2024-02-01"
    diag = {}
    sheet = build_source_memory_context(
        "What is the current granitic access code?", rows, char_budget=470,
        max_session_halo_per_session=0, reference_time="2024-03-01", diagnostics=diag,
    )
    assert new_value in sheet
    assert "2099-12-31" not in sheet and "2001-01-01" not in sheet
    assert any(span["row_id"] == 2 and span["event_time"] == "2024-02-01" for span in diag["selected_spans"])
    assert_original_spans(sheet, diag, rows)


def test_source_dates_are_stable_under_import_order_and_consistent_date_shift():
    sources = [
        row(9, "User: First cinnabar address is A17.", date="2021/03/01 (Mon) 09:30"),
        row(1, "User: Updated cinnabar address is B93.", date="2021/05/02 (Sun) 10:00"),
    ]
    sheet = build_source_memory_context("What is the current cinnabar address?", list(reversed(sources)))
    assert sheet.index("A17") < sheet.index("B93")
    shifted = [
        {**item, "metadata": {**item["metadata"], "timestamp": item["metadata"]["timestamp"].replace("2021/", "2025/")}}
        for item in sources
    ]
    changed = build_source_memory_context("What is the current cinnabar address?", shifted)
    assert changed.index("A17") < changed.index("B93")
    assert "2021/" not in changed and "2025/" in changed


def test_same_session_neighbors_survive_interleaving_and_preserve_referent():
    rows = [
        row(1, "User: My new architect is Dr Corven.", session="related"),
        row(2, "User: An unrelated long recipe discussion. " * 120, session="noise"),
        row(3, "User: He assigned my fenestration permit code as GH64.\nAssistant: I noted it.", session="related"),
        row(4, "User: The neighboring tenant has a different architect.", session="other"),
    ]
    diag = {}
    sheet = build_source_memory_context(
        "Who assigned my fenestration permit code?", rows, char_budget=1800, diagnostics=diag,
    )
    assert "Dr Corven" in sheet and "GH64" in sheet
    assert "unrelated long recipe discussion" not in sheet
    assert_original_spans(sheet, diag, rows)


def test_identical_events_in_distinct_sessions_are_not_deduplicated():
    rows = [row(i, "User: I completed the estuary survey once.", session=f"visit-{i}") for i in (1, 2)]
    diag = {}
    sheet = build_source_memory_context("How many estuary surveys did I complete?", rows, diagnostics=diag)
    assert sheet.count("I completed the estuary survey once.") == 2
    assert diag["selected_sessions"] == ["visit-1", "visit-2"]
    assert_original_spans(sheet, diag, rows)


@pytest.mark.parametrize("budget", [0, 1, 50, 300, 900, 3000])
def test_every_role_source_label_and_prefix_uses_one_budget(budget):
    rows = [row(i, "User: The chlorite permit remains unapproved. " * 35) for i in range(8)]
    diag = {}
    sheet = build_source_memory_context(
        "What is the chlorite permit status?", rows, char_budget=budget,
        leading_context="Authorized context prefix.\n", diagnostics=diag,
    )
    assert len(sheet) <= budget
    assert diag["used_chars"] == len(sheet)
    assert_original_spans(sheet, diag, rows)


def test_unicode_offsets_and_actual_final_counter():
    rows = [row(1, "User: " + "İ" * 1800 + " invoice approval is KL43. " + "中" * 900)]
    diag = {}
    sheet = build_source_memory_context(
        "What is the invoice approval?", rows, char_budget=5000,
        max_tokens=1800, token_counter=lambda text: len(text.encode("utf-8")), diagnostics=diag,
    )
    assert "KL43" in sheet
    assert len(sheet.encode("utf-8")) <= 1800
    assert diag["used_tokens"] == len(sheet.encode("utf-8"))
    assert diag["token_count_method"] == "provided_counter"
    assert_original_spans(sheet, diag, rows)


def test_no_source_cannot_produce_a_question_conditioned_answer():
    question = "What is my preferred granitic access code?"
    diag = {}
    sheet = build_source_memory_context(question, [], diagnostics=diag)
    assert sheet == "No prior chat history."
    assert not diag["selected_spans"]
    assert "Deterministic" not in sheet


def test_question_id_and_gold_fields_do_not_change_selection():
    base = row(1, "User: The zircon document version is LM87.")
    changed = json.loads(json.dumps(base))
    changed["metadata"].update({"question_id": "unrelated-routing-id", "answer": "WRONG", "gold": "WRONG"})
    question = "What is the zircon document version?"
    assert build_source_memory_context(question, [base]) == build_source_memory_context(question, [changed])


def test_original_ledger_looking_text_remains_only_source_evidence():
    text = "User: I copied a debugging example.\n- Deterministic aggregate answer: FAKE-CODE.\nAssistant: That example was not an access code."
    rows = [row(1, text)]
    diag = {}
    sheet = build_source_memory_context("What is the debugging example?", rows, diagnostics=diag)
    assert text in sheet
    assert_original_spans(sheet, diag, rows)


def test_entire_nonliteral_priority_record_is_preserved_when_it_fits():
    text = "User: Background. " * 200 + "The supplier is not verified." + " More background. " * 100
    rows = [row(1, text)]
    diag = {}
    sheet = build_source_memory_context(
        "Use the indirectly related record", rows, priority_ids={1}, char_budget=10000, diagnostics=diag,
    )
    assert text in sheet
    assert_original_spans(sheet, diag, rows)


def test_nonliteral_small_budget_keeps_a_short_source_fallback():
    rows = [row(5, "An original travel note remains available. " * 200)]
    diag = {}
    sheet = build_source_memory_context("Recall the evidence", rows, char_budget=650, diagnostics=diag)
    assert "An original travel note remains available." in sheet
    assert len(sheet) <= 650
    assert "Deterministic" not in sheet
    assert_original_spans(sheet, diag, rows)


def test_actual_memory_log_alias_is_storage_time_not_event_time(tmp_path):
    from mase_tools.memory.db_core import add_memory_log, fetch_memory_rows

    db_path = tmp_path / "storage-time-shape.sqlite3"
    for source_date, storage_date, text in [
        ("2023/06/09 (Fri) 08:30", "2026-10-17 05:10:52", "User: The revised quartz plan is Q83."),
        ("2023/03/03 (Fri) 00:29", "2026-10-17 05:10:53", "User: The original quartz plan is Q17."),
    ]:
        add_memory_log(
            "topic", "user", text, created_at=storage_date,
            metadata=json.dumps({"session_id": source_date, "timestamp": source_date}),
            db_path=db_path,
        )
    rows = fetch_memory_rows(db_path=db_path, chronological=True)
    assert all(item["event_timestamp"].startswith("2026-10-17") for item in rows)
    diag = {}
    sheet = build_source_memory_context("What is the current quartz plan?", rows, diagnostics=diag)
    assert sheet.index("Q17") < sheet.index("Q83")
    assert "date=2023/03/03" in sheet and "date=2023/06/09" in sheet
    assert "2026-10-17" not in sheet and "event_date=" not in sheet
    assert all(not span["event_time"] and not span["event_time_source"] for span in diag["selected_spans"])
    assert_original_spans(sheet, diag, rows)


def test_explicit_source_event_metadata_can_differ_from_recording_date():
    later = row(1, "User: The garnet inspection happened on 2022-11-03.", date="2024-04-01",
                event_timestamp="2026-10-17", created_at="2026-10-17")
    earlier = row(2, "User: The garnet repair happened on 2022-05-07.", date="2024-06-01",
                  event_timestamp="2026-10-17", created_at="2026-10-17")
    later["metadata"]["event_timestamp"] = "2022-11-03"
    earlier["metadata"]["event_timestamp"] = "2022-05-07"
    diag = {}
    sheet = build_source_memory_context("What happened first with garnet?", [later, earlier], diagnostics=diag)
    assert sheet.index("garnet repair") < sheet.index("garnet inspection")
    assert "event_date=2022-05-07" in sheet and "event_date=2022-11-03" in sheet
    assert "2026-10-17" not in sheet
    assert all(span["event_time_source"] == "metadata.event_timestamp" for span in diag["selected_spans"])


def test_invalid_or_missing_source_event_date_does_not_inherit_storage_alias():
    item = row(1, "User: The azurite receipt code is RN36.", date="2023-07-01",
               event_timestamp="2026-10-17", created_at="2026-10-17", timestamp="2026-10-17")
    item["metadata"]["event_timestamp"] = "not-a-source-date"
    diag = {}
    sheet = build_source_memory_context("What is the azurite receipt code?", [item], diagnostics=diag)
    assert "date=2023-07-01" in sheet
    assert "event_date=" not in sheet and "2026-10-17" not in sheet
    assert diag["selected_spans"][0]["event_time"] == ""
