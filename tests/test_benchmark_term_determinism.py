"""Real SQLite/FTS ranking must not depend on the interpreter hash seed."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

_PROBE = r"""
import json
from pathlib import Path
import sys

import mase.benchmark_notetaker as module
from mase.benchmark_notetaker import BenchmarkNotetaker

root = Path(sys.argv[1]).resolve()
db_path = Path(sys.argv[2]).resolve()
assert Path(module.__file__).resolve().is_relative_to(root / "src")
terms = "anchor bamboo cobalt dagger enamel fleece garnet handle insect jungle kennel lizard".split()
assert len(terms) > 8 and len({len(term) for term in terms}) == 1
notetaker = BenchmarkNotetaker(db_path=db_path)
assert notetaker._fts_enabled, "This regression must exercise real FTS"
for index, term in enumerate(terms):
    notetaker.write(
        user_query=" ".join([term] * 3),
        assistant_response="",
        summary="",
        thread_id=f"source-{index}",
        metadata={"session_id": f"session-{index}", "timestamp": "2024-01-01"},
    )
rankings = {}
for name, keywords, full_query in [
    ("keywords", terms, " ".join(terms)),
    ("full_query", ["__FULL_QUERY__"], " ".join(terms)),
    ("control_one_term", ["cobalt"], "cobalt"),
]:
    rows = notetaker.search(
        keywords, full_query=full_query, limit=8,
        scope_filters={"use_hybrid_rerank": False},
    )
    assert rows and all(row.get("_source") == "memory_log" for row in rows)
    rankings[name] = [{"id": row["id"], "score": row["score"]} for row in rows]
print(json.dumps({"module_file": str(Path(module.__file__).resolve()), "fts_enabled": notetaker._fts_enabled, "rankings": rankings}, sort_keys=True))
"""


def _run_hash_seed_probe(root: Path, db_path: Path, seed: int) -> dict:
    env = {key: value for key, value in os.environ.items() if not key.startswith("MASE_")}
    env.update({
        "PYTHONHASHSEED": str(seed),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root)]),
        "MASE_DB_PATH": str(db_path),
        "MASE_MEMORY_DIR": str(db_path.parent),
        "MASE_ALLOW_CLOUD_MODELS": "0",
        "MASE_LOCAL_ONLY_MODELS": "1",
        "HF_HUB_OFFLINE": "1",
        "HF_DATASETS_OFFLINE": "1",
    })
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", _PROBE, str(root), str(db_path)],
        cwd=root, env=env, text=True, encoding="utf-8", capture_output=True,
        check=True, timeout=60,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_primary_term_ties_across_process_hash_seeds(tmp_path):
    root = Path(__file__).resolve().parents[1]
    probes = [
        _run_hash_seed_probe(root, tmp_path / f"seed-{seed}.sqlite3", seed)
        for seed in (0, 1, 42)
    ]
    assert all(probe["fts_enabled"] for probe in probes)
    assert all(probe["rankings"] == probes[0]["rankings"] for probe in probes[1:])
    # A one-word control guards against a failure in the isolated DB fixture.
    assert len(probes[0]["rankings"]["control_one_term"]) == 1
