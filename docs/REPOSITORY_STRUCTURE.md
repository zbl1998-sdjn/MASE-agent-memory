# Repository Structure

This document is the maintenance map for the MASE source tree. It separates
the product core from compatibility surfaces, integrations, verification
assets, and local runtime output so that new work lands in the correct layer.

## Dependency direction

The enforced enterprise dependency direction is:

```text
contracts <- core <- governance <- retrieval/runtime <- api/workers/integrations/cli
```

Code must not introduce imports in the opposite direction. The executable
boundary checks live in `scripts/audit_architecture_imports.py`.

## Tracked source areas

| Path | Responsibility | Maintenance rule |
| --- | --- | --- |
| `src/mase/contracts/` | Stable data contracts and schemas | Must not depend on runtime, storage implementations, API, or UI code. |
| `src/mase/core/` | Lifecycle and state-machine primitives | Keep independent from FastAPI, CLI, databases, and model providers. |
| `src/mase/governance/` | Fact admission, evidence, conflict handling, review, and verification | May use contracts, core, and storage interfaces; must not import delivery surfaces. |
| `src/mase/storage/` | Storage protocols | Concrete persistence stays behind these interfaces. |
| `src/mase/*.py` | Runtime orchestration, retrieval, models, tracing, and operational services | New product behavior belongs here, not in root compatibility modules. |
| `src/mase/multimodal/` | Image, PDF, audio, CSV, and XLSX ingestion | Preserve the security-jail and provenance boundaries. |
| `mase_tools/memory/` | Current SQLite/FTS5 implementation and legacy-compatible memory API | Treat as an implementation/compatibility package; do not bypass its scope checks. |
| `integrations/` | MCP, OpenAI-compatible HTTP, LangChain, and LlamaIndex adapters | Integrations may orchestrate the core; the core must not depend on them. |
| `frontend/` | React/Vite local governance and observability UI | Communicates through the HTTP integration surface. |
| `benchmarks/` | Reusable benchmark harnesses, registries, schemas, and tracked claim inputs | Generated datasets and run output do not belong here. |
| `scripts/` | Quality gates, acceptance runners, benchmark operations, diagnostics, and release helpers | Prefer reusable modules under `src/` when logic becomes product behavior. |
| `tests/` | Unit, regression, contract, and integration evidence | Tests mirror supported behavior; they are not a home for production implementations. |
| `docs/` | Architecture, benchmark claims, ADRs, reports, launch material, and historical plans | Keep current authority at the top level; place superseded project material under `docs/archive/`. |
| `examples/` | User-facing examples and manual probes | Examples must use supported public entrypoints. |

## Root directory contract

The repository root is intentionally limited to the following categories:

- project controls: `README.md`, `CHANGELOG.md`, `LICENSE`, `pyproject.toml`,
  CI/pre-commit configuration, Docker files, and tracked public configuration;
- public evidence indexes such as `BENCHMARKS.md` and `DECISIONS.md`;
- root-level Python compatibility shims listed in
  `pyproject.toml` under `tool.hatch.build.targets.wheel.force-include`;
- temporary historical documents that still need link and ownership review
  before they can be moved safely.

Do not add new product implementation modules to the root. New code belongs in
`src/mase/`, `mase_tools/`, or `integrations/` according to its responsibility.

## Compatibility surfaces

Root-level modules such as `executor.py`, `router.py`, `planner.py`, and
`mase_cli.py` are packaged compatibility shims. They may look redundant, but
they are part of the published import surface and must not be moved or removed
without a deprecation release and downstream compatibility evidence.

`legacy_archive/` preserves v1 behavior for regression and migration work. New
features must not be added there.

## Local-only and generated areas

The following are runtime or developer-machine state, not source structure:

- `.claude/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, and
  `__pycache__/`;
- `data/`, `memory/`, `memory_runs/`, `results/`, `dist/`, and frontend build
  output;
- coverage databases, SQLite/WAL files, benchmark downloads, and temporary
  summaries under ignored `scripts/_*` paths.

Set `MASE_RUNS_DIR` to a sibling directory such as `E:/MASE-runs` for benchmark
and acceptance output. Do not delete local-only data during repository cleanup
without an explicit backup/retention decision.

## Safe cleanup sequence

1. Keep the package/import and architecture gates green.
2. Classify a candidate as product, compatibility, integration, verification,
   historical documentation, or local-only output.
3. Check imports, public exports, package inclusion, scripts, documentation
   links, and tests before moving it.
4. Add characterization coverage before changing a compatibility surface.
5. Move one category at a time and run the full project quality gate.
6. Delete data or compatibility files only after explicit approval.

See `docs/ARCHITECTURE_BOUNDARIES.md` for the normative layer rules and
`LEGACY_SHIMS.md` for the compatibility inventory.
