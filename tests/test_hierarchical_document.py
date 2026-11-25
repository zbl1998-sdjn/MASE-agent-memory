from __future__ import annotations

from mase.contracts.fact_contract import ClaimType, FactContract, new_fact_id, utc_now
from mase.governance.fact_store import get_fact
from mase.hierarchical_document import build_document_index, propose_indexed_document_claim


def test_hierarchical_index_routes_to_section_and_preserves_exact_span() -> None:
    text = """# Operations Guide

## Deployment

Use Juniper-7 as the deployment relay.

## Recovery

Restore from the last verified snapshot.
"""
    index = build_document_index(text, source_id="ops.md")

    hits = index.search("Which deployment relay should I use?", top_k=2)

    assert hits[0].section.title == "Deployment"
    assert hits[0].breadcrumb == ("Operations Guide", "Deployment")
    evidence = hits[0].section.locate("Juniper-7")
    assert evidence.source_id == "ops.md"
    assert text[evidence.span_start:evidence.span_end] == "Juniper-7"
    assert evidence.section_path == ("Operations Guide", "Deployment")


def test_hierarchical_evidence_enters_governed_fact_store(tmp_path) -> None:
    text = "# Guide\n\n## Deployment\n\nUse Juniper-7 as the deployment relay.\n"
    index = build_document_index(text, source_id="ops.md")
    section = index.search("deployment relay", top_k=1)[0].section
    now = utc_now()
    contract = FactContract(
        fact_id=new_fact_id(),
        entity_id="document:ops.md",
        claim_type=ClaimType.DOCUMENT_CLAIM,
        subject="deployment",
        predicate="relay",
        object_value="Juniper-7",
        confidence=1.0,
        observed_at=now,
    )

    stored = propose_indexed_document_claim(
        contract,
        index=index,
        section=section,
        quote="Juniper-7",
        trust_level=4,
        db_path=tmp_path / "claims.sqlite3",
    )

    detail = get_fact(stored.fact_id, db_path=tmp_path / "claims.sqlite3")
    assert detail and detail["status"] == "active"
    assert detail["evidence"][0]["source_id"] == "ops.md"
