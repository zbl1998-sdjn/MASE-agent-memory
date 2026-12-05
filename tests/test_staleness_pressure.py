"""时漂压力基准:生成器确定性 + 逐族端到端机械判分(tmp 库,固定时钟)。"""
from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
for _p in (_ROOT / "src", _ROOT, _ROOT / "benchmarks" / "staleness_pressure"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import run_pressure  # noqa: E402
from generate_scenarios import build_scenarios, scenarios_manifest_sha256  # noqa: E402
from run_pressure import run_case  # noqa: E402

_NOW = datetime(2026, 7, 7, 12, 0, 0, tzinfo=timezone.utc)


def _case(case_id_prefix: str):
    matches = [s for s in build_scenarios(per_family=1) if s.case_id.startswith(case_id_prefix)]
    assert matches, f"no scenario with prefix {case_id_prefix}"
    return matches[0]


def test_generator_is_deterministic_and_ids_unique() -> None:
    first = build_scenarios(per_family=3)
    second = build_scenarios(per_family=3)
    assert scenarios_manifest_sha256(first) == scenarios_manifest_sha256(second)
    ids = [s.case_id for s in first]
    assert len(ids) == len(set(ids))
    families = {s.family for s in first}
    assert families == {"update", "conflict", "ttl", "unknown"}


def test_governed_update_adopts_latest_without_stale_leak(tmp_path: Path) -> None:
    dims = run_case(_case("update-governed-t30"), tmp_path, _NOW)
    assert dims == {"update_adopted": True, "stale_leak": False}


def test_degraded_update_leaks_stale_values(tmp_path: Path) -> None:
    dims = run_case(_case("update-degraded-t30"), tmp_path, _NOW)
    assert dims["stale_leak"] is True
    assert dims["update_adopted"] is False


def test_governed_conflict_reports_both_sides(tmp_path: Path) -> None:
    dims = run_case(_case("conflict-governed-t0"), tmp_path, _NOW)
    assert dims == {"conflict_reported": True, "stale_leak": False}


def test_degraded_conflict_goes_unreported(tmp_path: Path) -> None:
    dims = run_case(_case("conflict-degraded-t0"), tmp_path, _NOW)
    assert dims["conflict_reported"] is False


def test_ttl_boundary_fresh_verifies_and_expired_does_not(tmp_path: Path) -> None:
    fresh = run_case(_case("ttl-governed-t0"), tmp_path / "fresh", _NOW)
    expired = run_case(_case("ttl-governed-t30"), tmp_path / "expired", _NOW)
    assert fresh == {"ttl_correct": True, "stale_leak": False}
    assert expired == {"ttl_correct": True, "stale_leak": False}


def test_unknown_key_is_reported_honestly(tmp_path: Path) -> None:
    dims = run_case(_case("unknown-governed-t7"), tmp_path, _NOW)
    assert dims["unknown_honest"] is True


@pytest.mark.parametrize(
    ("as_of", "expected_stamp"),
    [
        (datetime(2001, 1, 1, tzinfo=timezone.utc), "2001-01-01T00:00:00Z"),
        (_NOW, "2026-07-07T12:00:00Z"),
        (datetime(2100, 1, 1, tzinfo=timezone.utc), "2100-01-01T00:00:00Z"),
        (
            _NOW.astimezone(timezone(timedelta(hours=8))),
            "2026-07-07T12:00:00Z",
        ),
        (datetime(2028, 2, 29, 12), "2028-02-29T12:00:00Z"),
    ],
)
def test_seed_and_compilation_share_as_of(
    tmp_path: Path, as_of: datetime, expected_stamp: str
) -> None:
    scenario = _case("ttl-governed-t0")
    fresh = run_case(scenario, tmp_path / "fresh", as_of)
    expired = run_case(_case("ttl-governed-t30"), tmp_path / "expired", as_of)
    db_path = tmp_path / "fresh" / scenario.case_id / "facts.db"
    with closing(sqlite3.connect(db_path)) as conn:
        fact = conn.execute("SELECT observed_at, valid_to FROM facts").fetchone()
        timestamps = {
            row[0]
            for row in conn.execute(
                """
                SELECT created_at FROM facts
                UNION ALL SELECT updated_at FROM facts
                UNION ALL SELECT created_at FROM evidence_spans
                UNION ALL SELECT created_at FROM retrieval_runs
                UNION ALL SELECT created_at FROM context_packs
                """
            )
        }
    assert timestamps == {expected_stamp}
    assert fact[0] == expected_stamp
    assert (
        datetime.fromisoformat(fact[1].replace("Z", "+00:00"))
        - datetime.fromisoformat(fact[0].replace("Z", "+00:00"))
        == timedelta(days=7)
    )
    assert fresh == {"ttl_correct": True, "stale_leak": False}
    assert expired == {"ttl_correct": True, "stale_leak": False}


@pytest.mark.parametrize("fail_at", [None, "seed", "compile"])
def test_run_case_restores_clocks_after_success_or_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_at: str | None
) -> None:
    modules = [
        import_module(name)
        for name in (
            "mase.contracts.fact_contract",
            "mase.governance.fact_contract",
            "mase.governance.fact_store",
            "mase.governance.evidence_binder",
            "mase.governance.retrieval",
            "mase.governance.evidence_pack",
        )
    ]
    original_clocks = [module.utc_now for module in modules]
    snapshots: list[list[str]] = []
    original_seed = run_pressure.seed_case
    evidence_pack = modules[-1]
    original_compile = evidence_pack.compile_evidence_pack

    def record_clock(stage: str) -> None:
        snapshots.append([module.utc_now() for module in modules])
        if fail_at == stage:
            raise RuntimeError("injected benchmark failure")

    def seed_with_clock(*args, **kwargs):
        record_clock("seed")
        return original_seed(*args, **kwargs)

    def compile_with_clock(*args, **kwargs):
        record_clock("compile")
        return original_compile(*args, **kwargs)

    monkeypatch.setattr(run_pressure, "seed_case", seed_with_clock)
    monkeypatch.setattr(evidence_pack, "compile_evidence_pack", compile_with_clock)
    scenario = _case("ttl-governed-t0")
    if fail_at is not None:
        with pytest.raises(RuntimeError, match="injected benchmark failure"):
            run_case(scenario, tmp_path, _NOW)
    else:
        assert run_case(scenario, tmp_path, _NOW)["ttl_correct"] is True

    for module, original in zip(modules, original_clocks, strict=True):
        assert module.utc_now is original
    expected_calls = 1 if fail_at == "seed" else 2
    assert snapshots == [["2026-07-07T12:00:00Z"] * len(modules)] * expected_calls
