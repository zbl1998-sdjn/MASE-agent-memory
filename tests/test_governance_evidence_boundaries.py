"""Boundary checks for evidence approval and timezone-aware validity."""
from __future__ import annotations

from contextlib import closing

import pytest

from mase.governance.fact_contract import FactContract, new_fact_id
from mase.governance.fact_store import approve_fact, expire_due_facts, get_fact, list_facts, propose_fact
from mase.governance.retrieval import _score, _within_validity
from mase_tools.memory.db_core import get_connection


def _contract(**changes):
    fields = dict(
        fact_id=new_fact_id(), entity_id="user:synthetic", claim_type="project_fact",
        subject="project", predicate="owner", object_value="Alice",
        confidence=0.9, observed_at="2026-07-01T00:00:00Z",
    )
    fields.update(changes)
    return FactContract(**fields)


@pytest.mark.parametrize("span", [(-1, 2), (0, 0), (5, 2)])
def test_approval_rejects_invalid_located_span(tmp_path, monkeypatch, span):
    monkeypatch.delenv("MASE_MEMORY_DIR", raising=False)
    monkeypatch.setenv("MASE_DB_PATH", str(tmp_path / "boundary.db"))
    result = propose_fact(
        _contract(), "Alice", source_type="manual_entry", source_id="synthetic",
        source_full_text="Alice", trust_level=5,
    )
    with closing(get_connection()) as conn, conn:
        conn.execute("UPDATE facts SET status='quarantined' WHERE fact_id=?", (result.fact_id,))
        conn.execute(
            "UPDATE evidence_spans SET span_start=?, span_end=? WHERE evidence_id IN "
            "(SELECT evidence_id FROM fact_evidence WHERE fact_id=?)",
            (*span, result.fact_id),
        )
    accepted, _ = approve_fact(result.fact_id, reviewer="test")
    assert accepted is False
    assert get_fact(result.fact_id)["status"] == "quarantined"


@pytest.mark.parametrize("start,end,expected", [
    ("2026-10-16T13:00:00+02:00", None, True),
    (None, "2026-10-16T13:00:00+02:00", False),
    ("2026-10-16T07:00:00-06:00", None, False),
    (None, "2026-10-16T07:00:00-06:00", True),
    ("2026-10-16 11:00:00", None, True),
    ("malformed", None, False),
])
def test_validity_compares_instants_and_rejects_malformed_boundaries(start, end, expected):
    fact = _contract(valid_from=start, valid_to=end)
    assert _within_validity(fact, "2026-10-16T12:00:00Z") is expected


@pytest.mark.parametrize("operation", ["get", "list", "expire"])
@pytest.mark.parametrize("valid_to,expected", [
    ("2026-10-16T07:00:00-06:00", "active"),
    ("2026-10-16T13:00:00+02:00", "expired"),
    ("malformed", "active"),
])
def test_expiration_paths_compare_actual_instants(tmp_path, monkeypatch, operation, valid_to, expected):
    reference = "2026-10-16T12:00:00Z"
    monkeypatch.setattr("mase.governance.fact_store.utc_now", lambda: reference)
    db_path = tmp_path / "expiration.db"
    result = propose_fact(
        _contract(), "Alice", source_type="manual_entry", source_id="synthetic",
        source_full_text="Alice", trust_level=5, db_path=db_path,
    )
    with closing(get_connection(db_path)) as conn, conn:
        conn.execute(
            "UPDATE facts SET status='active', valid_to=? WHERE fact_id=?",
            (valid_to, result.fact_id),
        )
    if operation == "get":
        assert get_fact(result.fact_id, db_path=db_path)["status"] == expected
    elif operation == "list":
        rows = list_facts(status="active", db_path=db_path)
        assert (result.fact_id in {row["fact_id"] for row in rows}) is (expected == "active")
    else:
        assert expire_due_facts(now=reference, db_path=db_path) == int(expected == "expired")
    with closing(get_connection(db_path)) as conn:
        stored = conn.execute("SELECT status FROM facts WHERE fact_id=?", (result.fact_id,)).fetchone()
    assert stored["status"] == expected
    if valid_to == "malformed":
        assert _within_validity(_contract(valid_to=valid_to), reference) is False


@pytest.mark.parametrize("representations,valid", [
    (("2026-10-16T13:00:00Z", "2026-10-16T07:00:00-06:00"), True),
    (("2026-10-16T11:00:00Z", "2026-10-16T13:00:00+02:00"), False),
])
def test_staleness_score_is_independent_of_timezone_representation(tmp_path, representations, valid):
    with closing(get_connection(tmp_path / "score.db")) as conn:
        candidates = [
            _score(
                conn.cursor(), _contract(valid_to=valid_to, status="active"),
                [("project", "subject")], entity_id=None, now="2026-10-16T12:00:00Z",
            )
            for valid_to in representations
        ]
    assert candidates[0].breakdown == candidates[1].breakdown
    assert candidates[0].score == candidates[1].score
    assert candidates[0].breakdown["recency_or_validity"] == float(valid)
    assert candidates[0].breakdown["staleness_penalty"] == float(not valid)
