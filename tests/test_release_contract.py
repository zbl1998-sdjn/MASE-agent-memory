"""Regression tests for the repository release-version contract."""

from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

from scripts.check_release_contract import evaluate_repository, validate_release
from scripts.quality_gate import build_steps


ROOT = Path(__file__).resolve().parents[1]


def _write_repository(
    root: Path,
    *,
    package_version: str,
    changelog_version: str,
) -> None:
    (root / "docs").mkdir(parents=True)
    (root / "frontend").mkdir()
    (root / "pyproject.toml").write_text(
        "\n".join(
            (
                "[project]",
                'name = "mase-memory"',
                f'version = "{package_version}"',
                "",
            )
        ),
        encoding="utf-8",
    )
    (root / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [{changelog_version}] - 2026-07-13\n",
        encoding="utf-8",
    )
    (root / "frontend" / "package.json").write_text(
        json.dumps({"name": "mase-frontend", "version": "0.1.0", "private": True}),
        encoding="utf-8",
    )
    (root / "docs" / "release_contract.json").write_text(
        (ROOT / "docs" / "release_contract.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )


def _write_wheel(path: Path, *, version: str) -> None:
    with ZipFile(path, "w") as archive:
        archive.writestr(
            f"mase_memory-{version}.dist-info/METADATA",
            "\n".join(
                (
                    "Metadata-Version: 2.4",
                    "Name: mase-memory",
                    f"Version: {version}",
                    "",
                )
            ),
        )


def test_current_repository_matches_unified_release_contract() -> None:
    report = evaluate_repository(ROOT)

    assert report.ok, report.errors
    assert report.status == "unified"
    assert report.package_version == report.changelog_version
    assert tuple(int(part) for part in report.package_version.split(".")) >= (0, 19, 0)


def test_documented_historical_exception_is_preserved(tmp_path: Path) -> None:
    _write_repository(
        tmp_path,
        package_version="0.4.0",
        changelog_version="0.18.0",
    )

    report = evaluate_repository(tmp_path)

    assert report.ok, report.errors
    assert report.status == "historical_exception"
    assert report.package_version == "0.4.0"
    assert report.changelog_version == "0.18.0"


def test_future_unified_version_is_accepted(tmp_path: Path) -> None:
    _write_repository(
        tmp_path,
        package_version="0.19.0",
        changelog_version="0.19.0",
    )

    report = evaluate_repository(tmp_path)

    assert report.ok, report.errors
    assert report.status == "unified"


def test_undocumented_version_drift_is_rejected(tmp_path: Path) -> None:
    _write_repository(
        tmp_path,
        package_version="0.19.0",
        changelog_version="0.20.0",
    )

    report = evaluate_repository(tmp_path)

    assert not report.ok
    assert "not an allowed historical exception" in "\n".join(report.errors)


def test_strict_release_checks_wheel_metadata(tmp_path: Path) -> None:
    _write_repository(
        tmp_path,
        package_version="0.19.0",
        changelog_version="0.19.0",
    )
    wheel = tmp_path / "mase_memory-0.19.0-py3-none-any.whl"
    _write_wheel(wheel, version="0.19.0")

    report = validate_release(tmp_path, "0.19.0", wheel=wheel, tag="v0.19.0")

    assert report.ok, report.errors
    assert report.status == "unified"


def test_strict_release_rejects_wheel_version_mismatch(tmp_path: Path) -> None:
    _write_repository(
        tmp_path,
        package_version="0.19.0",
        changelog_version="0.19.0",
    )
    wheel = tmp_path / "mase_memory-0.19.0-py3-none-any.whl"
    _write_wheel(wheel, version="0.18.0")

    report = validate_release(tmp_path, "0.19.0", wheel=wheel)

    assert not report.ok
    assert "wheel version 0.18.0 does not match release version 0.19.0" in report.errors


def test_release_contract_is_part_of_quick_and_full_quality_gates() -> None:
    for level in ("quick", "full"):
        step_names = {step.name for step in build_steps(level)}
        assert "release-contract" in step_names
