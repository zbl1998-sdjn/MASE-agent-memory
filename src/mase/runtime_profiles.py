"""Explicit runtime profiles and a machine-readable capability manifest.

Profiles only supply defaults.  An environment variable set by the operator
always wins, and no profile is activated unless ``MASE_RUNTIME_PROFILE`` is
explicitly set (or a caller explicitly asks :func:`apply_runtime_profile`).
"""
from __future__ import annotations

import os
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_RUNTIME_PROFILE = "safe_local"
_TRUE_VALUES = {"1", "true", "yes", "on", "hybrid", "replace"}


@dataclass(frozen=True)
class RuntimeProfile:
    """Named set of opt-in environment defaults."""

    name: str
    description: str
    defaults: Mapping[str, str]


_SAFE_DEFAULTS = {
    "MASE_ALLOW_CLOUD_MODELS": "0",
    "MASE_GOVERNANCE_DUAL_WRITE": "0",
    "MASE_GOVERNED_READ_PATH": "0",
    "MASE_EVIDENCE_PACK_INJECTION": "0",
    "MASE_WRITE_TIME_EXTRACTION": "0",
    "MASE_HYBRID_RECALL": "0",
    "MASE_SEMANTIC_DISCOVERY": "0",
    "MASE_EVENT_SEMANTIC_RECALL": "0",
    "MASE_SEMANTIC_VERIFIER": "0",
    "MASE_MULTIPASS": "0",
    "MASE_LLM_JUDGE_RECALL": "0",
}

RUNTIME_PROFILES: dict[str, RuntimeProfile] = {
    "safe_local": RuntimeProfile(
        name="safe_local",
        description="Compatibility-first local profile; advanced paths remain disabled.",
        defaults=_SAFE_DEFAULTS,
    ),
    "governed_local": RuntimeProfile(
        name="governed_local",
        description="Local governed writes and hybrid Evidence Pack reads.",
        defaults={
            **_SAFE_DEFAULTS,
            "MASE_GOVERNANCE_DUAL_WRITE": "1",
            "MASE_GOVERNED_READ_PATH": "1",
            "MASE_EVIDENCE_PACK_INJECTION": "hybrid",
            "MASE_WRITE_TIME_EXTRACTION": "1",
            "MASE_HYBRID_RECALL": "1",
        },
    ),
    "semantic_local": RuntimeProfile(
        name="semantic_local",
        description="Governed local profile with semantic and multipass retrieval enabled.",
        defaults={
            **_SAFE_DEFAULTS,
            "MASE_GOVERNANCE_DUAL_WRITE": "1",
            "MASE_GOVERNED_READ_PATH": "1",
            "MASE_EVIDENCE_PACK_INJECTION": "hybrid",
            "MASE_WRITE_TIME_EXTRACTION": "1",
            "MASE_HYBRID_RECALL": "1",
            "MASE_SEMANTIC_DISCOVERY": "1",
            "MASE_EVENT_SEMANTIC_RECALL": "1",
            "MASE_SEMANTIC_VERIFIER": "1",
            "MASE_MULTIPASS": "1",
            "MASE_LLM_JUDGE_RECALL": "1",
        },
    ),
    "server": RuntimeProfile(
        name="server",
        description="Server-side governed defaults without claiming enterprise infrastructure readiness.",
        defaults={
            **_SAFE_DEFAULTS,
            "MASE_ENTERPRISE_MODE": "1",
            "MASE_GOVERNANCE_DUAL_WRITE": "1",
            "MASE_GOVERNED_READ_PATH": "1",
            "MASE_EVIDENCE_PACK_INJECTION": "hybrid",
            "MASE_WRITE_TIME_EXTRACTION": "1",
            "MASE_HYBRID_RECALL": "1",
            "MASE_STRUCTURED_LOG": "1",
            "MASE_AUDIT_MARKDOWN": "0",
        },
    ),
}

_FEATURES: dict[str, tuple[str, str]] = {
    "governance_dual_write": ("MASE_GOVERNANCE_DUAL_WRITE", "src/mase/governance/write_facade.py"),
    "governed_read_path": ("MASE_GOVERNED_READ_PATH", "src/mase/governance/write_facade.py"),
    "evidence_pack_injection": ("MASE_EVIDENCE_PACK_INJECTION", "src/mase/engine.py"),
    "write_time_extraction": ("MASE_WRITE_TIME_EXTRACTION", "src/mase/governance/event_projection.py"),
    "hybrid_recall": ("MASE_HYBRID_RECALL", "src/mase/hybrid_recall.py"),
    "semantic_discovery": ("MASE_SEMANTIC_DISCOVERY", "src/mase/governance/semantic_discovery.py"),
    "event_semantic_recall": ("MASE_EVENT_SEMANTIC_RECALL", "src/mase/event_semantic_recall.py"),
    "semantic_verifier": ("MASE_SEMANTIC_VERIFIER", "src/mase/governance/claim_verifier.py"),
    "multipass_retrieval": ("MASE_MULTIPASS", "src/mase/multipass_retrieval.py"),
    "llm_judge_recall": ("MASE_LLM_JUDGE_RECALL", "src/mase/relevance_judge.py"),
}

