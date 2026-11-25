"""Regression coverage for scoped supplement recall and multipass context integrity."""
from __future__ import annotations

import json
import os

import pytest

from mase import event_semantic_recall as es
from mase import model_interface as mi_module
from mase import multipass_retrieval as mp
from mase import retrieval_pipeline as pipeline
from mase.benchmark_notetaker import BenchmarkNotetaker
from mase_tools.memory.db_core import add_memory_log


@pytest.fixture
def scoped_memory(tmp_path, monkeypatch):
    monkeypatch.setenv("MASE_DB_PATH", str(tmp_path / "synthetic.db"))
    monkeypatch.setenv("MASE_MEMORY_LAYOUT", "")
    monkeypatch.setenv("MASE_GOVERNED_READ_PATH", "0")
    monkeypatch.setenv("MASE_ALLOW_CLOUD_MODELS", "0")
    for flag in ("MASE_EVENT_SEMANTIC_RECALL", "MASE_LLM_JUDGE_RECALL"):
        monkeypatch.delenv(flag, raising=False)
    monkeypatch.setenv("MASE_EVENT_SEMANTIC_TOP_N", "20")
    bn = BenchmarkNotetaker()
    scope = {"tenant_id": "tenant-a", "workspace_id": "workspace-a", "visibility": "private"}
    ids = {}
    for name, content, overrides in [
        ("primary", "anchor result", {}),
        ("allowed", "allowed semantic evidence", {}),
        ("tenant", "tenant secret", {"tenant_id": "tenant-b"}),
        ("workspace", "workspace secret", {"workspace_id": "workspace-b"}),
        ("visibility", "visibility secret", {"visibility": "public"}),
        ("thread", "thread secret", {"thread_label": "beta"}),
        ("id_only", "id-only secret", {"thread_id": "alpha", "thread_label": "beta"}),
        ("superseded", "superseded secret", {}),
    ]:
        values = {**scope, "thread_label": "ALPHA", "thread_id": "room-one", **overrides}
        thread_id = values.pop("thread_id")
        ids[name] = add_memory_log(thread_id, "user", content, db_path=bn.db_path, **values)
    with bn._connect() as conn:
        conn.execute(
            "UPDATE memory_log SET superseded_at = '2026-01-01' WHERE id = ?",
            (ids["superseded"],),
        )
    return bn, scope, ids


def _record_model_inputs(monkeypatch):
    embedded: list[str] = []
    judged: list[str] = []

    def embed(texts, *, model=None):
        embedded.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    def judge(query, texts, **kwargs):
        judged.extend(texts)
        return [True] * len(texts)

    monkeypatch.setattr(es, "embed_texts", embed)
    monkeypatch.setattr("mase.relevance_judge.judge_relevance_batch", judge)
    return embedded, judged


@pytest.mark.parametrize("flag", ["MASE_EVENT_SEMANTIC_RECALL", "MASE_LLM_JUDGE_RECALL"])
def test_supplement_scope_applies_before_embedding_and_judging(scoped_memory, monkeypatch, flag):
    bn, scope, ids = scoped_memory
    monkeypatch.setenv(flag, "1")
    embedded, judged = _record_model_inputs(monkeypatch)

    rows = bn.search(["anchor"], full_query="semantic question", limit=1,
                     scope_filters=scope, thread_hint="alpha")

    assert [row["id"] for row in rows] == [ids["primary"], ids["allowed"]]
    assert embedded == ["allowed semantic evidence", "semantic question"]
    assert all("secret" not in text for text in judged)


@pytest.mark.parametrize("flag", ["MASE_EVENT_SEMANTIC_RECALL", "MASE_LLM_JUDGE_RECALL"])
def test_supplement_reread_rejects_out_of_scope_discovery_ids(scoped_memory, monkeypatch, flag):
    bn, scope, ids = scoped_memory
    monkeypatch.setenv(flag, "1")
    _embedded, judged = _record_model_inputs(monkeypatch)
    monkeypatch.setattr(es, "discover_events",
                        lambda query, **kwargs: [(value, 0.99) for key, value in ids.items() if key != "primary"])

    rows = bn.search(["anchor"], full_query="semantic question", limit=1,
                     scope_filters=scope, thread_hint="alpha")

    assert [row["id"] for row in rows] == [ids["primary"], ids["allowed"]]
    assert all("secret" not in text for text in judged)


