"""白盒确定性召回(总纲 §4.5 的机械可执行子集)。

默认无 embedding、无语义分类器:keywords 经可列举的归一化变体(casefold/
去空白/去千分位/去货币符)对 facts 做 substring 匹配;每个候选按 §4.5.3
权重原值逐项打分,breakdown 与 why_selected 全量可见。缺失信号(tag_match
等)如实记 0,不虚构。rejected 事实不参与召回;superseded/expired 可作候选
(带 staleness 罚),供冲突/历史展示,但由编译器决定去向。

`MASE_SEMANTIC_DISCOVERY=1`(默认关)时附加白盒语义候选发现:embedding 只补
关键词漏网的事实,机械分量保持 0、相似度/模型/阈值全量进 plan 与 breakdown
(见 semantic_discovery.py);Verified 门槛不因此放宽。
"""
from __future__ import annotations

import json
import uuid
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mase_tools.memory.db_core import get_connection

from .fact_contract import ClaimType, FactContract, FactStatus, utc_now
from .semantic_discovery import (
    HINT_CAP,
    SEMANTIC_WEIGHT,
    discover,
    embed_model_name,
    semantic_enabled,
    semantic_hint_floor,
    semantic_threshold,
    semantic_top_n,
)

# §4.5.3 权重原值;tag_match v1 恒 0(词典未建,如实缺席)。
WEIGHTS: dict[str, float] = {
    "exact_entity_match": 0.30,
    "predicate_match": 0.20,
    "evidence_strength": 0.15,
    "recency_or_validity": 0.10,
    "scope_match": 0.10,
    "tag_match": 0.05,
    "source_trust": 0.05,
    "reviewer_status": 0.05,
    "conflict_penalty": 0.30,
    "staleness_penalty": 0.20,
    "sensitivity_penalty": 0.20,
}

# 千分位/货币符 + 连字符/下划线(事实 key 规范化会把 - 转 _,匹配侧折叠两者)。
_STRIP_CHARS = "$¥€,-_"
_SENSITIVE_LEVELS = {"personal", "confidential", "secret"}


def _norm(text: str) -> str:
    """归一化(变体白盒可列举):casefold + 去空白 + 去 [,$¥€-_]。"""
    lowered = text.casefold()
    return "".join(ch for ch in lowered if not ch.isspace() and ch not in _STRIP_CHARS)


@dataclass(frozen=True)
class RetrievalPlan:
    """一次召回的完整计划(进 retrieval_runs.plan_json,可回放)。"""

    trace_id: str
    keywords: tuple[str, ...]
    variants: dict[str, str]  # keyword → 归一化形
    filters: dict[str, Any]
    classifier: str
    weights: dict[str, float]

    def to_json(self) -> str:
        """Serialize the deterministic retrieval plan for replay/audit storage."""
        return json.dumps(
            {
                "trace_id": self.trace_id,
                "keywords": list(self.keywords),
                "variants": self.variants,
                "filters": self.filters,
                "classifier": self.classifier,
                "weights": self.weights,
                "normalization": "casefold + strip whitespace + strip [,$¥€-_]",
            },
            ensure_ascii=False,
            sort_keys=True,
        )


