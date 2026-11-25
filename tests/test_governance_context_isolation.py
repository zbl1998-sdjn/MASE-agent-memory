"""Regression coverage for governed identity, scope and current-fact eligibility."""
from __future__ import annotations

import json
from contextlib import closing

import pytest

from mase.governance.evidence_pack import compile_evidence_pack, render_markdown
from mase.governance.fact_contract import FactContract, new_fact_id
from mase.governance.fact_store import approve_fact, get_fact, propose_fact, reject_fact, retract_fact
from mase.governance.retrieval import retrieve_facts
from mase_tools.memory.db_core import get_connection


@pytest.fixture(autouse=True)
def isolated_memory(tmp_path, monkeypatch):
    """Keep every test on synthetic, disposable local memory."""
    monkeypatch.delenv("MASE_MEMORY_DIR", raising=False)
    monkeypatch.setenv("MASE_DB_PATH", str(tmp_path / "context-isolation.db"))
    monkeypatch.delenv("MASE_SEMANTIC_DISCOVERY", raising=False)


def _fact(value="Paris", *, trust=5, **changes):
    fields = {
        "fact_id": new_fact_id(),
        "entity_id": "user:alice",
        "claim_type": "project_fact",
        "subject": "project",
        "predicate": "owner",
        "object_value": value,
        "confidence": 0.9,
        "observed_at": "2026-07-01T00:00:00Z",
    }
    fields.update(changes)
    return propose_fact(
        FactContract(**fields),
        value,
        source_type="manual_entry",
        source_id="synthetic-fixture",
        trust_level=trust,
        source_full_text=value,
    )


def _edge(source, target, edge_type="conflicts_with"):
    with closing(get_connection()) as conn, conn:
        conn.execute(
            "INSERT INTO fact_edges (from_fact_id, to_fact_id, edge_type, created_at) VALUES (?, ?, ?, ?)",
            (source.fact_id, target.fact_id, edge_type, "2026-07-01T00:00:00Z"),
        )


@pytest.mark.parametrize("changes", [{"entity_id": "user:bob"}, {"claim_type": "profile"}])
@pytest.mark.parametrize("value", ["Paris", "Tokyo"])
def test_distinct_identity_neither_deduplicates_nor_supersedes(changes, value):
    original = _fact()
    separate = _fact(value, **changes)
    assert separate.fact_id != original.fact_id
    assert separate.status == "active"
    assert get_fact(original.fact_id)["status"] == "active"
    with closing(get_connection()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fact_edges").fetchone()[0] == 0


def test_same_identity_keeps_idempotence_and_supersession():
    original = _fact()
    assert _fact().fact_id == original.fact_id
    replacement = _fact("Tokyo")
    assert replacement.fact_id != original.fact_id
    assert get_fact(original.fact_id)["status"] == "superseded"


@pytest.mark.parametrize(
    "scope",
    [{"tenant_id": "tenant-b"}, {"workspace_id": "workspace-b"}, {"visibility": "public"}],
)
def test_default_retrieval_is_limited_to_default_namespace(scope):
    default = _fact()
    foreign = _fact("Foreign", predicate="foreign_owner", **scope)
    plan, candidates = retrieve_facts(["owner"])
    assert [c.fact.fact_id for c in candidates] == [default.fact_id]
    assert plan.filters["tenant_id"] == ""
    assert plan.filters["workspace_id"] == ""
    assert plan.filters["visibility"] == "private"
    pack = compile_evidence_pack("Who is the owner?", ["owner"])
    assert [v["fact_id"] for v in pack.verified] == [default.fact_id]
    assert foreign.fact_id not in render_markdown(pack)


def test_explicit_scope_is_forwarded_and_persisted():
    _fact("Default")
    scope = {"tenant_id": "tenant-a", "workspace_id": "workspace-a", "visibility": "private"}
    target = _fact("Scoped", **scope)
    _fact("Other", tenant_id="tenant-a", workspace_id="workspace-b")
    plan, candidates = retrieve_facts(["owner"], **scope)
    assert [c.fact.fact_id for c in candidates] == [target.fact_id]
    assert all(plan.filters[key] == value for key, value in scope.items())
    pack = compile_evidence_pack("Who is the owner?", ["owner"], **scope)
    assert [v["fact_id"] for v in pack.verified] == [target.fact_id]
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT plan_json FROM retrieval_runs WHERE trace_id = ?", (pack.trace_id,)).fetchone()
    saved = json.loads(row["plan_json"])
    assert all(saved["filters"][key] == value for key, value in scope.items())


@pytest.mark.parametrize("name", ["tenant_id", "workspace_id", "visibility"])
def test_none_scope_never_means_cross_namespace(name):
    _fact()
    with pytest.raises((TypeError, ValueError)):
        compile_evidence_pack("Who is the owner?", ["owner"], **{name: None})


def test_memory_api_carries_scope_through_compile_and_verify():
    from mase_tools.memory.api import mase2_compile_evidence_pack, mase2_verify_answer

    _fact("Default")
    scope = {"tenant_id": "tenant-a", "workspace_id": "workspace-a", "visibility": "private"}
    target = _fact("Scoped", **scope)
    pack = mase2_compile_evidence_pack("Who is the owner?", ["owner"], scope_filters=scope)
    assert [v["fact_id"] for v in pack["verified"]] == [target.fact_id]
    result = mase2_verify_answer("Who is the owner?", ["owner"], "I do not know.", scope_filters=scope)
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT fact_ids_json FROM context_packs WHERE trace_id = ?", (result["trace_id"],)
        ).fetchone()
    assert json.loads(row["fact_ids_json"]) == [target.fact_id]


