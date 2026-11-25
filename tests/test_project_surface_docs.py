from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_architecture_boundary_doc_is_linked_and_named() -> None:
    boundary_doc = _read("docs/ARCHITECTURE_BOUNDARIES.md")
    repository_structure = _read("docs/REPOSITORY_STRUCTURE.md")
    readme = _read("README.md")
    legacy = _read("LEGACY_SHIMS.md")

    assert "Stable Core" in boundary_doc
    assert "Compatibility Surface" in boundary_doc
    assert "Experimental Surface" in boundary_doc
    assert "contracts <- core <- governance <- retrieval/runtime <- api/workers/integrations/cli" in repository_structure
    assert "Root directory contract" in repository_structure
    assert "REPOSITORY_STRUCTURE.md" in readme
    assert "ARCHITECTURE_BOUNDARIES.md" in readme
    assert "ARCHITECTURE_BOUNDARIES.md" in legacy


def test_experimental_surface_lists_all_required_bullets() -> None:
    boundary_doc = _read("docs/ARCHITECTURE_BOUNDARIES.md")

    assert "experimental benchmark scripts" in boundary_doc
    assert "unpublished config profiles" in boundary_doc
    assert "local generated benchmark artifacts" in boundary_doc


def test_historical_learning_guides_are_archived() -> None:
    archived_guides = (
        "7DAY_SPRINT_PLAN.md",
        "7DAY_SPRINT_PLAN_大白话版.md",
        "DAILY_CHECKLIST.md",
        "DAILY_CHECKLIST_大白话版.md",
    )
    archive_index = _read("docs/archive/project-history/README.md")

    assert "historical snapshots" in archive_index
    for filename in archived_guides:
        assert not (ROOT / filename).exists()
        assert (ROOT / "docs/archive/project-history" / filename).is_file()


def test_superseded_v2_documents_are_archived() -> None:
    archived_documents = ("RELEASE_NOTES_V2.md", "v2测试.md")
    archive_index = _read("docs/archive/v2/README.md")

    assert "historical snapshots" in archive_index
    assert "publishable benchmark" in archive_index
    assert "docs/benchmark_claims/" in archive_index
    for filename in archived_documents:
        assert not (ROOT / filename).exists()
        assert (ROOT / "docs/archive/v2" / filename).is_file()
