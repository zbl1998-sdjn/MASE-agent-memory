"""Explicit collaboration preferences remain usable with source-only generation."""
from __future__ import annotations

import pytest

from mase.engine_execution import EngineExecutionMixin


@pytest.fixture(autouse=True)
def controlled_long_memory(monkeypatch):
    for name in (
        "MASE_LONG_MEMORY_SOURCE_ONLY", "MASE_LONG_MEMORY_LEGACY_CONTEXT",
        "MASE_QTYPE", "MASE_LONG_MEMORY_QTYPE",
        "MASE_LME_QTYPE_ROUTING", "MASE_LONG_MEMORY_QTYPE_ROUTING",
        "MASE_LME_VERIFY", "MASE_LONG_MEMORY_VERIFY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MASE_TASK_TYPE", "long_memory")
    monkeypatch.setattr("mase.engine_execution.select_executor_mode", lambda *_: "grounded_long_memory_english")
    monkeypatch.setattr("mase.engine_execution.verify_mode_for_question", lambda *_: "grounded_verify_english_reasoning")
    monkeypatch.setattr("mase.engine_execution.generalizer_mode_for_question", lambda *_: "grounded_long_memory_aggregate_generalizer_local_english")
    monkeypatch.setattr(
        "mase.engine_execution.build_reasoning_workspace",
        lambda *_: pytest.fail("Source-only collaboration selection must not infer a legacy workspace action"),
    )


class ConfiguredModel:
    def __init__(self, routing=None, outputs=("Final.",)):
        self.routing = {} if routing is None else routing
        self.outputs = iter(outputs)
        self.calls = []

    def get_agent_config(self, role):
        assert role == "executor"
        return {"routing": self.routing}

    def chat(self, agent_type, *, messages, mode, override_system_prompt=None):
        self.calls.append({
            "agent_type": agent_type,
            "messages": messages,
            "mode": mode,
            "override_system_prompt": override_system_prompt,
        })
        return {"message": {"content": next(self.outputs)}}


def reader(routing=None, outputs=("Final.",)):
    instance = EngineExecutionMixin()
    instance.model_interface = ConfiguredModel(routing, outputs)
    return instance


@pytest.mark.parametrize("source_flag", [None, "1"])
@pytest.mark.parametrize("qtype", ["single-session-preference", "multi-session"])
def test_default_clean_does_not_infer_collaboration_from_metadata(monkeypatch, source_flag, qtype):
    if source_flag is not None:
        monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", source_flag)
    monkeypatch.setenv("MASE_QTYPE", qtype)
    instance = reader()
    assert instance.call_executor("What was recorded?", "User: A source record.") == "Final."
    assert len(instance.model_interface.calls) == 1


@pytest.mark.parametrize("routing_flag", ["MASE_LME_QTYPE_ROUTING", "MASE_LONG_MEMORY_QTYPE_ROUTING"])
@pytest.mark.parametrize("qtype", ["single-session-preference", "multi-session"])
def test_explicit_qtype_opt_in_selects_split_without_legacy_extraction(monkeypatch, routing_flag, qtype):
    monkeypatch.setenv(routing_flag, "1")
    monkeypatch.setenv("MASE_QTYPE", qtype)
    instance = reader({"default_collaboration_mode": "off"}, ("Draft.", "Earlier A - current B."))
    assert instance.call_executor("What was recorded?", "User: Earlier A - current B.") == "Earlier A - current B."
    assert len(instance.model_interface.calls) == 2
    assert instance.model_interface.calls[-1]["mode"] == "grounded_long_memory_aggregate_generalizer_local_english"
    assert "candidate answer" in instance.model_interface.calls[-1]["override_system_prompt"]


@pytest.mark.parametrize("routing_flag", ["MASE_LME_QTYPE_ROUTING", "MASE_LONG_MEMORY_QTYPE_ROUTING"])
def test_explicit_qtype_off_keeps_one_call(monkeypatch, routing_flag):
    monkeypatch.setenv(routing_flag, "0")
    monkeypatch.setenv("MASE_QTYPE", "multi-session")
    instance = reader({"default_collaboration_mode": "off"})
    assert instance.call_executor("What was recorded?", "User: A source record.") == "Final."
    assert len(instance.model_interface.calls) == 1


@pytest.mark.parametrize("configured", ["verify", "split"])
@pytest.mark.parametrize("source_flag", [None, "1"])
def test_explicit_configuration_is_respected_with_clean_prompt(monkeypatch, configured, source_flag):
    if source_flag is not None:
        monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", source_flag)
    instance = reader({"default_collaboration_mode": configured}, ("Draft.", "Final with a necessary qualification."))
    answer = instance.call_executor(
        "What was recorded?", "User: A source record.",
        instruction_package="UNSUPPORTED_DERIVED_ANSWER",
    )
    assert answer == "Final with a necessary qualification."
    assert len(instance.model_interface.calls) == 2
    for call in instance.model_interface.calls:
        assert call["override_system_prompt"]
        assert "UNSUPPORTED_DERIVED_ANSWER" not in call["messages"][0]["content"]


@pytest.mark.parametrize("configured", ["verify", "split"])
def test_explicit_call_off_wins_over_configuration_and_qtype(monkeypatch, configured):
    monkeypatch.setenv("MASE_LME_QTYPE_ROUTING", "1")
    monkeypatch.setenv("MASE_QTYPE", "multi-session")
    instance = reader({"default_collaboration_mode": configured})
    assert instance.call_executor(
        "What was recorded?", "User: A source record.", collaboration_mode="off",
    ) == "Final."
    assert len(instance.model_interface.calls) == 1


def test_generic_off_alias_retains_precedence_over_legacy_on(monkeypatch):
    monkeypatch.setenv("MASE_LONG_MEMORY_QTYPE_ROUTING", "0")
    monkeypatch.setenv("MASE_LME_QTYPE_ROUTING", "1")
    monkeypatch.setenv("MASE_QTYPE", "multi-session")
    instance = reader()
    assert instance.call_executor("What was recorded?", "User: A source record.") == "Final."
    assert len(instance.model_interface.calls) == 1


def test_paired_profile_off_policy_stays_single_call(monkeypatch):
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "1")
    monkeypatch.setenv("MASE_LME_QTYPE_ROUTING", "0")
    monkeypatch.setenv("MASE_LME_VERIFY", "0")
    instance = reader({"default_collaboration_mode": "off"})
    assert instance.call_executor("What was recorded?", "User: A source record.") == "Final."
    assert len(instance.model_interface.calls) == 1