def test_semantic_discovery_filters_before_embedding_and_top_n(monkeypatch):
    from mase.governance import semantic_discovery

    scope = {"tenant_id": "tenant-a", "workspace_id": "workspace-a", "visibility": "private"}
    target = _fact("Scoped", **scope)
    _fact("Foreign", tenant_id="tenant-b", workspace_id="workspace-b")
    seen = []

    def fake_embed(texts, *, model=None):
        seen.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(semantic_discovery, "embed_texts", fake_embed)
    found = semantic_discovery.discover(["responsible person"], top_n=1, threshold=0.5, **scope)
    assert [fact_id for fact_id, _ in found] == [target.fact_id]
    assert all("Foreign" not in text for text in seen)
    monkeypatch.setenv("MASE_SEMANTIC_DISCOVERY", "1")
    pack = compile_evidence_pack("Who is responsible?", ["responsible person"], **scope)
    assert [v["fact_id"] for v in pack.verified] == [target.fact_id]


@pytest.mark.parametrize("similarity", [0.95, 0.52])
def test_semantic_candidates_and_hints_recheck_scope(monkeypatch, similarity):
    from mase.governance import retrieval

    foreign = _fact("Foreign", tenant_id="tenant-b")
    monkeypatch.setenv("MASE_SEMANTIC_DISCOVERY", "1")
    monkeypatch.setattr(retrieval, "discover", lambda *args, **kwargs: [(foreign.fact_id, similarity)])
    pack = compile_evidence_pack("Who is responsible?", ["responsible person"])
    assert not pack.verified
    assert not pack.semantic_hints
    with closing(get_connection()) as conn:
        row = conn.execute("SELECT plan_json FROM retrieval_runs WHERE trace_id = ?", (pack.trace_id,)).fetchone()
    assert foreign.fact_id not in row["plan_json"]


@pytest.mark.parametrize("resolution", ["reject", "approve", "retract"])
def test_resolved_conflict_edges_are_not_reinjected_or_penalized(resolution):
    active = _fact()
    pending = _fact("Tokyo", trust=1)
    assert pending.status == "quarantined"
    before = compile_evidence_pack("Who is the owner?", ["owner"])
    assert before.conflicts
    if resolution == "reject":
        assert reject_fact(pending.fact_id, reviewer="test")[0]
        remaining = active
    elif resolution == "approve":
        assert approve_fact(pending.fact_id, reviewer="test")[0]
        remaining = pending
    else:
        assert retract_fact(pending.fact_id, "synthetic resolution")
        remaining = active
    after = compile_evidence_pack("Who is the owner?", ["owner"])
    assert after.conflicts == ()
    _, candidates = retrieve_facts(["owner"])
    result = next(c for c in candidates if c.fact.fact_id == remaining.fact_id)
    assert result.breakdown["conflict_penalty"] == 0.0


_IDENTITY_CHANGES = [
    {"entity_id": "user:bob"},
    {"claim_type": "profile"},
    {"tenant_id": "tenant-b"},
    {"workspace_id": "workspace-b"},
    {"visibility": "public"},
    {"qualifiers": {"scope": "unrelated"}},
]