@dataclass(frozen=True)
class ScoredCandidate:
    """带可解释打分的候选事实。"""

    fact: FactContract
    score: float
    breakdown: dict[str, float]
    why_selected: list[str]
    has_located_span: bool
    matched_keywords: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return the candidate score explanation as a stable dictionary."""
        return {
            "fact_id": self.fact.fact_id,
            "status": self.fact.status,
            "claim": f"{self.fact.subject}.{self.fact.predicate} = {self.fact.object_value}",
            "score": round(self.score, 4),
            "score_breakdown": self.breakdown,
            "why_selected": self.why_selected,
            "has_located_span": self.has_located_span,
        }


def retrieve_facts(
    keywords: list[str],
    *,
    entity_id: str | None = None,
    tenant_id: str = "",
    workspace_id: str = "",
    visibility: str = "private",
    db_path: str | Path | None = None,
) -> tuple[RetrievalPlan, list[ScoredCandidate]]:
    """Return ranked candidates within one authorized namespace.

    Defaults match FactContract: local tenant/workspace and private visibility.
    None is not a scope wildcard; equal scores are ordered by fact_id.
    """
    # Defaults match FactContract; None never grants cross-namespace access.
    scope = {"tenant_id": tenant_id, "workspace_id": workspace_id, "visibility": visibility}
    if not all(isinstance(value, str) for value in scope.values()):
        raise TypeError("tenant_id, workspace_id and visibility must be strings")
    cleaned = [kw for kw in keywords if kw and kw.strip()]
    plan = RetrievalPlan(
        trace_id=f"tr_{uuid.uuid4().hex}",
        keywords=tuple(cleaned),
        variants={kw: _norm(kw) for kw in cleaned},
        filters={**scope, **({"entity_id": entity_id} if entity_id is not None else {})},
        classifier="none.v1",
        weights=dict(WEIGHTS),
    )
    now = utc_now()
    candidates: list[ScoredCandidate] = []
    with closing(get_connection(db_path)) as conn:
        cursor = conn.cursor()
        sql = (
            "SELECT * FROM facts WHERE status != 'rejected'"
            " AND tenant_id = ? AND workspace_id = ? AND visibility = ?"
        )
        params: list[Any] = [tenant_id, workspace_id, visibility]
        if entity_id is not None:
            sql += " AND entity_id = ?"
            params.append(entity_id)
        for row in cursor.execute(sql, params).fetchall():
            fact = FactContract.from_row(row)
            hits = _match(fact, plan.variants)
            if not hits:
                continue
            candidates.append(_score(cursor, fact, hits, entity_id=entity_id, now=now))

        # 语义候选发现(opt-in;默认关时本函数行为与 plan 逐字节不变)。
        # 只补关键词漏网的事实:breakdown 的机械匹配分量保持 0,附加
        # semantic_similarity 分量与模型名,why_selected 如实写"语义发现"。
        if semantic_enabled():
            threshold = semantic_threshold()
            top_n = semantic_top_n()
            hint_floor = min(semantic_hint_floor(), threshold)
            semantic_meta: dict[str, Any] = {
                "model": embed_model_name(),
                "top_n": top_n,
                "threshold": threshold,
                "weight": SEMANTIC_WEIGHT,
                "hint_floor": hint_floor,
                "hint_cap": HINT_CAP,
            }
            matched_ids = {c.fact.fact_id for c in candidates}
            # 一次 discover 取全带([hint_floor, 1]),本地分带:≥threshold 进候选,
            # [hint_floor, threshold) 是非应答弱线索(只挂 plan 审计,编译器渲染)。
            discovered = discover(
                list(cleaned),
                entity_id=entity_id,
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                visibility=visibility,
                exclude_fact_ids=matched_ids,
                threshold=hint_floor,
                top_n=top_n + HINT_CAP,
                db_path=db_path,
            )
            # Recheck before candidates or audit hints can expose discovery output.
            discovered_facts: dict[str, FactContract] = {}
            for fact_id, _similarity in discovered:
                row = cursor.execute("SELECT * FROM facts WHERE fact_id = ?", (fact_id,)).fetchone()
                if row is None:
                    continue
                fact = FactContract.from_row(row)
                if _in_scope(fact, plan.filters) and fact.status in (FactStatus.ACTIVE, FactStatus.QUARANTINED):
                    discovered_facts[fact_id] = fact
            discovered = [(fid, sim) for fid, sim in discovered if fid in discovered_facts]
            accepted = [(f, s) for f, s in discovered if s >= threshold][:top_n]
            semantic_meta["hints"] = [
                {"fact_id": f, "similarity": s}
                for f, s in discovered
                if s < threshold
            ][:HINT_CAP]
            plan = replace(
                plan,
                classifier="semantic_discovery.v1",
                filters={**plan.filters, "semantic": semantic_meta},
            )
            for fact_id, similarity in accepted:
                base = _score(
                    cursor, discovered_facts[fact_id], [], entity_id=entity_id, now=now
                )
                candidates.append(replace(
                    base,
                    score=base.score + SEMANTIC_WEIGHT * similarity,
                    breakdown={**base.breakdown, "semantic_similarity": similarity},
                    why_selected=[
                        f"语义发现:与查询相似度 {similarity}"
                        f"(模型 {semantic_meta['model']},无关键词命中)",
                        *base.why_selected,
                    ],
                    # 发现即视为覆盖全部查询关键词(unknowns 口径),
                    # 机械匹配分量仍为 0,不虚构关键词命中。
                    matched_keywords=tuple(cleaned),
                ))
    candidates.sort(key=lambda c: (-c.score, c.fact.fact_id))
    return plan, candidates


def _match(fact: FactContract, variants: dict[str, str]) -> list[tuple[str, str]]:
    """返回命中列表 [(keyword, 命中列名)];一个 keyword 只记最强命中列。"""
    fields = (
        ("entity_id", _norm(fact.entity_id)),
        ("subject", _norm(fact.subject)),
        ("predicate", _norm(fact.predicate)),
        ("object", _norm(fact.object_value)),
    )
    hits: list[tuple[str, str]] = []
    for keyword, variant in variants.items():
        if not variant:
            continue
        for column, normalized in fields:
            if variant in normalized:
                hits.append((keyword, column))
                break
    return hits


def _score(
    cursor: Any,
    fact: FactContract,
    hits: list[tuple[str, str]],
    *,
    entity_id: str | None,
    now: str,
) -> ScoredCandidate:
    breakdown = dict.fromkeys(WEIGHTS, 0.0)
    why: list[str] = []

    for keyword, column in hits:
        variant = _norm(keyword)
        if column in ("entity_id", "subject"):
            exact = variant in (_norm(fact.entity_id), _norm(fact.subject))
            value = 1.0 if exact else 0.5
            breakdown["exact_entity_match"] = max(breakdown["exact_entity_match"], value)
            why.append(f"关键词 '{keyword}' 命中 {column}({'完全' if value == 1.0 else '子串'}匹配)")
        elif column == "predicate":
            breakdown["predicate_match"] = max(breakdown["predicate_match"], 1.0)
            why.append(f"关键词 '{keyword}' 命中 predicate({fact.predicate})")
        else:
            breakdown["predicate_match"] = max(breakdown["predicate_match"], 0.8)
            why.append(f"关键词 '{keyword}' 命中值(object,记入 predicate_match=0.8)")

    located_trust, any_trust = _trust_levels(cursor, fact.fact_id)
    breakdown["evidence_strength"] = located_trust / 5.0
    breakdown["source_trust"] = any_trust / 5.0
    if located_trust:
        why.append(f"已定位证据,信任等级 E{located_trust}")

    valid = fact.status == FactStatus.ACTIVE and _within_validity(fact, now)
    breakdown["recency_or_validity"] = 1.0 if valid else 0.0
    if valid:
        why.append("状态 active 且在有效期")

    if entity_id is not None and fact.entity_id == entity_id:
        breakdown["scope_match"] = 1.0
        why.append(f"命中 entity 过滤 {entity_id}")

    if _has_approve(cursor, fact.fact_id):
        breakdown["reviewer_status"] = 1.0
        why.append("经人工 approve")

    if _unresolved_conflicts(cursor, fact, now):
        breakdown["conflict_penalty"] = 1.0
        why.append("存在 conflicts_with 冲突边(扣分,详见 Conflicts 节)")

    try:
        past_valid_to = fact.valid_to is not None and _utc_instant(fact.valid_to) < _utc_instant(now)
    except (TypeError, ValueError):
        past_valid_to = True
    stale = fact.status in (FactStatus.SUPERSEDED, FactStatus.EXPIRED) or past_valid_to
    if stale:
        breakdown["staleness_penalty"] = 1.0
        why.append(f"已过时(状态 {fact.status}/valid_to {fact.valid_to})(扣分)")

    if fact.sensitivity in _SENSITIVE_LEVELS:
        breakdown["sensitivity_penalty"] = 1.0
        why.append(f"敏感级 {fact.sensitivity}(扣分)")

    score = sum(
        (WEIGHTS[key] * value) * (-1.0 if key.endswith("_penalty") else 1.0)
        for key, value in breakdown.items()
    )
    return ScoredCandidate(
        fact=fact,
        score=score,
        breakdown=breakdown,
        why_selected=why,
        has_located_span=located_trust > 0,
        matched_keywords=tuple(dict.fromkeys(keyword for keyword, _ in hits)),
    )


def _trust_levels(cursor: Any, fact_id: str) -> tuple[int, int]:
    """(已定位 span 的最高 trust, 任意证据最高 trust);无证据为 (0, 0)。"""
    row = cursor.execute(
        """
        SELECT
            MAX(CASE WHEN es.span_start >= 0 AND es.span_end > es.span_start
                THEN es.trust_level END) AS located,
            MAX(es.trust_level) AS any_trust
        FROM evidence_spans es
        JOIN fact_evidence fe ON fe.evidence_id = es.evidence_id
        WHERE fe.fact_id = ?
        """,
        (fact_id,),
    ).fetchone()
    located = int(row["located"]) if row and row["located"] is not None else 0
    any_trust = int(row["any_trust"]) if row and row["any_trust"] is not None else 0
    return located, any_trust


def _has_approve(cursor: Any, fact_id: str) -> bool:
    row = cursor.execute(
        "SELECT 1 FROM review_actions WHERE fact_id = ? AND action = 'approve' LIMIT 1",
        (fact_id,),
    ).fetchone()
    return row is not None


def _utc_instant(value: str) -> datetime:
    """Normalize an ISO timestamp; naive legacy timestamps explicitly mean UTC."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _within_validity(fact: FactContract, now: str) -> bool:
    """Compare actual instants; malformed validity boundaries fail closed."""
    try:
        reference = _utc_instant(now)
        return (fact.valid_from is None or _utc_instant(fact.valid_from) <= reference) and (
            fact.valid_to is None or _utc_instant(fact.valid_to) >= reference
        )
    except (TypeError, ValueError):
        return False