def test_discovery_and_reread_preserve_explicit_scope_and_thread_semantics(scoped_memory, monkeypatch):
    bn, scope, ids = scoped_memory
    _record_model_inputs(monkeypatch)

    discovered = es.discover_events(
        "semantic question", db_path=bn.db_path, top_n=20, scope_filters=scope,
        thread_hint="alpha", thread_id="room-one",
    )
    fetched = pipeline._fetch_rows_by_ids(
        list(ids.values()), bn.db_path, scope_filters=scope, thread_hint="alpha", thread_id="room-one",
    )

    assert {row_id for row_id, _ in discovered} == {ids["primary"], ids["allowed"]}
    assert set(fetched) == {ids["primary"], ids["allowed"]}


def test_thread_hint_uses_unicode_lowercase_and_searchable_metadata(scoped_memory, monkeypatch):
    bn, scope, _ids = scoped_memory
    wanted = add_memory_log(
        "not-the-hint", "user", "unicode candidate", db_path=bn.db_path,
        topic_tokens='["ÜBERBLICK"]', **scope,
    )
    _record_model_inputs(monkeypatch)

    discovered = es.discover_events(
        "semantic question", db_path=bn.db_path, scope_filters=scope, thread_hint="überblick",
    )

    assert [row_id for row_id, _ in discovered] == [wanted]


@pytest.mark.parametrize("method", ["search", "fetch_records_by_topic"])
@pytest.mark.parametrize("limit", [0, -1])
def test_notetaker_limit_is_validated_before_any_search_work(scoped_memory, monkeypatch, method, limit):
    bn, _scope, _ids = scoped_memory

    def forbidden(*args, **kwargs):
        raise AssertionError("a nonpositive limit must not start retrieval")

    monkeypatch.setattr(bn, "_extract_terms", forbidden)
    call = (lambda: bn.search(["anchor"], full_query="question", limit=limit)) if method == "search" else (
        lambda: bn.fetch_records_by_topic("anchor", limit=limit)
    )
    if limit < 0:
        with pytest.raises(ValueError, match="limit"):
            call()
    else:
        assert call() == []


@pytest.mark.parametrize("limit", [0, -1])
def test_multipass_limit_is_validated_before_baseline_or_models(monkeypatch, limit):
    monkeypatch.setenv("MASE_MULTIPASS", "1")

    class ForbiddenNotetaker:
        def search(self, *args, **kwargs):
            raise AssertionError("a nonpositive limit must not start baseline")

    if limit < 0:
        with pytest.raises(ValueError, match="limit"):
            mp.multipass_search(ForbiddenNotetaker(), ["anchor"], "question", limit)
    else:
        assert mp.multipass_search(ForbiddenNotetaker(), ["anchor"], "question", limit) == []


@pytest.mark.parametrize("top_n", [0, -1])
def test_discovery_limit_is_validated_before_connection_or_model(monkeypatch, top_n):
    def forbidden(*args, **kwargs):
        raise AssertionError("a nonpositive top_n must not touch storage or models")

    monkeypatch.setattr(es, "get_connection", forbidden)
    monkeypatch.setattr(es, "embed_model_name", forbidden)
    if top_n < 0:
        with pytest.raises(ValueError, match="top_n"):
            es.discover_events("question", top_n=top_n)
    else:
        assert es.discover_events("question", top_n=top_n) == []


def _fact(key="budget", **overrides):
    return {
        "id": None, "_source": "entity_state", "category": "project", "entity_key": key,
        "entity_value": "100", "tenant_id": "a", "workspace_id": "w", "visibility": "private",
        "updated_at": "2026-01-01", "content": f"[FACT] project.{key}: 100", "score": 1,
        **overrides,
    }


def test_merge_deduplicates_fresh_dicts_of_the_same_fact_and_retains_best_score():
    first = _fact()
    rows = mp._merge_dedup([first], [{**first, "score": 5}])
    assert len(rows) == 1
    assert rows[0]["score"] == 5
    assert first["score"] == 1


@pytest.mark.parametrize("override", [
    {"tenant_id": "b"}, {"workspace_id": "other"}, {"visibility": "public"},
    {"category": "other"}, {"entity_key": "deadline"}, {"updated_at": "2026-02-01"},
    {"version": 2}, {"entity_value": "200"}, {"_source": "entity_state_history"},
])
def test_merge_preserves_distinct_fact_identity_and_version(override):
    assert len(mp._merge_dedup([_fact()], [_fact(**override)])) == 2


def test_merge_keeps_numeric_ids_separate_across_sources_and_scopes():
    row = {"id": 7, "_source": "memory_log", "tenant_id": "a", "score": 1}
    assert len(mp._merge_dedup(
        [row], [{**row, "_source": "entity_state_history"}], [{**row, "tenant_id": "b"}],
    )) == 3


