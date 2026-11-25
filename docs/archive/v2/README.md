# Archived V2 Materials

This directory preserves two early MASE V2 documents for provenance. They are
historical snapshots, not current release status or publishable benchmark
authority.

- [`RELEASE_NOTES_V2.md`](RELEASE_NOTES_V2.md) is the original V2 promotional
  release copy. Use [`CHANGELOG.md`](../../../CHANGELOG.md) and Git tags for the
  maintained release history.
- [`v2测试.md`](v2%E6%B5%8B%E8%AF%95.md) records an April 2026 local diagnostic
  benchmark run. Its `results/` paths are local run artifacts, and its metrics
  are not the current publishable claim lanes.

Current benchmark authority is split between:

- [`BENCHMARKS.md`](../../../BENCHMARKS.md) for the maintained narrative;
- [`docs/benchmark_claims/`](../../benchmark_claims/README.md) for tracked claim
  manifests and evidence paths;
- [`tests/test_benchmark_claim_manifest.py`](../../../tests/test_benchmark_claim_manifest.py)
  for executable consistency checks.

Do not restore these files to the repository root or cite their numbers as
current without a fresh provenance audit.
