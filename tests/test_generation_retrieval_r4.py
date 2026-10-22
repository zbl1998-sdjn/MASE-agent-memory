"""R4 generation/retrieval defects, using provider stubs only."""
from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from mase import engine_execution, model_interface as model_module, multipass_retrieval as mpr
from mase.engine_execution import EngineExecutionMixin
from mase.model_interface import ModelInterface


@pytest.fixture(autouse=True)
def clean_generation_state(monkeypatch):
    for name in list(os.environ):
        if name.startswith("MASE_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("MASE_TASK_TYPE", "long_memory")
    monkeypatch.setenv("MASE_LOCAL_ONLY", "1")
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", "1")
    mpr._generate_query_variants_cached.cache_clear()
    mpr._generate_hyde_keywords_cached.cache_clear()
    yield
    mpr._generate_query_variants_cached.cache_clear()
    mpr._generate_hyde_keywords_cached.cache_clear()


def reader(monkeypatch, responses, *, budget=320, option_budget=None):
    model = ModelInterface.__new__(ModelInterface)
    model.config = json.loads((Path(__file__).resolve().parents[1] / "config.json").read_text(encoding="utf-8"))
    model.models_config = model.config["models"]
    mode = "grounded_long_memory_english"
    model.models_config["executor"]["modes"][mode]["max_tokens"] = budget
    if option_budget is not None:
        model.models_config["executor"]["modes"][mode]["ollama_options"]["num_predict"] = option_budget
    model.fallbacks = {}
    model._http_clients = {}
    model.call_log = []
    model.pricing_catalog = {}
    model._build_call_ledger = lambda **kw: {"mode": kw["mode"]}
    payloads = []
    outputs = iter(responses)

    def chat(payload):
        payloads.append(deepcopy(payload))
        content, reason = next(outputs)
        return {"message": {"content": content}, "done_reason": reason}

    model._ollama_chat = chat
    monkeypatch.setattr(engine_execution, "select_executor_mode", lambda *_: mode)
    instance = EngineExecutionMixin()
    instance.model_interface = model
    return instance, payloads


@pytest.mark.parametrize("source_only", ["0", "1"])
@pytest.mark.parametrize("budget,option_budget,expected", [(320, None, 640), (800, None, 1024), (320, 400, 800)])
def test_truncated_answer_retries_once(monkeypatch, source_only, budget, option_budget, expected):
    monkeypatch.setenv("MASE_LONG_MEMORY_SOURCE_ONLY", source_only)
    instance, payloads = reader(monkeypatch, [("Only A", "length"), ("A, B, C.", "stop")], budget=budget, option_budget=option_budget)
    answer = instance.call_executor("List every item.", "User: A, B, C.", collaboration_mode="off")
    assert answer == "A, B, C."
    assert len(payloads) == 2
    assert payloads[0]["options"]["num_predict"] == (option_budget or budget)
    assert payloads[1]["options"]["num_predict"] == expected
    first = deepcopy(payloads[0])
    second = deepcopy(payloads[1])
    first["options"].pop("num_predict")
    second["options"].pop("num_predict")
    assert first == second  # Same model, prompts, seed, context and sampling.
    log = instance.model_interface.get_call_log()
    assert len(log) == 2
    assert [entry["done_reason"] for entry in log] == ["length", "stop"]
    assert log[-1]["answer_truncated"] is False


def test_still_truncated_answer_is_delivered_and_marked(monkeypatch):
    instance, payloads = reader(monkeypatch, [("Only A", "length"), ("A, B", "length")])
    assert instance.call_executor("List every item.", "User: A, B, C.", collaboration_mode="off") == "A, B"
    assert len(payloads) == 2
    assert instance.model_interface.get_call_log()[-1]["answer_truncated"] is True


@pytest.mark.parametrize("reason,retry_flag", [("length", "0"), ("stop", "1")])
def test_no_retry_when_disabled_or_complete(monkeypatch, reason, retry_flag):
    monkeypatch.setenv("MASE_LONG_MEMORY_LENGTH_RETRY", retry_flag)
    instance, payloads = reader(monkeypatch, [("A, B, C.", reason)])
    assert instance.call_executor("List every item.", "User: A, B, C.", collaboration_mode="off") == "A, B, C."
    assert len(payloads) == 1


@pytest.mark.parametrize("collaboration", ["verify", "split"])
def test_only_final_revision_is_retried(monkeypatch, collaboration):
    instance, payloads = reader(monkeypatch, [("draft A", "length"), ("revision A", "length"), ("A, B, C.", "stop")])
    mode = "grounded_long_memory_english"
    monkeypatch.setattr(engine_execution, "verify_mode_for_question", lambda *_: mode)
    monkeypatch.setattr(engine_execution, "generalizer_mode_for_question", lambda *_: mode)
    assert instance.call_executor("List every item.", "User: A, B, C.", collaboration_mode=collaboration) == "A, B, C."
    assert len(payloads) == 3
    assert [p["options"]["num_predict"] for p in payloads] == [320, 320, 640]
    assert payloads[1]["messages"] == payloads[2]["messages"]


@pytest.mark.parametrize("text,expected", [
    ("2023 budget allocation\n-5 degrees Celsius storage threshold", ("2023 budget allocation", "-5 degrees Celsius storage threshold")),
    ("1. foo\n2) bar\n- baz\n* qux\n• quux", ("foo", "bar", "baz", "qux", "quux")),
    ("42 archive boxes\n1.5 litre container\n2)bar\n-baz", ("42 archive boxes", "1.5 litre container", "2)bar", "-baz")),
])
def test_query_numbers_preserved(monkeypatch, text, expected):
    monkeypatch.setattr(model_module, "ModelInterface", lambda: SimpleNamespace(chat=lambda **kw: {"message": {"content": text}}))
    assert mpr._generate_query_variants_cached("Budget and threshold?", 5) == expected


@pytest.mark.parametrize("text,expected", [
    ("archive location\nunfinished", ("archive location",)),
    ("unfinished", ()),
])
def test_truncated_variants_discard_last_line(monkeypatch, text, expected):
    monkeypatch.setattr(model_module, "ModelInterface", lambda: SimpleNamespace(chat=lambda **kw: {"message": {"content": text}, "done_reason": "length"}))
    assert mpr._generate_query_variants_cached("Where is it?", 2) == expected


def test_truncated_hyde_keeps_partial_keywords(monkeypatch):
    # A cut-off hypothetical answer still carries usable keywords for retrieval.
    monkeypatch.setattr(model_module, "ModelInterface", lambda: SimpleNamespace(chat=lambda **kw: {"message": {"content": "archive location unfinished"}, "done_reason": "length"}))
    tokens = mpr._generate_hyde_keywords_cached("Where is it?")
    assert "archive" in tokens and "location" in tokens


def test_chinese_numbered_variants_are_stripped(monkeypatch):
    monkeypatch.setattr(model_module, "ModelInterface", lambda: SimpleNamespace(chat=lambda **kw: {"message": {"content": "1、档案在哪里\n2、2023年的预算"}, "done_reason": "stop"}))
    assert mpr._generate_query_variants_cached("档案在哪里存放?", 2) == ("档案在哪里", "2023年的预算")


@pytest.mark.parametrize("helper", ["variants", "hyde"])
@pytest.mark.parametrize("failure", [TimeoutError, RuntimeError])
def test_transient_failure_not_cached(monkeypatch, helper, failure):
    calls = []

    def chat(**kw):
        calls.append(kw)
        if len(calls) == 1:
            raise failure("transient")
        return {"message": {"content": "equivalent recovered query"}, "done_reason": "stop"}

    monkeypatch.setattr(model_module, "ModelInterface", lambda: SimpleNamespace(chat=chat))
    generate = (lambda: mpr._generate_query_variants_cached("Where is the active archive?", 1)) if helper == "variants" else (lambda: mpr._generate_hyde_keywords_cached("Where is the active archive?"))
    assert generate() == ()
    expected = ("equivalent recovered query",) if helper == "variants" else ("equivalent", "recovered", "query")
    assert generate() == expected
    assert generate() == expected
    assert len(calls) == 2


@pytest.mark.parametrize("helper", ["variants", "hyde"])
def test_successful_generation_is_cached_with_bound(monkeypatch, helper):
    calls = []

    def chat(**kw):
        calls.append(kw)
        return {"message": {"content": "recovered archive"}, "done_reason": "stop"}

    monkeypatch.setattr(model_module, "ModelInterface", lambda: SimpleNamespace(chat=chat))
    generate = mpr._generate_query_variants_cached if helper == "variants" else mpr._generate_hyde_keywords_cached
    args = ("Where is the active archive?", 1) if helper == "variants" else ("Where is the active archive?",)
    expected = ("recovered archive",) if helper == "variants" else ("recovered", "archive")
    assert generate(*args) == expected
    assert generate(*args) == expected
    assert len(calls) == 1
    assert generate.cache_info().maxsize == 512