@pytest.mark.parametrize("changes", _IDENTITY_CHANGES)
def test_legacy_cross_identity_conflict_edge_is_not_injected(changes):
    active = _fact()
    foreign = _fact("Foreign", **changes)
    # Reproduce a pre-fix or corrupt persistent edge without touching real memory.
    with closing(get_connection()) as conn, conn:
        conn.execute("UPDATE facts SET status = 'active' WHERE fact_id = ?", (active.fact_id,))
        conn.execute("UPDATE facts SET status = 'quarantined' WHERE fact_id = ?", (foreign.fact_id,))
    _edge(foreign, active)
    pack = compile_evidence_pack("Who is the owner?", ["Paris"], entity_id="user:alice")
    assert pack.conflicts == ()
    assert "Foreign" not in render_markdown(pack)


@pytest.mark.parametrize("changes", _IDENTITY_CHANGES)
def test_legacy_cross_identity_history_edge_is_not_injected(changes):
    current = _fact()
    foreign = _fact("Foreign", **changes)
    with closing(get_connection()) as conn, conn:
        conn.execute("UPDATE facts SET status = 'active', valid_to = NULL WHERE fact_id = ?", (current.fact_id,))
        conn.execute("UPDATE facts SET status = 'superseded' WHERE fact_id = ?", (foreign.fact_id,))
        # Preserve only the deliberately forged current-to-foreign chain.
        conn.execute("DELETE FROM fact_edges")
    _edge(current, foreign, "supersedes")
    pack = compile_evidence_pack("Who is the owner?", ["Paris"], entity_id="user:alice")
    assert [v["fact_id"] for v in pack.verified] == [current.fact_id]
    assert not pack.superseded_history
    assert "Foreign" not in render_markdown(pack)


def _invalid_fact(kind):
    invalid = _fact("Inactive", subject="owner", predicate="status")
    with closing(get_connection()) as conn, conn:
        if kind == "missing_span":
            conn.execute(
                "UPDATE evidence_spans SET span_start = NULL, span_end = NULL WHERE evidence_id IN "
                "(SELECT evidence_id FROM fact_evidence WHERE fact_id = ?)", (invalid.fact_id,),
            )
        elif kind == "future":
            conn.execute("UPDATE facts SET valid_from = '2999-01-01T00:00:00Z' WHERE fact_id = ?", (invalid.fact_id,))
        elif kind == "past_due":
            conn.execute("UPDATE facts SET valid_to = '2020-01-01T00:00:00Z' WHERE fact_id = ?", (invalid.fact_id,))
        else:
            conn.execute("UPDATE facts SET status = ? WHERE fact_id = ?", (kind, invalid.fact_id))
    return invalid


@pytest.mark.parametrize("kind", ["retracted", "quarantined", "expired", "missing_span", "future", "past_due"])
def test_invalid_candidates_do_not_consume_verified_top_k(kind):
    _invalid_fact(kind)
    current = _fact("owner", predicate="assigned_person", trust=0)
    pack = compile_evidence_pack("Who is the owner?", ["owner"], top_k=1)
    assert [v["fact_id"] for v in pack.verified] == [current.fact_id]


@pytest.mark.parametrize("kind", ["retracted", "quarantined", "expired", "missing_span", "future", "past_due"])
def test_unknowns_describe_missing_answerable_evidence(kind):
    _invalid_fact(kind)
    pack = compile_evidence_pack("Who is the owner?", ["owner"], top_k=1)
    assert not pack.verified
    assert any("owner" in item for item in pack.unknowns)


def test_invalid_span_bounds_do_not_count_as_located_evidence():
    fact = _fact()
    with closing(get_connection()) as conn, conn:
        conn.execute(
            "UPDATE evidence_spans SET span_end = span_start WHERE evidence_id IN "
            "(SELECT evidence_id FROM fact_evidence WHERE fact_id = ?)", (fact.fact_id,),
        )
    pack = compile_evidence_pack("Who is the owner?", ["owner"])
    assert not pack.verified
    assert any("owner" in item for item in pack.unknowns)


@pytest.mark.parametrize("changes", _IDENTITY_CHANGES)
def test_approval_never_supersedes_a_foreign_legacy_edge(changes):
    active = _fact()
    pending = _fact("Tokyo", trust=1)
    foreign = _fact("Foreign", **changes)
    _edge(pending, foreign)
    assert approve_fact(pending.fact_id, reviewer="test")[0]
    assert get_fact(active.fact_id)["status"] == "superseded"
    assert get_fact(foreign.fact_id)["status"] == "active"


def test_api_scope_filters_reject_non_scope_options(tmp_path):
    from mase_tools.memory.api import mase2_compile_evidence_pack

    with pytest.raises(ValueError, match="scope_filters"):
        mase2_compile_evidence_pack(
            "Who is the owner?", ["owner"],
            scope_filters={"db_path": str(tmp_path / "unintended.db")},
        )
