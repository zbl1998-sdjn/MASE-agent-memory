"""R4 inflection and session-clock regressions on invented source records."""
from datetime import datetime, timedelta, timezone
from itertools import product

import pytest

import mase.source_memory_context as m


def row(index, text, date="2024-01-01"):
    return {"id": index, "content": text, "metadata": {"session_id": str(index), "timestamp": date}}


@pytest.mark.parametrize("forms", [
    ("donate", "donated", "donating", "donates"),
    ("move", "moved", "moving", "moves"),
    ("visit", "visited", "visiting", "visits"),
    ("study", "studies", "studied"),
    ("dress", "dresses"),
    ("box", "boxes"),
    ("stop", "stopped", "stopping"),
    ("run", "running", "runs"),
    ("make", "makes", "making"),
])
def test_inflections_share_query_and_document_terms(forms):
    for query, document in product(forms, repeat=2):
        assert m._term(query) == m._term(document)
        assert m._query_terms(query) == tuple(term for term, _, _ in m._tokens(document))


@pytest.mark.parametrize("left,right", [("bus", "bu"), ("news", "new"), ("process", "proces"), ("this", "thi"),
                                       ("plane", "plan"), ("hope", "hop"), ("rate", "rat")])
def test_unrelated_words_do_not_collapse(left, right):
    assert m._term(left) != m._term(right)


@pytest.mark.parametrize("text,expected", [
    ("CAFÉ", [("café", 0, 4)]),
    ("Straße Straßes Großing", [("strasse", 0, 6), ("strasse", 7, 14), ("gros", 15, 22)]),
    ("学生学习", [("学生", 0, 2), ("生学", 1, 3), ("学习", 2, 4)]),
    ("first 21st", [("1", 0, 5), ("21", 6, 10)]),
    ("Alex's Alex’s", [("alex", 0, 6), ("alex", 7, 13)]),
])
def test_unicode_ordinals_and_possessive_offsets_stay_unchanged(text, expected):
    assert list(m._tokens(text)) == expected


def test_past_tense_donation_is_recalled():
    rows = [row(1, "User: I donated 37 credits."), row(2, "User: I might donate later."),
            row(3, "User: unrelated background. " * 100)]
    assert "37" in m.build_source_memory_context("How much did I donate?", rows, char_budget=650)


@pytest.mark.parametrize("text,expected", [
    ("2023/05/20 (Sat) 02:21", "2023-05-20T02:21:00+00:00"),
    ("2023/05/20 (Wrong weekday) 02:21:34", "2023-05-20T02:21:34+00:00"),
    ("2023/05/20 (Sat) 02:21Z", "2023-05-20T02:21:00+00:00"),
    ("2023/05/20 (Sat) 02:21:34+10:30", "2023-05-19T15:51:34+00:00"),
    ("2023/05/20 (Sat) 02:21-0430", "2023-05-20T06:51:00+00:00"),
    ("2023/05/20 18:40 +0000", "2023-05-20T18:40:00+00:00"),
    ("2023-5-20 (Sat) 18:40", "2023-05-20T18:40:00+00:00"),
])
def test_session_date_keeps_clock_and_utc_offset(text, expected):
    assert m._date(text).isoformat() == expected


@pytest.mark.parametrize("value,expected", [
    ("2023-05-20", "2023-05-20T00:00:00+00:00"),
    ("20230520", "2023-05-20T00:00:00+00:00"),
    ("2023-W20-6", "2023-05-20T00:00:00+00:00"),
    ("2023/5/20", "2023-05-20T00:00:00+00:00"),
    ("2023-5-20", "2023-05-20T00:00:00+00:00"),
    ("2023/05/20 (Sat)", "2023-05-20T00:00:00+00:00"),
    ("noted on 2023/05/20", "2023-05-20T00:00:00+00:00"),
    ("2023-05-20T02:21:34.123456Z", "2023-05-20T02:21:34.123456+00:00"),
    ("2023-05-20 02:21", "2023-05-20T02:21:00+00:00"),
    ("2023-05-20T02:21:34+1030", "2023-05-19T15:51:34+00:00"),
    (datetime(2023, 5, 20, 2, 21), "2023-05-20T02:21:00+00:00"),
    (datetime(2023, 5, 20, 2, 21, tzinfo=timezone(timedelta(hours=-4))), "2023-05-20T06:21:00+00:00"),
])
def test_existing_iso_and_date_only_results_match_a0(value, expected):
    assert m._date(value).isoformat() == expected


@pytest.mark.parametrize("value", [None, "", "not a date", "2023/02/30", "2023/13/20",
                                     "2023/05/20 (Sat) 25:21", "2023/05/20 (Sat) 02:61",
                                     "2023/05/20 (Sat) 02:21:61", "2023/05/20 (Sat) 02:21+25:00"])
def test_invalid_dates_and_clocks_return_none(value):
    assert m._date(value) is None


@pytest.mark.parametrize("date_key", ["timestamp", "event_timestamp"])
def test_same_day_effective_times_sort_chronologically_with_original_labels(date_key):
    rows = [row(1, "User: Quartz code is NEW77."), row(2, "User: Quartz code is OLD11.")]
    for item, clock in zip(rows, ("18:40", "02:21"), strict=True):
        item["metadata"][date_key] = f"2023/05/20 (Sat) {clock}"
    sources = m._sources(rows)
    assert sources[0].effective_time > sources[1].effective_time
    text = m.build_source_memory_context("What is the quartz code?", rows)
    assert text.index("OLD11") < text.index("NEW77")
    tag = "date" if date_key == "timestamp" else "event_date"
    assert f"{tag}=2023/05/20 (Sat) 18:40" in text
    assert f"{tag}=2023/05/20 (Sat) 02:21" in text


def test_same_day_latest_update_survives():
    rows = [row(1, "User: Current quartz code is OLD11.", "2023/05/20 (Sat) 02:21"),
            row(2, "User: Current quartz code is NEW77.", "2023/05/20 (Sat) 18:40")]
    text = m.build_source_memory_context("What is the current quartz code?", rows, char_budget=300,
                                       max_session_halo_per_session=0)
    assert "NEW77" in text
    assert "OLD11" not in text


@pytest.mark.parametrize("word", ["earliest", "first"])
def test_same_day_earliest_update_survives(word):
    rows = [row(1, "User: Current quartz code is NEW77.", "2023/05/20 (Sat) 18:40"),
            row(2, "User: Current quartz code is OLD11.", "2023/05/20 (Sat) 02:21")]
    text = m.build_source_memory_context(f"What was the {word} quartz code?", rows, char_budget=300,
                                       max_session_halo_per_session=0)
    assert "OLD11" in text
    assert "NEW77" not in text


@pytest.mark.parametrize("word,favored", [("current", 2), ("earliest", 1), ("first", 1)])
def test_same_day_temporal_weights_use_clock(word, favored):
    rows = [row(1, "User: Quartz code is OLD11.", "2023/05/20 (Sat) 02:21"),
            row(2, "User: Quartz code is NEW77.", "2023/05/20 (Sat) 18:40"),
            row(3, "User: unrelated background. " * 100)]
    diagnostics = {}
    m.build_source_memory_context(f"What was the {word} quartz code?", rows, char_budget=650,
                                  max_session_halo_per_session=0, diagnostics=diagnostics)
    scores = {span["row_id"]: span["score"] for span in diagnostics["selected_spans"]}
    assert scores[favored] > scores[3 - favored]
