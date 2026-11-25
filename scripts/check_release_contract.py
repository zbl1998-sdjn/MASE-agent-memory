"""Validate MASE's repository and release-version contract."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import dataclass, replace
from email.parser import BytesParser
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile


SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
CHANGELOG_RE = re.compile(
    r"^## \[(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\](?:\s+.*)?$",
    re.MULTILINE,
)
SECTION_RE = re.compile(r"^\s*\[.*]\s*$")
ASSIGNMENT_RE = re.compile(
    r'^\s*(name|version)\s*=\s*["\']([^"\']+)["\']\s*(?:#.*)?$'
)
MAX_METADATA_SIZE = 1_000_000
GIT_TIMEOUT_SECONDS = 10


class ContractError(RuntimeError):
    """Raised when contract inputs cannot be parsed safely."""


@dataclass(frozen=True)
class ReleaseContractReport:
    """Structured result returned by repository and strict release checks."""

    status: str
    package_version: str
    changelog_version: str
    frontend_version: str
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Return whether all requested contract checks passed."""
        return not self.errors


def _parse_semver(value: str, *, field: str) -> tuple[int, int, int]:
    match = SEMVER_RE.fullmatch(value)
    if match is None:
        raise ContractError(f"{field} must be a stable X.Y.Z version, got {value!r}")
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def _load_contract(root: Path) -> dict[str, Any]:
    path = root / "docs" / "release_contract.json"
    try:
        contract = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read {path}: {exc}") from exc
    if contract.get("schema_version") != 1:
        raise ContractError("release contract schema_version must be 1")
    return contract


