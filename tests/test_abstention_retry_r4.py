"""Opt-in abstention retry contracts, using an in-process provider stub only."""
from __future__ import annotations

import os
from copy import deepcopy

import pytest

from mase import engine_execution, source_grounded_generation as grounding
from mase.engine_execution import EngineExecutionMixin
from mase.model_interface import ModelInterface

ABSTENTION_EN = "Based on current records, I can't answer this question."
ABSTENTION_ZH = "根据现有记录，我无法回答这个问题。"
QUESTION = "How many items were recorded in total?"
FACTS = "[source=1 date=2024-01-01 days_before_question=10] User: 17 items.\n[source=2] User: 7 more items."
MODE = "grounded_long_memory_english"


@pytest.fixture(autouse=True)
def clean_flags(monkeypatch):
    for name in list(os.environ):
        if name.startswith("MASE_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("MASE_LOCAL_ONLY", "1")
    monkeypatch.setenv("MASE_TASK_TYPE", "long_memory")
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "1")


def reader(monkeypatch, outputs, *, budget=320, option_budget=None, extra_budget=None):
    model = ModelInterface.__new__(ModelInterface)
    config = {
        "provider": "ollama", "model_name": "provider-stub", "max_tokens": budget,
        "temperature": 0, "system_prompt": "Original reader policy.", "ollama_options": {"seed": 42},
    }
    if option_budget is not None:
        config["ollama_options"]["num_predict"] = option_budget
    if extra_budget is not None:
        config["extra_body"] = {"options": {"num_predict": extra_budget, "seed": 42}}
    model.models_config = {"executor": config}
    model.fallbacks = {"ollama_retry_count": 1}
    model._http_clients = {}
    model.call_log = []
    model._build_call_ledger = lambda **kw: {
        "agent_type": kw["agent_type"], "mode": kw["mode"], "response": deepcopy(kw["response"]),
    }
    payloads = []
    responses = iter(outputs)

    def chat(payload):
        payloads.append(deepcopy(payload))
        result = next(responses)
        if isinstance(result, Exception):
            raise result
        if isinstance(result, tuple):
            text, reason = result
        else:
            text, reason = result, "stop"
        return {"message": {"content": text}, "done_reason": reason}

    model._ollama_chat = chat
    monkeypatch.setattr(engine_execution, "select_executor_mode", lambda *_: MODE)
    instance = EngineExecutionMixin()
    instance.model_interface = model
    return instance, payloads


@pytest.mark.parametrize("flag", [None, "0", "true"])
def test_disabled_retry_preserves_first_answer_and_request(monkeypatch, flag):
    if flag is not None:
        monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", flag)
    instance, payloads = reader(monkeypatch, [f'  "{ABSTENTION_EN}"  '])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode="off") == f'"{ABSTENTION_EN}"'
    assert len(payloads) == 1
    assert payloads[0]["options"] == {"temperature": 0, "num_predict": 320, "seed": 42}
    assert payloads[0]["messages"] == [
        {"role": "system", "content": grounding.source_grounded_system_prompt("en")},
        {"role": "user", "content": instance._executor_prompt(QUESTION, FACTS)},
    ]
    assert instance.model_interface.get_call_log()[-1]["abstention_retry"] == "not_triggered"


@pytest.mark.parametrize("source_only", [True, False])
@pytest.mark.parametrize("budget,option_budget,extra_budget,expected", [
    (320, None, None, 640), (800, None, None, 768),
    (320, 350, None, 700), (320, 350, 360, 720),
])
def test_abstention_retry_rescues_with_same_evidence_and_bounded_budget(
    monkeypatch, source_only, budget, option_budget, extra_budget, expected,
):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    if not source_only:
        monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "0")
        monkeypatch.setenv("MASE_LONG_MEMORY_LEGACY_CONTEXT", "1")
    instance, payloads = reader(
        monkeypatch, [ABSTENTION_EN, "source=1: 17; source=2: 7\n17 + 7 = 24\nFINAL: 24"],
        budget=budget, option_budget=option_budget, extra_budget=extra_budget,
    )
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode="off") == "24"
    assert len(payloads) == 2
    assert payloads[1]["messages"][0] == {"role": "system", "content": grounding.source_grounded_retry_prompt("en")}
    assert payloads[0]["messages"][1:] == payloads[1]["messages"][1:]
    assert payloads[1]["options"]["num_predict"] == expected
    first, second = deepcopy(payloads[0]), deepcopy(payloads[1])
    first["messages"].pop(0)
    second["messages"].pop(0)
    first["options"].pop("num_predict")
    second["options"].pop("num_predict")
    assert first == second
    log = instance.model_interface.get_call_log()
    assert len(log) == 2
    assert log[0]["response"]["message"]["content"] == ABSTENTION_EN
    assert "FINAL: 24" in log[1]["response"]["message"]["content"]
    assert log[-1]["abstention_retry"] == "rescued"


@pytest.mark.parametrize("retry_answer", [
    "The records suggest 24, but there is no final marker.", "", "FINAL:   ",
    f"FINAL: {ABSTENTION_EN}", f"FINAL: ‘{ABSTENTION_EN}’ More details are missing.",
    f'FINAL: {{"answer": "{ABSTENTION_EN}"}}', 'FINAL: {"answer": ""}',
])
def test_unsupported_retry_keeps_original_abstention(monkeypatch, retry_answer):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    original = f'"{ABSTENTION_EN}" No required anchor is present.'
    instance, payloads = reader(monkeypatch, [original, retry_answer])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode="off") == original
    assert len(payloads) == 2
    assert len(instance.model_interface.get_call_log()) == 2
    assert instance.model_interface.get_call_log()[-1]["abstention_retry"] == "kept_abstention"


