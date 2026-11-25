"""混合召回重排器（BM25 + dense + 时间感知）。

这是可插拔的纯函数模块，仅在调用方设置 ``MASE_HYBRID_RECALL=1`` 时启用。
模块本身不做 I/O，也不发起模型调用，因此可以安全地被无条件导入。

每个候选的最终分数：
    score = α * dense + β * bm25 + γ * temporal

默认权重：α=0.5, β=0.3, γ=0.2。可通过环境变量覆盖：
``MASE_HYBRID_RECALL_WEIGHTS="0.5,0.3,0.2"``.

查询自适应（opt-in）：``MASE_HYBRID_RECALL_ADAPTIVE=1`` 时，检出时间线索的查询
切换到 temporal 档 (0.35, 0.25, 0.40)；显式构造参数或 WEIGHTS 环境变量视为人工
锁定，自适应让位。选档结果写进每个候选的 ``hybrid_components["profile"]``，
审计可回放。默认关——LongMemEval 官方 run 逐题归因 temporal-reasoning 65.4%
是最大失败源（46/99），但档位常数待 temporal slice A/B 校准后才考虑默认开。
"""
from __future__ import annotations

import math
import os
import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

try:  # 可选依赖；缺失时回退到内置 BM25。
    from rank_bm25 import BM25Okapi
    _HAS_RANK_BM25 = True
except Exception:  # pragma: no cover - exercised only when lib missing
    _HAS_RANK_BM25 = False


_TEMPORAL_CUES_RECENT = (
    "yesterday", "today", "last night", "this morning", "recently",
    "just now", "a moment ago", "earlier today",
    "前天", "昨天", "今天", "刚才", "刚刚", "最近", "今早", "今晚",
)
_TEMPORAL_CUES_WEEK = (
    "last week", "this week", "past week", "few days ago",
    "上周", "本周", "这周", "前几天", "几天前",
)
_TEMPORAL_CUES_MONTH = (
    "last month", "this month", "weeks ago",
    "上个月", "本月", "这个月", "几周前",
)
_TEMPORAL_CUES_GENERIC = (
    "before", "previously", "earlier", "ago",
    "之前", "以前", "我上次", "上次", "过去",
)

_TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)


def _tokenize(text: str) -> list[str]:
    """统一英文 token 与 CJK 单字 token，供 BM25 使用。"""
    if not text:
        return []
    text = text.lower()
    tokens = _TOKEN_RE.findall(text)
    # 为无空格语言补充 CJK 单字 unigram，提升中文召回重排稳定性。
    cjk = [ch for ch in text if "\u4e00" <= ch <= "\u9fff"]
    return tokens + cjk


def _has_temporal_cue(query: str, *cues: str) -> bool:
    """Match English words/phrases and CJK cues without substring false positives."""
    lowered = query.lower()
    return any(
        bool(re.search(r"(?<!\w)" + re.escape(cue) + r"(?!\w)", lowered))
        if cue.isascii() else cue in lowered
        for cue in cues
    )


def _detect_temporal_window(query: str) -> tuple[str | None, timedelta | None]:
    """返回时间线索类型与目标窗口；无时间线索时 cue_kind 为 None。"""
    if not query:
        return None, None
    q = query.lower()
    for cue in _TEMPORAL_CUES_RECENT:
        if _has_temporal_cue(q, cue):
            return "recent", timedelta(days=2)
    for cue in _TEMPORAL_CUES_WEEK:
        if _has_temporal_cue(q, cue):
            return "week", timedelta(days=7)
    for cue in _TEMPORAL_CUES_MONTH:
        if _has_temporal_cue(q, cue):
            return "month", timedelta(days=31)
    if _has_temporal_cue(q, "tomorrow", "tonight", "next week", "next month", "明天", "今晚", "下周", "下个月"):
        return "future", timedelta(days=31)
    for cue in _TEMPORAL_CUES_GENERIC:
        if _has_temporal_cue(q, cue):
            return "generic", timedelta(days=30)
    return None, None


