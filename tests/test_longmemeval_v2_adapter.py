from __future__ import annotations

from pathlib import Path

from benchmarks.longmemeval_v2_adapter import MASELongMemEvalV2Memory


def test_lme_v2_adapter_accepts_official_public_trajectory_shape(tmp_path: Path) -> None:
    memory = MASELongMemEvalV2Memory(
        {"workspace_dir": str(tmp_path / "workspace"), "top_k": 4, "max_context_chars": 6000}
    )
    memory.insert(
        {
            "id": "trajectory-1",
            "goal": "Deploy the service",
            "outcome": "success",
            "start_url": "https://example.test/start",
            "states": [
                {
                    "step": 0,
                    "url": "https://example.test/deploy",
                    "action": "open deployment settings",
                    "thought": "Find the environment relay",
                    "accessibility_tree": "Deployment relay: Juniper-7",
                    "screenshot": "screenshots/trajectory-1/0.png",
                }
            ],
        }
    )

    context = memory.query("Which relay is used for deployment?")

    assert context and context[0]["type"] == "text"
    assert "Juniper-7" in context[0]["value"]
    metadata = memory.post_query_hook(query="Which relay?", query_image=None, memory_context=context)
    assert metadata and metadata["trajectory_count"] == 1
    assert metadata["evidence_items"] >= 1


def test_lme_v2_adapter_persists_backend(tmp_path: Path) -> None:
    memory = MASELongMemEvalV2Memory({"workspace_dir": str(tmp_path / "live")})
    memory.insert(
        {
            "id": "trajectory-2",
            "metadata": {"original_goal": "Recover the service"},
            "outcome": "success",
            "content": [
                {
                    "step": 0,
                    "url": "https://example.test/recovery",
                    "action": "open snapshot panel",
                    "thoughts": "Use the verified snapshot",
                    "observation": {
                        "text": "The verified snapshot is Alder-4.",
                        "screenshot": "screenshots/trajectory-2/0.png",
                    },
                }
            ],
        }
    )
    saved = tmp_path / "saved"
    memory.save_memory(saved)

    restored = MASELongMemEvalV2Memory({"workspace_dir": str(tmp_path / "restored")})
    restored._load_backend(saved)

    assert restored.workspace_dir == saved.resolve()
    assert "Alder-4" in restored.query("Which snapshot is verified?")[0]["value"]