_COMPONENTS: dict[str, tuple[str, str]] = {
    "event_memory": ("implemented", "mase_tools/memory/db_core.py"),
    "memory_governance": ("implemented", "src/mase/governance/fact_store.py"),
    "multimodal_ingestion": ("implemented", "src/mase/multimodal/ingest.py"),
    "hierarchical_document_index": ("implemented", "src/mase/hierarchical_document.py"),
    "bitemporal_graph_lite": ("implemented", "src/mase/governance/temporal_graph.py"),
    "longmemeval_v2_adapter": ("adapter_only", "benchmarks/longmemeval_v2_adapter.py"),
}


def resolve_runtime_profile(
    *,
    environ: Mapping[str, str] | None = None,
    requested: str | None = None,
) -> RuntimeProfile:
    """Resolve a profile without mutating the supplied environment."""
    source = os.environ if environ is None else environ
    name = str(requested or source.get("MASE_RUNTIME_PROFILE") or DEFAULT_RUNTIME_PROFILE).strip()
    try:
        return RUNTIME_PROFILES[name]
    except KeyError as exc:
        choices = ", ".join(sorted(RUNTIME_PROFILES))
        raise ValueError(f"unknown MASE runtime profile {name!r}; choose one of: {choices}") from exc


def apply_runtime_profile(
    *,
    environ: MutableMapping[str, str] | None = None,
    requested: str | None = None,
) -> dict[str, Any]:
    """Apply profile defaults while preserving every explicit environment value."""
    target = os.environ if environ is None else environ
    profile = resolve_runtime_profile(environ=target, requested=requested)
    sources: dict[str, str] = {}
    target.setdefault("MASE_RUNTIME_PROFILE", profile.name)
    for key, value in profile.defaults.items():
        if key in target:
            sources[key] = "environment"
        else:
            target[key] = value
            sources[key] = "profile"
    return {"profile": profile.name, "sources": sources}


def activate_runtime_profile_from_env() -> dict[str, Any] | None:
    """Activate only when the operator explicitly selected a profile."""
    if not str(os.environ.get("MASE_RUNTIME_PROFILE") or "").strip():
        return None
    return apply_runtime_profile()


def _enabled(raw: str | None) -> bool:
    return str(raw or "").strip().lower() in _TRUE_VALUES


def build_capability_manifest(
    *,
    environ: Mapping[str, str] | None = None,
    profile: str | None = None,
) -> dict[str, Any]:
    """Return effective capabilities with code evidence and honest limitations."""
    simulated = dict(os.environ if environ is None else environ)
    explicitly_selected = bool(profile or simulated.get("MASE_RUNTIME_PROFILE"))
    application = apply_runtime_profile(environ=simulated, requested=profile)
    selected = RUNTIME_PROFILES[application["profile"]]
    root = Path(__file__).resolve().parents[2]
    features: dict[str, dict[str, Any]] = {}
    for name, (env_name, evidence) in _FEATURES.items():
        raw = simulated.get(env_name)
        features[name] = {
            "enabled": _enabled(raw),
            "value": raw,
            "environment_variable": env_name,
            "source": application["sources"].get(env_name, "environment"),
            "evidence": evidence,
            "evidence_exists": (root / evidence).is_file(),
        }
    components = {
        name: {
            "status": status,
            "evidence": evidence,
            "evidence_exists": (root / evidence).is_file(),
        }
        for name, (status, evidence) in _COMPONENTS.items()
    }
    return {
        "schema_version": "mase.capabilities.v1",
        "runtime_profile": {
            "name": selected.name,
            "description": selected.description,
            "explicitly_selected": explicitly_selected,
        },
        "features": features,
        "components": components,
        "providers": {
            "ollama": {"status": "implemented", "evidence": "src/mase/model_providers.py"},
            "openai_compatible": {"status": "implemented", "evidence": "src/mase/model_providers.py"},
            "anthropic": {"status": "implemented", "evidence": "src/mase/model_providers.py"},
            "llama_cpp": {
                "status": "not_implemented",
                "evidence": "src/mase/model_providers.py:_call_llama_cpp",
            },
        },
        "production_boundary": "local_full_gate_required; external production evidence remains separate",
    }


__all__ = [
    "DEFAULT_RUNTIME_PROFILE",
    "RUNTIME_PROFILES",
    "RuntimeProfile",
    "activate_runtime_profile_from_env",
    "apply_runtime_profile",
    "build_capability_manifest",
    "resolve_runtime_profile",
]