def test_merge_has_stable_fallback_for_idless_content_without_collapsing_different_rows():
    first = {"content": "one", "summary": "same", "score": 1}
    rows = mp._merge_dedup([first], [{**first, "score": 2}], [{"content": "two", "summary": "same"}])
    assert len(rows) == 2
    assert rows[0]["score"] == 2


def test_rerank_safety_net_compares_fact_identity_instead_of_none(monkeypatch):
    monkeypatch.setenv("MASE_MULTIPASS", "1")
    monkeypatch.setenv("MASE_MULTIPASS_VARIANTS", "0")
    monkeypatch.setenv("MASE_MULTIPASS_HYDE", "0")
    monkeypatch.setenv("MASE_MULTIPASS_RERANK", "1")
    baseline = [_fact(key) for key in ("a", "b", "c", "d")]
    reranked = [_fact(key) for key in ("e", "f", "g", "h")]

    class Notetaker:
        def search(self, *args, **kwargs):
            return [dict(row) for row in baseline]

    monkeypatch.setattr(mp, "_rerank_cross_encoder", lambda *args: [dict(row) for row in reranked])
    rows = mp.multipass_search(Notetaker(), ["anchor"], "question", 4)
    assert [row["entity_key"] for row in rows] == ["a", "b", "e", "f"]


@pytest.fixture
def generation_config(tmp_path, monkeypatch):
    path = tmp_path / "models.json"
    path.write_text(json.dumps({"models": {"router": {"model_name": "modelAlpha"}}}), encoding="utf-8")
    monkeypatch.setenv("MASE_CONFIG_PATH", str(path))
    monkeypatch.setenv("MASE_QUERY_VARIANTS_MODE", "router")
    mp._generate_query_variants_cached.cache_clear()
    mp._generate_hyde_keywords_cached.cache_clear()
    yield path
    mp._generate_query_variants_cached.cache_clear()
    mp._generate_hyde_keywords_cached.cache_clear()


def test_variant_cache_does_not_cross_modes(generation_config, monkeypatch):
    calls = []

    class FakeMI:
        def chat(self, **kwargs):
            calls.append(kwargs["mode"])
            return {"content": f"variant {kwargs['mode']}"}

    monkeypatch.setattr(mi_module, "ModelInterface", FakeMI)
    assert mp._generate_query_variants_cached("question", 1) == ("variant router",)
    monkeypatch.setenv("MASE_QUERY_VARIANTS_MODE", "different")
    assert mp._generate_query_variants_cached("question", 1) == ("variant different",)
    assert calls == ["router", "different"]


@pytest.mark.parametrize("branch", ["variants", "hyde"])
def test_generation_cache_invalidates_config_changes_without_constructing_on_hits(
    generation_config, monkeypatch, branch,
):
    created = []
    path = generation_config

    class FakeMI:
        def __init__(self):
            self.model = json.loads(path.read_text(encoding="utf-8"))["models"]["router"]["model_name"]
            created.append(self.model)

        def chat(self, **kwargs):
            return {"content": self.model}

    monkeypatch.setattr(mi_module, "ModelInterface", FakeMI)
    generate = (lambda: mp._generate_query_variants_cached("question", 1)) if branch == "variants" else (
        lambda: mp._generate_hyde_keywords_cached("question")
    )
    assert generate() == ("modelAlpha",)
    assert generate() == ("modelAlpha",)
    assert created == ["modelAlpha"]
    previous = path.stat()
    path.write_text(json.dumps({"models": {"router": {"model_name": "modelBravo"}}}), encoding="utf-8")
    os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns + 2_000_000_000))
    assert generate() == ("modelBravo",)
    assert created == ["modelAlpha", "modelBravo"]


@pytest.mark.parametrize("branch", ["variants", "hyde"])
def test_generation_uses_real_chat_signature_and_dedicated_system_prompt(
    generation_config, monkeypatch, branch,
):
    calls = []

    class StrictMI:
        def chat(self, agent_type, messages, mode=None, override_system_prompt=None):
            assert agent_type == "router"
            assert override_system_prompt
            calls.append((agent_type, mode))
            return {"content": "candidate evidence"}

    monkeypatch.setattr(mi_module, "ModelInterface", StrictMI)
    generated = mp._generate_query_variants_cached("question", 1) if branch == "variants" else (
        mp._generate_hyde_keywords_cached("question")
    )
    assert generated
    assert calls == [("router", "router")]