def _in_scope(fact: FactContract, filters: dict[str, Any]) -> bool:
    """Recheck exact scope for facts loaded through secondary paths."""
    return (
        fact.tenant_id == filters.get("tenant_id", "")
        and fact.workspace_id == filters.get("workspace_id", "")
        and fact.visibility == filters.get("visibility", "private")
        and (filters.get("entity_id") is None or fact.entity_id == filters["entity_id"])
    )


def _fact_identity(fact: FactContract) -> tuple[Any, ...]:
    scope = (fact.qualifiers or {}).get("scope")
    return (
        fact.entity_id, fact.claim_type, fact.subject, fact.predicate,
        fact.tenant_id, fact.workspace_id, fact.visibility,
        str(scope) if scope is not None else None,
    )


def _has_located_span(cursor: Any, fact_id: str) -> bool:
    return cursor.execute(
        """
        SELECT 1 FROM evidence_spans es
        JOIN fact_evidence fe ON fe.evidence_id = es.evidence_id
        WHERE fe.fact_id = ? AND es.span_start >= 0 AND es.span_end > es.span_start
        LIMIT 1
        """,
        (fact_id,),
    ).fetchone() is not None


def _unresolved_conflicts(
    cursor: Any, fact: FactContract, now: str
) -> list[tuple[FactContract, FactContract]]:
    """Return current, same-key active/quarantined pairs with located evidence."""
    if (
        fact.status not in (FactStatus.ACTIVE, FactStatus.QUARANTINED)
        or fact.claim_type == ClaimType.DERIVED_SUMMARY
        or not _within_validity(fact, now)
        or fact.sensitivity == "secret"
        or (fact.status == FactStatus.QUARANTINED and fact.sensitivity != "normal")
        or not _has_located_span(cursor, fact.fact_id)
    ):
        return []
    rows = cursor.execute(
        """
        SELECT f.* FROM fact_edges e
        JOIN facts f ON f.fact_id = CASE
            WHEN e.from_fact_id = ? THEN e.to_fact_id ELSE e.from_fact_id END
        WHERE e.edge_type = 'conflicts_with' AND (e.from_fact_id = ? OR e.to_fact_id = ?)
        ORDER BY f.fact_id
        """,
        (fact.fact_id, fact.fact_id, fact.fact_id),
    ).fetchall()
    pairs: list[tuple[FactContract, FactContract]] = []
    for row in rows:
        other = FactContract.from_row(row)
        if (
            {fact.status, other.status} != {FactStatus.ACTIVE, FactStatus.QUARANTINED}
            or _fact_identity(fact) != _fact_identity(other)
            or fact.object_value == other.object_value
            or not _within_validity(other, now)
            or other.sensitivity == "secret"
            or (other.status == FactStatus.QUARANTINED and other.sensitivity != "normal")
            or not _has_located_span(cursor, other.fact_id)
        ):
            continue
        pairs.append((fact, other))
    return pairs