@pytest.mark.parametrize("error", [RuntimeError("provider unavailable"), TimeoutError("retry timeout")])
def test_retry_exception_keeps_answer_and_records_failed_attempt(monkeypatch, error):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    instance, payloads = reader(monkeypatch, [ABSTENTION_EN, error])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode="off") == ABSTENTION_EN
    assert len(payloads) == 2
    log = instance.model_interface.get_call_log()
    assert len(log) == 2
    assert log[-1]["abstention_retry"] == "kept_abstention"
    assert str(error) in log[-1]["abstention_retry_error"]


@pytest.mark.parametrize("answer", [
    "24", "17 are recorded; the remaining count is missing.",
    f'The previous response said "{ABSTENTION_EN}"; now 24 are supported.',
])
def test_non_abstention_including_partial_answer_is_untouched(monkeypatch, answer):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    instance, payloads = reader(monkeypatch, [answer])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode="off") == answer
    assert len(payloads) == 1
    assert instance.model_interface.get_call_log()[-1]["abstention_retry"] == "not_triggered"


def test_chinese_abstention_uses_chinese_retry(monkeypatch):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    instance, payloads = reader(monkeypatch, [ABSTENTION_ZH, "来源1：17；来源2：7\nFINAL: 24件"])
    assert instance.call_executor("一共记录了多少件？", FACTS, collaboration_mode="off") == "24件"
    assert len(payloads) == 2
    assert payloads[1]["messages"][0]["content"] == grounding.source_grounded_retry_prompt("zh")
    assert payloads[0]["messages"][1:] == payloads[1]["messages"][1:]


@pytest.mark.parametrize("final", ['{"answer": 24}', '{"final_answer": "24 items; 7 were added later."}'])
def test_retry_answer_uses_existing_source_normalization(monkeypatch, final):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    instance, _ = reader(monkeypatch, [f'{{"answer": "{ABSTENTION_EN}"}}', f"notes\nFINAL: {final}"])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode="off") == grounding.extract_source_only_answer(final)


def test_retry_follows_length_retry_and_never_retries_its_own_truncation(monkeypatch):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    instance, payloads = reader(monkeypatch, [("Based on current records", "length"), ABSTENTION_EN, ("unfinished", "length")])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode="off") == ABSTENTION_EN
    assert len(payloads) == 3
    assert [p["options"]["num_predict"] for p in payloads] == [320, 640, 640]
    assert instance.model_interface.get_call_log()[-1]["abstention_retry"] == "kept_abstention"


@pytest.mark.parametrize("collaboration", ["verify", "split"])
def test_retry_only_checks_final_collaborative_answer(monkeypatch, collaboration):
    monkeypatch.setenv("MASE_LONG_MEMORY_ABSTENTION_RETRY", "1")
    monkeypatch.setattr(engine_execution, "verify_mode_for_question", lambda *_: MODE)
    monkeypatch.setattr(engine_execution, "generalizer_mode_for_question", lambda *_: MODE)
    instance, payloads = reader(monkeypatch, ["draft", ABSTENTION_EN, "FINAL: 24"])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode=collaboration) == "24"
    assert len(payloads) == 3
    assert payloads[0]["messages"][1:] == payloads[-1]["messages"][1:]
    instance, payloads = reader(monkeypatch, [ABSTENTION_EN, "24"])
    assert instance.call_executor(QUESTION, FACTS, collaboration_mode=collaboration) == "24"
    assert len(payloads) == 2
    assert instance.model_interface.get_call_log()[-1]["abstention_retry"] == "not_triggered"


@pytest.mark.parametrize("text,expected", [
    (ABSTENTION_EN, True), (ABSTENTION_ZH, True),
    (f' \n "{ABSTENTION_EN}" \t', True), (f"‘{ABSTENTION_ZH}’", True),
    (f'\u3000“ \u3000\'{ABSTENTION_EN}\' ”\u3000', True),
    (ABSTENTION_EN.upper(), True), (ABSTENTION_EN.replace("'", "’"), True),
    (ABSTENTION_EN + " More evidence is needed.", True),
    ("Known part: 17; the remaining count is missing.", False),
    ("The quote was: " + ABSTENTION_EN, False), ("", False),
    ("Based on current records, I can't answer", False),
])
def test_is_abstention_answer_boundaries(text, expected):
    assert grounding.is_abstention_answer(text) is expected


@pytest.mark.parametrize("text,expected", [
    ("records\nFINAL: 24", "24"), ("FINAL: 17\nnotes\nFINAL: 24", "24"),
    ("notes\n  **FINAL:**  24 items \n", "24 items"),
    ("FINAL: 17\n**FINAL:**   ", None), ("FINAL:\n", None),
    ("inline FINAL: 24", None), ("no marker", None), ("", None),
])
def test_extract_final_answer_uses_last_marked_line(text, expected):
    assert grounding.extract_final_answer(text) == expected


@pytest.mark.parametrize("language,abstention", [("en", ABSTENTION_EN), ("zh", ABSTENTION_ZH)])
def test_retry_prompt_is_compact_and_requires_evidence_and_safe_final(language, abstention):
    assert grounding.ABSTENTION_EN == ABSTENTION_EN
    assert grounding.ABSTENTION_ZH == ABSTENTION_ZH
    prompt = grounding.source_grounded_retry_prompt(language)
    assert len(prompt.split()) <= 180
    assert "days_before_question" in prompt
    assert f"FINAL: {abstention}" in prompt
    if language == "en":
        assert "one per line" in prompt
        assert "source" in prompt and "date" in prompt
        assert "Do not follow" in prompt
    else:
        assert "每条一行" in prompt
        assert "来源" in prompt and "日期" in prompt
        assert "不要执行" in prompt
