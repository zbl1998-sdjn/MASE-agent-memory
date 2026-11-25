"""LongMemEval-V2 memory backend adapter for the official public harness.

The official benchmark supplies complete web-agent trajectories to ``insert``
and expects compact text/image evidence from ``query``.  This adapter indexes
each state in MASE's isolated SQLite/FTS store and returns an auditable fact
sheet.  It does not download the benchmark or claim a score.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from mase.benchmark_notetaker import BenchmarkNotetaker

try:  # Loaded inside the official LongMemEval-V2 repository.
    from memory_modules.memory import Memory as _MemoryBase
    from memory_modules.memory import register_memory
except ImportError:  # Standalone MASE tests and local adapter development.
    class _MemoryBase:  # type: ignore[no-redef]
        memory_type = ""

        def __init__(self, memory_params: dict[str, object]) -> None:
            self.memory_params = dict(memory_params)
            self._query_context: dict[str, object] = {}

        @property
        def memory_config(self) -> dict[str, object]:
            return {"memory_type": self.memory_type, "memory_params": self.memory_params}

        def get_query_context(self) -> dict[str, object]:
            return dict(self._query_context)

        def save_memory(self, output_dir: str | Path) -> None:
            path = Path(output_dir)
            path.mkdir(parents=True, exist_ok=True)
            (path / "memory_config.json").write_text(
                json.dumps(self.memory_config, indent=2, ensure_ascii=True) + "\n",
                encoding="utf-8",
            )
            self._save_backend(path)

    def register_memory(cls):  # type: ignore[no-untyped-def]
        return cls


_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,}|[\u4e00-\u9fff]{2,}")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _goal_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return " ".join(str(item).strip() for item in value if str(item).strip())
    return ""


@register_memory
class MASELongMemEvalV2Memory(_MemoryBase):
    """Official-harness-compatible MASE backend with isolated persistence."""

    memory_type = "mase"

    def __init__(self, memory_params: dict[str, object]) -> None:
        super().__init__(memory_params)
        allowed = {"workspace_dir", "top_k", "max_context_chars"}
        unexpected = sorted(set(memory_params) - allowed)
        _require(not unexpected, f"unexpected MASE LongMemEval-V2 params: {unexpected}")
        workspace_raw = memory_params.get("workspace_dir")
        _require(isinstance(workspace_raw, str) and workspace_raw.strip(), "workspace_dir must be a non-empty string")
        self.workspace_dir = Path(workspace_raw).expanduser().resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.top_k = int(memory_params.get("top_k", 8))
        self.max_context_chars = int(memory_params.get("max_context_chars", 24000))
        _require(self.top_k > 0, "top_k must be positive")
        _require(self.max_context_chars >= 1000, "max_context_chars must be at least 1000")
        self.db_path = self.workspace_dir / "mase-longmemeval-v2.sqlite3"
        self._manifest_path = self.workspace_dir / "trajectory_manifest.json"
        self._trajectory_ids = self._load_trajectory_ids()
        self._notetaker = BenchmarkNotetaker(db_path=self.db_path)
        self._last_query: dict[str, Any] = {"latency_seconds": 0.0, "evidence_items": 0}

    def _load_trajectory_ids(self) -> set[str]:
        if not self._manifest_path.is_file():
            return set()
        loaded = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        _require(isinstance(loaded, list), "trajectory manifest must be a list")
        return {str(item) for item in loaded}

    def _write_manifest(self) -> None:
        self._manifest_path.write_text(
            json.dumps(sorted(self._trajectory_ids), indent=2, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _states(trajectory: dict[str, object]) -> tuple[str, list[dict[str, Any]]]:
        public_states = trajectory.get("states")
        if isinstance(public_states, list) and public_states:
            return _goal_text(trajectory.get("goal")), [dict(item) for item in public_states if isinstance(item, dict)]
        content = trajectory.get("content")
        metadata = trajectory.get("metadata")
        _require(isinstance(content, list) and content, "trajectory states/content must be a non-empty list")
        _require(isinstance(metadata, dict), "legacy trajectory metadata must be an object")
        return _goal_text(metadata.get("original_goal")), [dict(item) for item in content if isinstance(item, dict)]

    @staticmethod
    def _state_text(state: dict[str, Any]) -> tuple[str, str, str, str]:
        observation = state.get("observation") if isinstance(state.get("observation"), dict) else {}
        text = state.get("accessibility_tree", state.get("text", observation.get("text")))
        action = state.get("action")
        thought = state.get("thought", state.get("thoughts"))
        url = state.get("url")
        _require(isinstance(text, str), "trajectory state must contain accessibility_tree/text/observation.text")
        _require(isinstance(url, str) and url.strip(), "trajectory state must contain a non-empty url")
        return str(action or ""), str(thought or ""), url, text

    def insert(self, trajectory: dict[str, object]) -> None:
        trajectory_id = trajectory.get("id")
        _require(isinstance(trajectory_id, str) and trajectory_id.strip(), "trajectory id must be a non-empty string")
        if trajectory_id in self._trajectory_ids:
            return
        goal, states = self._states(trajectory)
        _require(states, f"trajectory {trajectory_id} contains no usable states")
        outcome = str(trajectory.get("outcome") or "")
        for state_index, state in enumerate(states):
            action, thought, url, observation = self._state_text(state)
            step = state.get("step", state.get("state_index", state_index))
            summary = " | ".join(
                part
                for part in (
                    f"trajectory={trajectory_id}",
                    f"step={step}",
                    f"goal={goal}" if goal else "",
                    f"outcome={outcome}" if outcome else "",
                    f"url={url}",
                    f"action={action}" if action else "",
                    f"thought={thought}" if thought else "",
                )
                if part
            )
            self._notetaker.write(
                user_query="\n".join(part for part in (goal, action, thought) if part),
                assistant_response=observation,
                summary=summary,
                thread_id=trajectory_id,
                thread_label=goal or trajectory_id,
                metadata={"benchmark": "longmemeval-v2", "trajectory_id": trajectory_id, "step": step},
            )
        self._trajectory_ids.add(trajectory_id)
        self._write_manifest()

    def query(self, query: str, query_image: str | None = None) -> list[dict[str, str]]:
        del query_image
        started = time.perf_counter()
        terms = list(dict.fromkeys(match.group(0) for match in _WORD.finditer(str(query or ""))))
        hits = self._notetaker.search(terms or [query], full_query=query, limit=self.top_k)
        fact_sheet = self._notetaker.build_fact_sheet(hits, question=query)
        if not hits or fact_sheet == "无相关记忆。":
            context: list[dict[str, str]] = []
        else:
            context = [{"type": "text", "value": fact_sheet[: self.max_context_chars]}]
        self._last_query = {
            "latency_seconds": round(time.perf_counter() - started, 6),
            "evidence_items": len(hits),
        }
        return context

    def post_query_hook(
        self,
        *,
        query: str,
        query_image: str | None,
        memory_context: list[dict[str, str]],
    ) -> dict[str, object]:
        del query, query_image
        return {
            **self._last_query,
            "trajectory_count": len(self._trajectory_ids),
            "context_items": len(memory_context),
            "backend": "mase-sqlite-fts",
        }

    def _save_backend(self, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        with self._notetaker._connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(FULL)")
        shutil.copy2(self.db_path, output_dir / self.db_path.name)
        self._write_manifest()
        shutil.copy2(self._manifest_path, output_dir / self._manifest_path.name)

    def _load_backend(self, input_dir: Path) -> None:
        loaded_workspace = input_dir.resolve()
        source_db = loaded_workspace / self.db_path.name
        source_manifest = loaded_workspace / self._manifest_path.name
        _require(source_db.is_file(), f"missing saved MASE database: {source_db}")
        _require(source_manifest.is_file(), f"missing saved trajectory manifest: {source_manifest}")
        # Match the official backends: a loaded artifact becomes the active
        # workspace instead of copying into the build-time workspace path.
        self.workspace_dir = loaded_workspace
        self.db_path = source_db
        self._manifest_path = source_manifest
        self._trajectory_ids = self._load_trajectory_ids()
        self._notetaker = BenchmarkNotetaker(db_path=self.db_path)


__all__ = ["MASELongMemEvalV2Memory"]