def _read_project_metadata(path: Path) -> tuple[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ContractError(f"cannot read {path}: {exc}") from exc

    in_project = False
    values: dict[str, str] = {}
    for line in lines:
        if SECTION_RE.fullmatch(line):
            in_project = line.strip() == "[project]"
            continue
        if not in_project:
            continue
        match = ASSIGNMENT_RE.fullmatch(line)
        if match is not None:
            values[match.group(1)] = match.group(2)

    missing = {"name", "version"} - values.keys()
    if missing:
        fields = ", ".join(sorted(missing))
        raise ContractError(f"missing static [project] field(s) in {path}: {fields}")
    return values["name"], values["version"]


def _read_latest_changelog_version(path: Path) -> str:
    try:
        contents = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ContractError(f"cannot read {path}: {exc}") from exc
    match = CHANGELOG_RE.search(contents)
    if match is None:
        raise ContractError(f"no numeric ## [X.Y.Z] heading found in {path}")
    return ".".join(match.groups())


def _read_frontend_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read {path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ContractError(f"frontend manifest must be a JSON object: {path}")
    return manifest


def _normalize_distribution_name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def evaluate_repository(root: Path) -> ReleaseContractReport:
    """Validate the ordinary repository state, including the historical exception."""
    root = root.resolve()
    contract = _load_contract(root)
    distribution = contract.get("distribution", {})
    release = contract.get("release", {})
    frontend_contract = contract.get("frontend", {})

    if distribution.get("version_source") != "pyproject.toml:[project].version":
        raise ContractError("unsupported distribution version_source")

    package_name, package_version = _read_project_metadata(root / "pyproject.toml")
    expected_name = str(distribution.get("name", ""))
    changelog_path = root / str(release.get("changelog", ""))
    changelog_version = _read_latest_changelog_version(changelog_path)
    frontend_path = root / str(frontend_contract.get("manifest", ""))
    frontend = _read_frontend_manifest(frontend_path)
    frontend_version = str(frontend.get("version", ""))

    errors: list[str] = []
    if _normalize_distribution_name(package_name) != _normalize_distribution_name(
        expected_name
    ):
        errors.append(
            f"distribution name {package_name!r} does not match contract {expected_name!r}"
        )
    if frontend_contract.get("independent") is not True:
        errors.append("frontend contract must declare independent=true")
    if frontend.get("private") is not frontend_contract.get("private"):
        errors.append("frontend private flag does not match the release contract")
    try:
        _parse_semver(frontend_version, field="frontend version")
        package_tuple = _parse_semver(package_version, field="package version")
        changelog_tuple = _parse_semver(changelog_version, field="changelog version")
        first_unified = str(release.get("first_unified_version", ""))
        first_unified_tuple = _parse_semver(
            first_unified, field="first unified version"
        )
    except ContractError as exc:
        errors.append(str(exc))
        package_tuple = changelog_tuple = first_unified_tuple = (-1, -1, -1)

    historical = release.get("historical_exception", {})
    historical_match = (
        package_version == historical.get("package_version")
        and changelog_version == historical.get("latest_changelog_version")
    )
    status = "invalid"
    if historical_match:
        status = "historical_exception"
        expected_historical_tag = f"{release.get('tag_prefix', '')}{changelog_version}"
        if historical.get("latest_tag") != expected_historical_tag:
            errors.append("historical latest_tag does not match its changelog version")
        if not str(historical.get("reason", "")).strip():
            errors.append("historical exception must include a reason")
    elif package_tuple == changelog_tuple and package_tuple >= first_unified_tuple:
        status = "unified"
    else:
        errors.append(
            "package/changelog version drift is not an allowed historical exception: "
            f"package={package_version}, changelog={changelog_version}"
        )

    return ReleaseContractReport(
        status=status,
        package_version=package_version,
        changelog_version=changelog_version,
        frontend_version=frontend_version,
        errors=tuple(errors),
    )


def _wheel_metadata_errors(
    wheel: Path,
    *,
    expected_name: str,
    expected_version: str,
) -> list[str]:
    if not wheel.is_file():
        return [f"wheel does not exist: {wheel}"]
    if wheel.suffix != ".whl":
        return [f"artifact is not a .whl file: {wheel}"]

    try:
        with ZipFile(wheel) as archive:
            metadata_entries = [
                info
                for info in archive.infolist()
                if info.filename.endswith(".dist-info/METADATA")
            ]
            if len(metadata_entries) != 1:
                return [
                    "wheel must contain exactly one .dist-info/METADATA entry, "
                    f"found {len(metadata_entries)}"
                ]
            metadata_info = metadata_entries[0]
            if metadata_info.file_size > MAX_METADATA_SIZE:
                return ["wheel METADATA exceeds the 1 MB safety limit"]
            metadata_bytes = archive.read(metadata_info)
    except (OSError, BadZipFile, KeyError) as exc:
        return [f"cannot read wheel metadata from {wheel}: {exc}"]

    metadata = BytesParser().parsebytes(metadata_bytes)
    wheel_name = str(metadata.get("Name", ""))
    wheel_version = str(metadata.get("Version", ""))
    errors: list[str] = []
    if _normalize_distribution_name(wheel_name) != _normalize_distribution_name(
        expected_name
    ):
        errors.append(
            f"wheel name {wheel_name!r} does not match distribution {expected_name!r}"
        )
    if wheel_version != expected_version:
        errors.append(
            f"wheel version {wheel_version} does not match release version "
            f"{expected_version}"
        )
    return errors


def _run_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContractError(f"git {' '.join(args)} failed: {exc}") from exc


def validate_release(
    root: Path,
    release_version: str,
    *,
    tag: str | None = None,
    wheel: Path | None = None,
    require_clean: bool = False,
    require_head_tag: bool = False,
) -> ReleaseContractReport:
    """Run strict checks for an explicitly selected future release version."""
    root = root.resolve()
    report = evaluate_repository(root)
    contract = _load_contract(root)
    release = contract["release"]
    distribution = contract["distribution"]
    errors = list(report.errors)

    release_tuple = _parse_semver(release_version, field="release version")
    first_tuple = _parse_semver(
        str(release["first_unified_version"]), field="first unified version"
    )
    if release_tuple < first_tuple:
        errors.append(
            f"release version {release_version} is below the unified boundary "
            f"{release['first_unified_version']}"
        )
    if report.package_version != release_version:
        errors.append(
            f"package version {report.package_version} does not match release version "
            f"{release_version}"
        )
    if report.changelog_version != release_version:
        errors.append(
            f"changelog version {report.changelog_version} does not match release "
            f"version {release_version}"
        )

    expected_tag = f"{release['tag_prefix']}{release_version}"
    if tag is not None and tag != expected_tag:
        errors.append(f"tag {tag!r} does not match expected tag {expected_tag!r}")
    if wheel is not None:
        errors.extend(
            _wheel_metadata_errors(
                wheel.resolve(),
                expected_name=str(distribution["name"]),
                expected_version=release_version,
            )
        )
    if require_clean:
        result = _run_git(root, "status", "--porcelain", "--untracked-files=all")
        if result.returncode != 0:
            errors.append(f"git status failed: {result.stderr.strip()}")
        elif result.stdout.strip():
            errors.append("working tree is not clean")
    if require_head_tag:
        result = _run_git(root, "tag", "--points-at", "HEAD")
        if result.returncode != 0:
            errors.append(f"git tag --points-at HEAD failed: {result.stderr.strip()}")
        elif expected_tag not in result.stdout.splitlines():
            errors.append(f"expected tag {expected_tag!r} does not point at HEAD")

    return replace(report, errors=tuple(errors))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (defaults to the parent of scripts/)",
    )
    parser.add_argument("--release-version", help="enable strict release checks")
    parser.add_argument("--tag", help="proposed tag, such as vX.Y.Z")
    parser.add_argument("--wheel", type=Path, help="wheel artifact to inspect")
    parser.add_argument(
        "--require-clean",
        action="store_true",
        help="require an empty Git working tree",
    )
    parser.add_argument(
        "--require-head-tag",
        action="store_true",
        help="require the release tag to point at HEAD",
    )
    return parser


def main() -> int:
    """Run the command-line contract check."""
    parser = _build_parser()
    args = parser.parse_args()
    strict_options = (
        args.tag is not None
        or args.wheel is not None
        or args.require_clean
        or args.require_head_tag
    )
    if strict_options and args.release_version is None:
        parser.error("strict options require --release-version")

    mode = "release" if args.release_version is not None else "repository"
    try:
        if args.release_version is None:
            report = evaluate_repository(args.root)
        else:
            report = validate_release(
                args.root,
                args.release_version,
                tag=args.tag,
                wheel=args.wheel,
                require_clean=args.require_clean,
                require_head_tag=args.require_head_tag,
            )
    except ContractError as exc:
        print(f"RELEASE_CONTRACT_ERROR={exc}")
        print(f"RELEASE_CONTRACT_RESULT=failed mode={mode} status=invalid")
        return 1

    for error in report.errors:
        print(f"RELEASE_CONTRACT_ERROR={error}")
    outcome = "passed" if report.ok else "failed"
    print(
        f"RELEASE_CONTRACT_RESULT={outcome} mode={mode} status={report.status} "
        f"package_version={report.package_version} "
        f"changelog_version={report.changelog_version} "
        f"frontend_version={report.frontend_version}"
    )
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
