from __future__ import annotations

from pathlib import Path

import pytest

from mase.governance.temporal_graph import (
    close_fact_relation,
    query_fact_graph,
    record_fact_relation,
)


def test_graph_lite_filters_valid_and_system_time(tmp_path: Path) -> None:
    db_path = tmp_path / "graph.sqlite3"
    record_fact_relation(
        "fact_new",
        "fact_old",
        "supersedes",
        valid_from="2026-01-01T00:00:00Z",
        system_from="2026-01-02T00:00:00Z",
        metadata={"reason": "user correction"},
        db_path=db_path,
    )

    before_system = query_fact_graph(
        ["fact_new"],
        valid_at="2026-01-03T00:00:00Z",
        system_at="2026-01-01T23:59:59Z",
        db_path=db_path,
    )
    assert before_system["edges"] == []

    visible = query_fact_graph(
        ["fact_new"],
        valid_at="2026-01-03T00:00:00Z",
        system_at="2026-01-03T00:00:00Z",
        db_path=db_path,
    )
    assert visible["edges"][0]["metadata"] == {"reason": "user correction"}

    assert close_fact_relation(
        "fact_new",
        "fact_old",
        "supersedes",
        valid_to="2026-02-01T00:00:00Z",
        system_to="2026-02-02T00:00:00Z",
        db_path=db_path,
    ) is True
    after_validity = query_fact_graph(
        ["fact_new"],
        valid_at="2026-02-03T00:00:00Z",
        system_at="2026-02-03T00:00:00Z",
        db_path=db_path,
    )
    assert after_validity["edges"] == []


def test_graph_lite_normalizes_timezone_offsets(tmp_path: Path) -> None:
    db_path = tmp_path / "offsets.sqlite3"
    record_fact_relation(
        "fact_a",
        "fact_b",
        "supports",
        valid_from="2026-01-01T01:00:00+01:00",
        system_from="2026-01-01T00:00:00Z",
        db_path=db_path,
    )

    result = query_fact_graph(
        ["fact_a"],
        valid_at="2026-01-01T00:30:00Z",
        system_at="2026-01-01T00:30:00Z",
        db_path=db_path,
    )

    assert len(result["edges"]) == 1
    assert result["edges"][0]["valid_from"] == "2026-01-01T00:00:00Z"


def test_graph_lite_refuses_to_close_before_relation_start(tmp_path: Path) -> None:
    db_path = tmp_path / "invalid-close.sqlite3"
    record_fact_relation(
        "fact_a",
        "fact_b",
        "supports",
        valid_from="2026-02-01T00:00:00Z",
        system_from="2026-02-01T00:00:00Z",
        db_path=db_path,
    )

    with pytest.raises(ValueError, match="valid_to must be later"):
        close_fact_relation(
            "fact_a",
            "fact_b",
            "supports",
            valid_to="2026-01-31T23:59:59Z",
            system_to="2026-02-02T00:00:00Z",
            db_path=db_path,
        )
