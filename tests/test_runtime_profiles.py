from __future__ import annotations

import json

from mase import __main__ as mase_main
from mase.runtime_profiles import (
    apply_runtime_profile,
    build_capability_manifest,
    resolve_runtime_profile,
)


def test_profile_defaults_do_not_override_explicit_environment() -> None:
    environ = {
        "MASE_RUNTIME_PROFILE": "semantic_local",
        "MASE_MULTIPASS": "0",
    }

    report = apply_runtime_profile(environ=environ)

    assert report["profile"] == "semantic_local"
    assert environ["MASE_MULTIPASS"] == "0"
    assert environ["MASE_SEMANTIC_DISCOVERY"] == "1"
    assert report["sources"]["MASE_MULTIPASS"] == "environment"
    assert report["sources"]["MASE_SEMANTIC_DISCOVERY"] == "profile"


def test_safe_local_is_the_non_mutating_default() -> None:
    environ: dict[str, str] = {}
    profile = resolve_runtime_profile(environ=environ)

    assert profile.name == "safe_local"
    assert environ == {}


def test_capability_manifest_reports_evidence_and_known_limitations() -> None:
    manifest = build_capability_manifest(environ={"MASE_RUNTIME_PROFILE": "governed_local"})

    assert manifest["schema_version"] == "mase.capabilities.v1"
    assert manifest["runtime_profile"]["name"] == "governed_local"
    assert manifest["features"]["governed_read_path"]["enabled"] is True
    assert manifest["components"]["memory_governance"]["status"] == "implemented"
    assert manifest["providers"]["llama_cpp"]["status"] == "not_implemented"


def test_capabilities_cli_outputs_json(capsys) -> None:
    assert mase_main.main(["capabilities", "--profile", "safe_local"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["runtime_profile"]["name"] == "safe_local"
