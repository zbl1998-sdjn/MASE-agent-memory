from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_capability_document_is_the_runtime_authority() -> None:
    text = (ROOT / "docs" / "CAPABILITIES.md").read_text(encoding="utf-8")

    assert "python -m mase capabilities" in text
    assert "LongMemEval-V2 adapter" in text
    assert "does not constitute a benchmark score" in text
    assert "not_implemented" in text
    assert "PENDING_EXTERNAL" in text


def test_config_profiles_separate_runtime_and_benchmark_meanings() -> None:
    text = (ROOT / "docs" / "CONFIG_PROFILES.md").read_text(encoding="utf-8")

    assert "Benchmark lineage profiles" in text
    assert "Runtime profiles" in text
    assert "MASE_RUNTIME_PROFILE" in text