@pytest.mark.parametrize("branch", ["variants", "hyde"])
def test_generation_exercises_real_config_resolution_and_message_response(
    generation_config, monkeypatch, branch,
):
    config = {"models": {"router": {
        "provider": "ollama", "model_name": "modelAlpha", "system_prompt": "ROUTER_ONLY_JSON",
        "modes": {"rewrite": {"model_name": "modelRewrite"}},
    }}}
    generation_config.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("MASE_QUERY_VARIANTS_MODE", "rewrite")
    seen = []

    def fake_provider(self, **kwargs):
        seen.append(kwargs)
        return {"message": {"role": "assistant", "content": "candidate evidence"}}

    monkeypatch.setattr(mi_module.ModelInterface, "_call_ollama", fake_provider)
    monkeypatch.setattr(mi_module.ModelInterface, "_build_call_ledger", lambda self, **kwargs: {})
    monkeypatch.setattr(mi_module, "load_pricing_catalog", lambda **kwargs: {})
    result = mp._generate_query_variants_cached("question", 1) if branch == "variants" else (
        mp._generate_hyde_keywords_cached("question")
    )

    assert result == (("candidate evidence",) if branch == "variants" else ("candidate", "evidence"))
    assert len(seen) == 1
    assert seen[0]["model"] == ("modelRewrite" if branch == "variants" else "modelAlpha")
    assert seen[0]["messages"][0]["role"] == "system"
    assert seen[0]["messages"][0]["content"] != "ROUTER_ONLY_JSON"


@pytest.mark.parametrize("branch", ["variants", "hyde"])
def test_generation_accepts_native_ollama_response_objects(generation_config, monkeypatch, branch):
    from ollama import ChatResponse, Message

    native_response = ChatResponse(message=Message(role="assistant", content="candidate evidence"))
    seen = []

    def fake_ollama_transport(self, payload):
        seen.append(payload)
        return native_response

    monkeypatch.setattr(mi_module.ModelInterface, "_ollama_chat", fake_ollama_transport)
    monkeypatch.setattr(mi_module.ModelInterface, "_build_call_ledger", lambda self, **kwargs: {})
    monkeypatch.setattr(mi_module, "load_pricing_catalog", lambda **kwargs: {})
    result = mp._generate_query_variants_cached("question", 1) if branch == "variants" else (
        mp._generate_hyde_keywords_cached("question")
    )

    assert result == (("candidate evidence",) if branch == "variants" else ("candidate", "evidence"))
    assert len(seen) == 1
    assert seen[0]["model"] == "modelAlpha"
    assert not isinstance(native_response, dict)
    assert not isinstance(native_response.message, dict)


@pytest.mark.parametrize("excluded_by", ["tenant", "workspace", "visibility", "thread_hint", "superseded"])
def test_fts_candidate_limit_is_applied_after_all_search_scope_filters(
    scoped_memory, excluded_by,
):
    bn, scope, _ids = scoped_memory
    needle = add_memory_log(
        "room-one", "user", "café " + "background " * 100,
        thread_label="ÜBERBLICK", db_path=bn.db_path, **scope,
    )
    hidden_scope = dict(scope)
    hidden_label = "ÜBERBLICK"
    if excluded_by == "tenant":
        hidden_scope["tenant_id"] = "tenant-b"
    elif excluded_by == "workspace":
        hidden_scope["workspace_id"] = "workspace-b"
    elif excluded_by == "visibility":
        hidden_scope["visibility"] = "public"
    elif excluded_by == "thread_hint":
        hidden_label = "other-topic"
    hidden_ids = [
        add_memory_log("room-one", "user", "cafe", thread_label=hidden_label, db_path=bn.db_path, **hidden_scope)
        for _ in range(40)
    ]
    with bn._connect() as conn:
        if excluded_by == "superseded":
            conn.executemany(
                "UPDATE memory_log SET superseded_at = '2026-01-01' WHERE id = ?",
                [(row_id,) for row_id in hidden_ids],
            )
        # Prove the fixture is FTS-only and loses all global candidate slots.
        all_fts_ids = {
            row[0] for row in conn.execute("SELECT rowid FROM memory_fts WHERE memory_fts MATCH 'cafe'")
        }
        global_top_ids = {
            row[0] for row in conn.execute(
                "SELECT rowid FROM memory_fts WHERE memory_fts MATCH 'cafe' ORDER BY bm25(memory_fts) LIMIT 30"
            )
        }
    assert needle in all_fts_ids
    assert needle not in global_top_ids

    results = bn.search(["cafe"], limit=1, scope_filters=scope, thread_hint="überblick")

    assert [row["id"] for row in results] == [needle]