def _calendar_intervals(query: str, reference: datetime) -> tuple[tuple[datetime, datetime], ...]:
    """Resolve explicit calendar cues in the query timezone; naive times mean UTC."""
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    day = reference.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    month = day.replace(day=1)
    previous_month = (month - timedelta(days=1)).replace(day=1)
    next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    following_month = (next_month.replace(day=28) + timedelta(days=4)).replace(day=1)
    q = query.lower()
    intervals: list[tuple[datetime, datetime]] = []

    def has(*cues: str) -> bool:
        return _has_temporal_cue(q, *cues)

    if has("day before yesterday", "前天"):
        intervals.append((day - timedelta(days=2), day - timedelta(days=1)))
        q = q.replace("day before yesterday", "").replace("前天", "")
    if has("yesterday", "昨天"):
        intervals.append((day - timedelta(days=1), day))
    if has("today", "this morning", "今天", "今早"):
        intervals.append((day, day + timedelta(days=1)))
    if has("tonight", "今晚"):
        intervals.append((day.replace(hour=18), day + timedelta(days=1)))
    if has("tomorrow", "明天"):
        intervals.append((day + timedelta(days=1), day + timedelta(days=2)))
    if has("last week", "上周"):
        intervals.append((week - timedelta(days=7), week))
    if has("this week", "本周", "这周"):
        intervals.append((week, week + timedelta(days=7)))
    if has("next week", "下周"):
        intervals.append((week + timedelta(days=7), week + timedelta(days=14)))
    if has("last month", "上个月"):
        intervals.append((previous_month, month))
    if has("this month", "本月", "这个月"):
        intervals.append((month, next_month))
    if has("next month", "下个月"):
        intervals.append((next_month, following_month))
    return tuple(intervals)


