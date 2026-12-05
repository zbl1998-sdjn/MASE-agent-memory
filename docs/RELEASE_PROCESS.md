# MASE Release Process

This document defines the release-version contract. It does not declare a new
release and does not authorize changing a version, tag, or GitHub Release.

## Version authority

| Surface | Authority | Contract |
| --- | --- | --- |
| Python distribution | `pyproject.toml` `[project].version` | Wheel and sdist metadata must use this version. |
| Project release notes | First numeric heading in `CHANGELOG.md` | From the unified boundary onward it must equal the Python distribution version. |
| Git tag | Annotated tag named `v<version>` | Create it only after the release commit and full gate pass. |
| Frontend package | `frontend/package.json` | It is private and independently versioned; it does not determine the Python/project release. |
| Machine-readable policy | `docs/release_contract.json` | Records the transition point and the only accepted historical exception. |

Starting with `0.19.0`, the Python distribution metadata (`pyproject.toml`
`[project].version`) and the latest numeric heading in `CHANGELOG.md` are
unified on the same version. Prior `v0.5.0`–`v0.18.0` tags advanced while
`pyproject.toml` remained at `0.4.0`; that historical exception is preserved in
`docs/release_contract.json` without rewriting published tag history. Selecting
any subsequent release version still requires human approval.

## Pre-release procedure

1. Choose the release version through the normal human approval process. Do not
   infer it from the latest tag or increment it automatically.
2. In one release change, set `[project].version` in `pyproject.toml` and add the
   matching first entry to `CHANGELOG.md`.
3. Run the repository contract check and the full quality gate:

   ```powershell
   python -X utf8 scripts/check_release_contract.py
   python -X utf8 scripts/quality_gate.py --level full
   ```

4. Build wheel and sdist artifacts from the reviewed release commit in a clean
   working tree. Verify the intended tag and wheel metadata before creating the
   tag:

   ```powershell
   python -X utf8 scripts/check_release_contract.py `
     --release-version <X.Y.Z> `
     --tag v<X.Y.Z> `
     --wheel dist/mase_memory-<X.Y.Z>-py3-none-any.whl `
     --require-clean
   ```

5. Review the diff, gate evidence, artifact hashes, and changelog. Only then
   create the annotated `v<X.Y.Z>` tag. Do not use a lightweight tag for a
   release milestone.
6. After tagging, repeat the strict check with `--require-head-tag` so that the
   selected tag is proven to point at `HEAD`.
7. Publishing artifacts and creating a GitHub Release are separate, explicit
   actions. A local green gate alone is not evidence that publishing, staging,
   rollout, rollback, monitoring, or human acceptance succeeded.

## Failure policy

`scripts/check_release_contract.py` fails when a version is malformed, when an
unregistered package/changelog drift appears, when a future release is below
the unified-version boundary, when the proposed tag disagrees, or when wheel
metadata disagrees with the declared distribution name/version. Clean-tree and
HEAD-tag checks are opt-in because they apply to release execution rather than
ordinary pull-request validation.

The local-only early tag situation (`v0.5.0` through `v0.9.0`) is a separate
repository-history decision. This contract neither pushes nor deletes those
tags.
