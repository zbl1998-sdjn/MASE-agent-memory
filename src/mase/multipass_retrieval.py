"""MASE 多轮检索流水线。

该能力由 ``MASE_MULTIPASS=1`` 门禁控制；关闭时调用方退回单轮
``BenchmarkNotetaker.search``。本模块设计原则是“失败即优雅降级到单轮结果”，
multipass 绝不能让召回低于 baseline。

启用后的流水线：
  A. 原始关键词       -> 单轮检索，作为 baseline 锚点
  B. 查询改写         -> 小模型生成 2-3 个等价改写
  C. HyDE 伪文档      -> 小模型假写答案，从中挖关键词再次检索
  D. Cross-encoder 重排 -> bge-reranker-v2-m3 用原问题重排合并后的 top-K
  E. 安全网           -> multipass 结果少于 baseline 一半时返回 baseline

缓存：按问题文本做进程内 LRU，避免同一问题多次搜索时重复支付 LLM 成本。

环境开关：
  MASE_MULTIPASS=1            -> 启用流水线
  MASE_MULTIPASS_VARIANTS=N   -> 改写数量，默认 2
  MASE_MULTIPASS_HYDE=0/1     -> 启用 HyDE，默认随 multipass 开启
  MASE_MULTIPASS_RERANK=0/1   -> 启用 cross-encoder 重排，默认开启
  MASE_MULTIPASS_RERANK_TOP=K -> 重排 top-K 候选，默认 30
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections.abc import Callable
from functools import lru_cache, wraps
from typing import Any

_LOCK = threading.Lock()
_RERANKER: Any = None
_RERANKER_LOAD_FAILED = False


def is_enabled() -> bool:
    """读取 multipass 总开关。"""
    return os.environ.get("MASE_MULTIPASS", "").strip() in {"1", "true", "True", "yes", "on"}


def _int_env(name: str, default: int) -> int:
    """读取整数环境变量，非法值回退默认。"""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _bool_env(name: str, default: bool) -> bool:
    """读取布尔环境变量，非法/空值回退默认。"""
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _load_reranker():
    """懒加载 cross-encoder，并记住加载失败状态避免反复尝试。"""
    global _RERANKER, _RERANKER_LOAD_FAILED
    if _RERANKER is not None:
        return _RERANKER
    if _RERANKER_LOAD_FAILED:
        return None
    with _LOCK:
        if _RERANKER is not None:
            return _RERANKER
        if _RERANKER_LOAD_FAILED:
            return None
        try:
            from sentence_transformers import CrossEncoder

            model_name = os.environ.get(
                "MASE_RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"
            )
            _RERANKER = CrossEncoder(model_name, max_length=512)
        except Exception:
            _RERANKER_LOAD_FAILED = True
            _RERANKER = None
    return _RERANKER


def _generation_cache_context() -> tuple[Any, ...]:
    """Invalidate on config/mode changes without constructing a model client.

    File metadata versions the configuration without reading credentials. Endpoint
    settings are hashed so cached keys do not retain raw connection strings.
    """
    from .model_interface import ModelInterface, resolve_config_path

    path = resolve_config_path()
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
    except OSError:
        stamp = None
    endpoint = os.environ.get("OLLAMA_HOST", "")
    return (
        ModelInterface, str(path), stamp,
        os.environ.get("MASE_QUERY_VARIANTS_MODE", "router").strip() or "router",
        os.environ.get("MASE_ALLOW_CLOUD_MODELS", "").strip().lower(),
        hashlib.sha256(endpoint.encode("utf-8")).hexdigest(),
    )


def _cache_generation(func: Callable[..., tuple[str, ...]]) -> Any:
    """Keep the existing helper API while including runtime context in its LRU."""
    @lru_cache(maxsize=512)
    def cached(_context: tuple[Any, ...], args: tuple[Any, ...], kwargs: tuple[Any, ...]) -> tuple[str, ...]:
        return func(*args, **dict(kwargs))

    @wraps(func)
    def wrapped(*args: Any, **kwargs: Any) -> tuple[str, ...]:
        try:
            try:
                context = _generation_cache_context()
            except Exception:
                # Missing configuration must preserve the graceful fallback.
                return func(*args, **kwargs)
            return cached(context, args, tuple(sorted(kwargs.items())))
        except Exception:
            # lru_cache does not cache exceptions: a later call can recover.
            return ()

    cache_api: Any = wrapped
    cache_api.cache_clear = cached.cache_clear
    cache_api.cache_info = cached.cache_info
    return cache_api


def _response_field(value: Any, name: str) -> Any:
    """Read mapping-style and native provider response objects."""
    getter = getattr(value, "get", None)
    if callable(getter):
        return getter(name)
    return getattr(value, name, None)


def _generation_text(response: Any, *, drop_truncated_line: bool = True) -> str:
    """Read native Ollama message.content and legacy text-only adapters."""
    if isinstance(response, str):
        return response
    message = _response_field(response, "message")
    content = _response_field(message, "content")
    if content is None:
        content = _response_field(response, "content")
    text = content if isinstance(content, str) else ""
    if drop_truncated_line and _response_field(response, "done_reason") == "length":
        # The final line may be incomplete; a single truncated line yields no query.
        text = "\n".join(text.splitlines()[:-1])
    return text


@_cache_generation
def _generate_query_variants_cached(question: str, n: int) -> tuple[str, ...]:
    """用本地小模型生成 ``n`` 个等价改写，按问题及当前模型配置缓存。"""
    if not question or n <= 0:
        return ()
    from .model_interface import ModelInterface
    prompt = (
        f"请为下面的问题生成 {n} 个不同表述但语义等价的改写, 每行一个, 不要编号, 不要解释:\n\n"
        f"原问题: {question}"
    )
    mi = ModelInterface()
    variants_mode = os.environ.get("MASE_QUERY_VARIANTS_MODE", "router").strip() or "router"
    out = mi.chat(
        agent_type="router",
        messages=[{"role": "user", "content": prompt}],
        mode=variants_mode,
        override_system_prompt=(
            "你负责生成等价的检索查询。保持原问题的实体、时间和约束；"
            "只输出每行一个的改写，不输出路由 JSON，也不回答问题。"
        ),
    )
    text = _generation_text(out)
    if not text:
        return ()
    lines = [
        re.sub(r"^\s*(?:\d+[.)]\s+|\d+、\s*|[-*•]\s+)", "", ln).strip()
        for ln in text.splitlines()
    ]
    variants = tuple(ln for ln in lines if ln and ln != question)[:n]
    return variants


@_cache_generation
def _generate_hyde_keywords_cached(question: str) -> tuple[str, ...]:
    """用小模型生成假设答案，再抽取其中的内容 token。"""
    if not question:
        return ()
    from .model_interface import ModelInterface
    prompt = (
        "假设你已经知道答案, 请用 1-2 句话直接陈述对下面问题最可能的答案 "
        "(不需要正确, 只需要包含可能涉及的关键名词与术语):\n\n问题: " + question
    )
    mi = ModelInterface()
    out = mi.chat(
        agent_type="router",
        messages=[{"role": "user", "content": prompt}],
        mode="router",
        override_system_prompt=(
            "你生成用于检索的假设文档。只输出一到两句假设答案，不输出路由 JSON。"
            "内容仅用于寻找候选证据，不能当作已知事实。"
        ),
    )
    # A cut-off hypothetical answer still carries usable keywords; keep it.
    text = _generation_text(out, drop_truncated_line=False)
    if not text:
        return ()
    tokens: list[str] = []
    for tok in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9_\-]{2,}", text):
        if tok not in tokens:
            tokens.append(tok)
    return tuple(tokens[:12])


def _candidate_key(row: dict[str, Any]) -> tuple[str, ...]:
    """Stable identity shared by pooling and the baseline-preservation guard."""
    scope = (
        str(row.get("_source") or "memory_log"),
        str(row.get("tenant_id") or ""),
        str(row.get("workspace_id") or ""),
        str(row.get("visibility") or "private"),
    )
    if row.get("id") is not None:
        return (*scope, "row", str(row["id"]))
    if row.get("entity_key") is not None:
        identity = {
            key: row.get(key) for key in (
                "category", "entity_key", "entity_value", "fact_id", "version",
                "updated_at", "superseded_at", "source_log_id",
            )
        }
        return (*scope, "fact", json.dumps(identity, sort_keys=True, ensure_ascii=False, default=str))
    # Unknown id-less adapters still get deterministic deduplication. Ranking and
    # explanation metadata may change between passes; evidence identity may not.
    transient = {"score", "rerank_score", "semantic_similarity", "confidence", "retrieval_reason"}
    identity = {key: value for key, value in row.items() if key not in transient}
    return (*scope, "content", json.dumps(identity, sort_keys=True, ensure_ascii=False, default=str))


def _merge_dedup(*result_lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按来源、scope 和事实版本合并去重，保留最高分及稳定降序。"""
    best: dict[tuple[str, ...], dict[str, Any]] = {}
    for rows in result_lists:
        for row in rows or []:
            key = _candidate_key(row)
            existing = best.get(key)
            if existing is None or float(row.get("score") or 0) > float(existing.get("score") or 0):
                best[key] = dict(row)
    merged = list(best.values())
    merged.sort(key=lambda r: (-float(r.get("score") or 0), -int(r.get("id") or 0)))
    return merged


