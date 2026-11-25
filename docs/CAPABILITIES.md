# MASE Runtime Capability Authority

Last code verification: 2026-07-13.

This file is the human-readable authority for runtime capability status. The
machine-readable authority is generated from the effective environment:

```powershell
python -m mase capabilities
python -m mase capabilities --profile governed_local
```

The JSON contains a schema version, selected runtime profile, each feature's
effective value and source, code-evidence path, component status, provider
status, and the production evidence boundary. A missing evidence path is
reported rather than silently treated as available.

## Status vocabulary

| Status | Meaning |
| --- | --- |
| `implemented` | A maintained code path and behavior test exist locally. |
| `adapter_only` | The integration contract exists, but this does not establish an official benchmark result. |
| `not_implemented` | The public surface may exist, but the provider or behavior deliberately fails visibly. |
| `PENDING_EXTERNAL` | Local proof exists, but staging, operations, external service, or accountable human acceptance evidence is absent. |

`implemented` is not a production-readiness label. Only the repository's full
gate plus the required external evidence can close `PENDING_EXTERNAL`.

## P0 runtime controls

- Four explicit runtime profiles are defined in `src/mase/runtime_profiles.py`.
- Explicit environment values win over profile defaults.
- The capability manifest exposes feature flags and their source instead of
  making a single optimistic “enabled” claim.
- The former `mase_tools` demo placeholders now call maintained storage and
  query paths; the arithmetic helper is a restricted AST evaluator and rejects
  Python execution constructs.
- `llama_cpp` remains `not_implemented`; its presence in provider selection is
  not presented as working support.

## P1 memory model and retrieval

| Capability | Evidence | Boundary |
| --- | --- | --- |
| Unified memory kinds | `src/mase/contracts/memory.py` | Maps semantic, episodic, procedural and working memory onto current records; it does not migrate storage. |
| Unified scope | `MemoryScope` in the same module | Persistent tenant/workspace/visibility filters are separate from session/thread/agent attachments. |
| Hierarchical document index | `src/mase/hierarchical_document.py` | Deterministic Markdown hierarchy, ranked section routing and exact global evidence spans; no LLM tree planner is claimed. |
| Governed document claims | `propose_indexed_document_claim` | Only an unambiguous selected quote can enter the canonical fact admission gate. |
| Bitemporal graph-lite | `src/mase/governance/temporal_graph.py` | SQLite fact relations support valid time and system time; this is not a distributed graph database. |
| LongMemEval-V2 adapter | `benchmarks/longmemeval_v2_adapter.py` | Implements the official Memory insert/query/save/load surface for local evaluation. |

## LongMemEval-V2 evidence boundary

The adapter accepts the official public trajectory `states` shape and the
official internal `content`/`metadata` shape. It returns typed text evidence and
persists an isolated SQLite workspace. Images are not returned by this adapter,
and it does not download a dataset or execute the official evaluation pipeline.

Therefore, the presence or passing tests of the LongMemEval-V2 adapter does not constitute a benchmark score. Any score must be produced by a frozen official
dataset run, retained artifacts, config lineage, and the repository's benchmark
claim gates.

Current official interface checked on 2026-07-13:
[LongMemEval-V2 repository](https://github.com/xiaowu0162/LongMemEval-V2) and
[`memory_modules/memory.py`](https://github.com/xiaowu0162/LongMemEval-V2/blob/main/memory_modules/memory.py).

## Acceptance boundary

The local full quality gate is required before these changes can be called
locally verified. Deployment, SLO, recovery rehearsal, external identity,
multi-process load behavior, and accountable human sign-off remain
`PENDING_EXTERNAL` unless separately evidenced. No version or release number is
derived from this document.