def _coerce_timestamp(value: Any) -> datetime | None:
    """把候选中的多种时间戳格式宽松转换为 datetime。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, int | float):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        # 先尝试 ISO8601，再兼容常见日志/日期格式。
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
    return None


def _minmax_normalize(values: list[float]) -> list[float]:
    """把一组分数压到 0..1；常数序列返回全 0。"""
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    if hi - lo < 1e-12:
        return [0.0 for _ in values]
    return [(v - lo) / (hi - lo) for v in values]


# ---------------------------------------------------------------------------
# 内置 BM25 回退实现：仅在 rank_bm25 未安装时使用。
# ---------------------------------------------------------------------------
class _InlineBM25:
    def __init__(self, corpus: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.corpus = corpus
        self.doc_len = [len(d) for d in corpus]
        self.avgdl = (sum(self.doc_len) / len(self.doc_len)) if self.doc_len else 0.0
        self.df: dict[str, int] = {}
        self.tf: list[dict[str, int]] = []
        for doc in corpus:
            seen: dict[str, int] = {}
            for tok in doc:
                seen[tok] = seen.get(tok, 0) + 1
            self.tf.append(seen)
            for tok in seen:
                self.df[tok] = self.df.get(tok, 0) + 1
        self.N = len(corpus)
        self.idf: dict[str, float] = {
            tok: math.log(1 + (self.N - df + 0.5) / (df + 0.5))
            for tok, df in self.df.items()
        }

    def get_scores(self, query: Iterable[str]) -> list[float]:
        scores = [0.0] * self.N
        if self.avgdl == 0:
            return scores
        for q in query:
            idf = self.idf.get(q)
            if idf is None:
                continue
            for i, tf_doc in enumerate(self.tf):
                f = tf_doc.get(q)
                if not f:
                    continue
                denom = f + self.k1 * (1 - self.b + self.b * self.doc_len[i] / self.avgdl)
                scores[i] += idf * (f * (self.k1 + 1)) / denom
        return scores


def _bm25_scores(query_tokens: list[str], doc_token_lists: list[list[str]]) -> list[float]:
    """优先使用 rank_bm25，失败时回退到内置实现。"""
    if not doc_token_lists:
        return []
    if _HAS_RANK_BM25:
        try:
            bm25 = BM25Okapi(doc_token_lists)
            return list(bm25.get_scores(query_tokens))
        except Exception:
            pass
    return _InlineBM25(doc_token_lists).get_scores(query_tokens)


def _temporal_score(
    cand_ts: datetime | None,
    query_time: datetime | None,
    target_window: timedelta | None,
    intervals: tuple[tuple[datetime, datetime], ...] = (),
    allow_future: bool = False,
) -> float:
    if cand_ts is None or query_time is None:
        return 0.0
    reference = query_time if query_time.tzinfo is not None else query_time.replace(tzinfo=timezone.utc)
    timestamp = cand_ts if cand_ts.tzinfo is not None else cand_ts.replace(tzinfo=timezone.utc)
    timestamp = timestamp.astimezone(reference.tzinfo)
    if intervals:
        # Calendar selection is directional. A future timestamp receives a boost
        # only when the query explicitly names a future interval.
        return float(any(
            start <= timestamp < end and (timestamp <= reference or start > reference or allow_future)
            for start, end in intervals
        ))
    delta = (reference - timestamp).total_seconds()
    if delta < 0:
        return 0.0
    if target_window is not None:
        window_s = max(target_window.total_seconds(), 1.0)
        if delta <= window_s:
            return 1.0
        return math.exp(-(delta - window_s) / window_s)
    half_life = 30 * 24 * 3600.0
    return math.exp(-delta / half_life) * 0.5


def _load_weights() -> tuple[float, float, float]:
    """读取重排权重；非法配置回退默认值。"""
    raw = os.environ.get("MASE_HYBRID_RECALL_WEIGHTS")
    if not raw:
        return 0.5, 0.3, 0.2
    try:
        parts = [float(x) for x in raw.split(",")]
        if len(parts) == 3:
            return parts[0], parts[1], parts[2]
    except ValueError:
        pass
    return 0.5, 0.3, 0.2


# 时间线索查询的自适应档位：γ 提到首位权重级别但 dense 仍保留区分度。
# 常数为起点值，待 LongMemEval temporal slice A/B 校准；默认不启用。
_TEMPORAL_PROFILE = (0.35, 0.25, 0.40)


def _adaptive_enabled() -> bool:
    return os.environ.get("MASE_HYBRID_RECALL_ADAPTIVE", "").strip() == "1"


class HybridReranker:
    """BM25 + dense + 时间感知的重排器。

    该类按纯函数方式工作：不修改输入候选，而是返回浅拷贝后的新列表，并在
    候选上附加 ``hybrid_score`` 与 ``hybrid_components``。
    """

    def __init__(
        self,
        alpha: float | None = None,
        beta: float | None = None,
        gamma: float | None = None,
    ) -> None:
        a, b, g = _load_weights()
        self.alpha = a if alpha is None else alpha
        self.beta = b if beta is None else beta
        self.gamma = g if gamma is None else gamma
        # 显式构造参数或 WEIGHTS 环境变量 = 人工锁定权重，自适应让位。
        self._weights_pinned = (
            alpha is not None or beta is not None or gamma is not None
            or bool(os.environ.get("MASE_HYBRID_RECALL_WEIGHTS"))
        )
        self._adaptive = _adaptive_enabled()

    def rerank(
        self,
        query: str,
        candidates: list[dict],
        *,
        query_time: datetime | None = None,
    ) -> list[dict]:
        if not candidates:
            return []

        # dense_raw 复用上游召回分数；BM25 和 temporal 在本模块内重算。
        texts = [str(c.get("text") or c.get("content") or "") for c in candidates]
        doc_tokens = [_tokenize(t) for t in texts]
        query_tokens = _tokenize(query or "")

        bm25_raw = _bm25_scores(query_tokens, doc_tokens) if query_tokens else [0.0] * len(candidates)
        dense_raw = [float(c.get("score") or 0.0) for c in candidates]

        cue_kind, window = _detect_temporal_window(query or "")
        effective_query_time = query_time or (datetime.now(timezone.utc) if cue_kind else None)
        intervals = _calendar_intervals(query or "", effective_query_time) if effective_query_time else ()
        temporal_raw = [
            _temporal_score(
                _coerce_timestamp(c.get("timestamp") or c.get("ts") or c.get("created_at")),
                effective_query_time,
                window,
                intervals,
                allow_future=_has_temporal_cue(query or "", "tonight", "今晚"),
            )
            for c in candidates
        ]

        bm25_norm = _minmax_normalize(bm25_raw)
        dense_norm = _minmax_normalize(dense_raw)
        # temporal 原始分已经约束在 [0, 1]。
        temporal_norm = [max(0.0, min(1.0, t)) for t in temporal_raw]

        # 查询自适应选档：仅 opt-in 且权重未被人工锁定时生效；默认路径逐字节不变。
        alpha, beta, gamma = self.alpha, self.beta, self.gamma
        profile: str | None = None
        if self._adaptive:
            if self._weights_pinned:
                profile = "pinned"
            elif cue_kind is not None:
                alpha, beta, gamma = _TEMPORAL_PROFILE
                profile = "temporal"
            else:
                profile = "default"

        out: list[dict] = []
        for i, cand in enumerate(candidates):
            final = (
                alpha * dense_norm[i]
                + beta * bm25_norm[i]
                + gamma * temporal_norm[i]
            )
            new_cand = dict(cand)
            new_cand["hybrid_score"] = final
            components: dict[str, Any] = {
                "dense": dense_norm[i],
                "bm25": bm25_norm[i],
                "temporal": temporal_norm[i],
                "weights": {"alpha": alpha, "beta": beta, "gamma": gamma},
            }
            if profile is not None:
                components["profile"] = profile
            new_cand["hybrid_components"] = components
            out.append(new_cand)

        # 调用方通常直接截断 top-K，因此这里返回时已经按最终分降序排序。
        out.sort(key=lambda c: c["hybrid_score"], reverse=True)
        return out


__all__ = ["HybridReranker"]