def _rerank_cross_encoder(
    question: str, candidates: list[dict[str, Any]], top_k: int
) -> list[dict[str, Any]] | None:
    """用 cross-encoder 对候选重排；不可用或失败时返回 None。"""
    if not candidates:
        return []
    reranker = _load_reranker()
    if reranker is None:
        return None
    pairs: list[tuple[str, str]] = []
    for row in candidates:
        # 输入长度受模型限制，重排只取摘要+正文的前部证据。
        text = " ".join(
            [
                str(row.get("summary") or ""),
                str(row.get("content") or ""),
            ]
        ).strip()
        pairs.append((question, text[:1500]))
    try:
        scores = reranker.predict(pairs, show_progress_bar=False)
    except Exception:
        return None
    enriched = []
    for row, sc in zip(candidates, scores):
        new_row = dict(row)
        new_row["rerank_score"] = float(sc)
        enriched.append(new_row)
    enriched.sort(key=lambda r: -float(r.get("rerank_score") or 0))
    return enriched[:top_k]


def multipass_search(
    notetaker: Any,
    keywords: list[str],
    full_query: str | None,
    limit: int,
    *,
    search_kwargs: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """执行多轮检索，并保证不会低于单轮 baseline。

    ``notetaker`` 必须暴露 ``search(keywords, full_query=, limit=, **kw)`` API。
    """
    if limit < 0:
        raise ValueError("limit must be nonnegative")
    if limit == 0:
        return []
    extra = dict(search_kwargs or {})
    # baseline 始终先跑，既作为召回锚点，也作为所有失败路径的兜底。
    baseline = notetaker.search(
        keywords or [full_query or ""],
        full_query=full_query,
        limit=max(limit, 5),
        **extra,
    )
    if not is_enabled():
        return baseline[:limit]

    n_variants = _int_env("MASE_MULTIPASS_VARIANTS", 2)
    use_hyde = _bool_env("MASE_MULTIPASS_HYDE", True)
    use_rerank = _bool_env("MASE_MULTIPASS_RERANK", True)
    rerank_top = _int_env("MASE_MULTIPASS_RERANK_TOP", 30)
    # iter5：multi-session 题证据分布在多会话，需放大重排池。只有同时开启
    # MASE_LME_QTYPE_ROUTING 且 MASE_QTYPE=multi-session 时生效，默认不改变行为。
    if str(os.environ.get("MASE_LME_QTYPE_ROUTING") or "").strip() in {"1", "true", "yes"}:
        if (os.environ.get("MASE_QTYPE") or "").strip().lower() == "multi-session":
            rerank_top = _int_env("MASE_MULTIPASS_RERANK_TOP_MULTISESSION", 80)

    pools: list[list[dict[str, Any]]] = [baseline]

    question = (full_query or " ".join(keywords or [])).strip()

    if n_variants > 0 and question:
        # 改写查询拓展召回面；任一改写失败都只丢弃该支路。
        variants = _generate_query_variants_cached(question, n_variants)
        for v in variants:
            try:
                rows = notetaker.search(
                    [v], full_query=v, limit=max(limit, 5), **extra
                )
            except Exception:
                rows = []
            if rows:
                pools.append(rows)

    if use_hyde and question:
        # HyDE 支路用假设答案挖潜在实体/术语，尤其补足原问题缺少关键词的情况。
        hyde_kw = list(_generate_hyde_keywords_cached(question))
        if hyde_kw:
            try:
                rows = notetaker.search(
                    hyde_kw, full_query=question, limit=max(limit, 5), **extra
                )
            except Exception:
                rows = []
            if rows:
                pools.append(rows)

    merged = _merge_dedup(*pools)

    if use_rerank and merged and question:
        reranked = _rerank_cross_encoder(question, merged[:rerank_top], rerank_top)
        if reranked is not None and reranked:
            # 安全网：如果重排丢掉过多 baseline 优胜者，就合并 baseline 与 rerank。
            baseline_ids = {_candidate_key(r) for r in baseline[:limit]}
            reranked_ids = {_candidate_key(r) for r in reranked[:limit]}
            if len(baseline_ids & reranked_ids) < max(1, len(baseline_ids) // 2):
                # 重排与 baseline 分歧过大，按半个 baseline + rerank 的顺序合并。
                top: list[dict[str, Any]] = []
                seen: set[tuple[str, ...]] = set()
                for row in (baseline[: max(1, limit // 2)] + reranked):
                    key = _candidate_key(row)
                    if key in seen:
                        continue
                    seen.add(key)
                    top.append(row)
                    if len(top) >= limit:
                        break
                return top
            return reranked[:limit]

    # 最后一层安全网：绝不返回明显少于 baseline 的结果。
    if len(merged) < max(1, len(baseline) // 2):
        return baseline[:limit]
    return merged[:limit]
