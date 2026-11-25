"""Evidence Pack Compiler(总纲 §4.6):不把记忆碎片直接塞给 LLM,先编译成结构化证据包。

Verified Facts 只收 active 且已定位 span 的事实(编译时机械复验,不信任上游);
冲突双方并列 + warning(C3);未命中 keyword 进 Unknowns;命中的 quarantined
进 Do-Not-Assume(C5)。每次编译落 retrieval_runs + context_packs,trace_id
贯穿,全程可回放。
"""
from __future__ import annotations

import hashlib
import json
import uuid
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from mase_tools.memory.db_core import get_connection

from .admission_gate import PASS, scan_sensitive
from .fact_contract import ClaimType, FactContract, FactStatus, utc_now
from .retrieval import (
    ScoredCandidate,
    _fact_identity,
    _in_scope,
    _unresolved_conflicts,
    _within_validity,
    retrieve_facts,
)

ANSWER_RULES = (
    "使用中文。",
    "明确区分事实、建议、推断。",
    "对无证据部分标注为建议或待确认。",
)

# 英文问题的规则集:硬编码中文规则会让 executor 用中文答英文题(2026-07-08
# POC 取证,判分与可用性双输)。按 pack.question 语言切换。
ANSWER_RULES_EN = (
    "Answer in English.",
    "Clearly separate facts, suggestions, and inferences.",
    "Mark anything without evidence as a suggestion or to-be-confirmed.",
)


@dataclass(frozen=True)
class EvidencePack:
    """结构化证据包(§4.6.1);render_markdown 产出注入用文本。"""

    pack_id: str
    trace_id: str
    question: str
    verified: tuple[dict[str, Any], ...]
    conflicts: tuple[dict[str, Any], ...]
    unknowns: tuple[str, ...]
    do_not_assume: tuple[str, ...]
    warnings: tuple[str, ...]
    token_estimate: int
    created_at: str
    # 弱语义线索(非应答):相似度落在 [hint_floor, threshold) 的 active 普通
    # 事实,供上层追问;不参与 Verified/Conflicts,verifier 不判(UNTAGGED)。
    semantic_hints: tuple[dict[str, Any], ...] = ()
    # supersession 链历史(非现行):verified 事实的旧版本,显式标注被谁取代。
    # 服务 previous/原来 类历史问题;每条带 current_value,绝不与现行值混淆。
    superseded_history: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation for API and audit payloads."""
        return {
            "pack_id": self.pack_id,
            "trace_id": self.trace_id,
            "question": self.question,
            "verified": list(self.verified),
            "conflicts": list(self.conflicts),
            "unknowns": list(self.unknowns),
            "do_not_assume": list(self.do_not_assume),
            "warnings": list(self.warnings),
            "token_estimate": self.token_estimate,
            "created_at": self.created_at,
            "semantic_hints": list(self.semantic_hints),
            "superseded_history": list(self.superseded_history),
        }


def compile_evidence_pack(
    question: str,
    keywords: list[str],
    *,
    entity_id: str | None = None,
    tenant_id: str = "",
    workspace_id: str = "",
    visibility: str = "private",
    top_k: int = 8,
    db_path: str | Path | None = None,
) -> EvidencePack:
    """Compile current evidence within one authorized namespace and persist its audit.

    Namespace defaults match FactContract. top_k limits verified facts after
    admission; quarantined warnings have a separate top_k budget. Unknowns
    describe gaps in the evidence actually supplied for answering.
    """
    if top_k < 0:
        raise ValueError("top_k must not be negative")
    plan, candidates = retrieve_facts(
        keywords, entity_id=entity_id, tenant_id=tenant_id,
        workspace_id=workspace_id, visibility=visibility, db_path=db_path,
    )
    verified: list[dict[str, Any]] = []
    selected: list[ScoredCandidate] = []
    quarantined: list[ScoredCandidate] = []
    warnings: list[str] = []
    do_not_assume: list[str] = []
    now = utc_now()
    with closing(get_connection(db_path)) as conn:
        cursor = conn.cursor()
        for candidate in candidates:
            # Re-read lifecycle and scope at the final injection boundary.
            row = cursor.execute("SELECT * FROM facts WHERE fact_id = ?", (candidate.fact.fact_id,)).fetchone()
            if row is None:
                continue
            fact = FactContract.from_row(row)
            if not _in_scope(fact, plan.filters) or fact.claim_type == ClaimType.DERIVED_SUMMARY:
                continue
            candidate = replace(candidate, fact=fact)
            claim = f"{fact.subject}.{fact.predicate} = {fact.object_value}"
            if fact.status == FactStatus.ACTIVE and len(verified) < top_k:
                spans = _located_spans(cursor, fact.fact_id)
                if not spans:
                    warnings.append(f"active 事实 {fact.fact_id} 无已定位证据,拒绝注入(数据完整性警告)")
                    continue
                if not _within_validity(fact, now):
                    warnings.append(f"active 事实 {fact.fact_id} 不在有效期,拒绝注入")
                    continue
                if fact.sensitivity == "secret":
                    warnings.append(f"active 事实 {fact.fact_id} 含敏感凭据,拒绝注入")
                    continue
                selected.append(candidate)
                verified.append(
                    {
                        "fact_id": fact.fact_id,
                        "claim": claim,
                        "confidence": fact.confidence,
                        "evidence_ref": [
                            f"{s['source_type']}:{s['source_id']} [{s['span_start']}:{s['span_end']}]"
                            for s in spans
                        ],
                        "evidence_ids": [s["evidence_id"] for s in spans],
                        "validity": _validity_line(fact.observed_at, fact.valid_to),
                        "score": round(candidate.score, 4),
                        "why_selected": list(candidate.why_selected),
                    }
                )
            elif fact.status == FactStatus.QUARANTINED and len(quarantined) < top_k:
                quarantined.append(candidate)
                if fact.sensitivity == "secret":
                    do_not_assume.append(f"不得使用敏感内容:{fact.fact_id}(sensitivity=secret)")
                else:
                    do_not_assume.append(f"不要把未审核事实当已确认:{claim}(quarantined,待 review)")

        conflicts = _collect_conflicts(cursor, [*selected, *quarantined], now=now)
        semantic_hints = _collect_semantic_hints(cursor, plan, now=now)
        superseded_history = _collect_superseded_history(cursor, verified)

    covered = {kw for c in selected for kw in c.matched_keywords}
    unknowns = tuple(
        f"尚无记忆事实覆盖:{_unknown_label(kw)}(缺少可用已验证证据)"
        for kw in keywords if kw and kw.strip() and kw not in covered
    )
    pack = EvidencePack(
        pack_id=f"cp_{uuid.uuid4().hex}",
        trace_id=plan.trace_id,
        question=question,
        verified=tuple(verified),
        conflicts=tuple(conflicts),
        unknowns=unknowns,
        do_not_assume=tuple(do_not_assume),
        warnings=tuple(warnings),
        token_estimate=0,
        created_at=utc_now(),
        semantic_hints=semantic_hints,
        superseded_history=superseded_history,
    )
    pack = replace(pack, token_estimate=len(render_markdown(pack)) // 4)
    _persist_audit(pack, plan, candidates, db_path=db_path)
    return pack


_HISTORY_PER_CHAIN = 3
_HISTORY_TOTAL_CAP = 6


def _collect_superseded_history(
    cursor: Any, verified: list[dict[str, Any]]
) -> tuple[dict[str, Any], ...]:
    """Follow old versions from verified seeds, never across identity or scope.

    Legacy edges may predate namespace fixes. Do not walk upward to an
    unverified chain head or traverse a mismatched intermediate node.
    """
    history: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in verified:
        if len(history) >= _HISTORY_TOTAL_CAP:
            break
        row = cursor.execute("SELECT * FROM facts WHERE fact_id = ?", (entry["fact_id"],)).fetchone()
        if row is None:
            continue
        current = FactContract.from_row(row)
        pending = [current.fact_id]
        seen.add(current.fact_id)
        chain_count = 0
        while pending and chain_count < _HISTORY_PER_CHAIN and len(history) < _HISTORY_TOTAL_CAP:
            source_id = pending.pop(0)
            rows = cursor.execute(
                """
                SELECT f.* FROM fact_edges e JOIN facts f ON f.fact_id = e.to_fact_id
                WHERE e.from_fact_id = ? AND e.edge_type = 'supersedes'
                ORDER BY f.observed_at DESC, f.fact_id
                """,
                (source_id,),
            ).fetchall()
            for node in rows:
                older = FactContract.from_row(node)
                if (
                    older.fact_id in seen
                    or older.status != FactStatus.SUPERSEDED
                    or _fact_identity(older) != _fact_identity(current)
                    or older.sensitivity == "secret"
                    or not _located_spans(cursor, older.fact_id)
                ):
                    continue
                seen.add(older.fact_id)
                history.append(
                    {
                        "fact_id": older.fact_id,
                        "claim": f"{older.subject}.{older.predicate} = {older.object_value}",
                        "observed_at": older.observed_at,
                        "current_value": current.object_value,
                    }
                )
                pending.append(older.fact_id)
                chain_count += 1
                if chain_count >= _HISTORY_PER_CHAIN or len(history) >= _HISTORY_TOTAL_CAP:
                    break
    return tuple(history)


def render_markdown(pack: EvidencePack) -> str:
    """§4.6.2 模板:五节 + Answer Rules;token_estimate 不进正文(渲染稳定)。"""
    lines = [
        "# Memory Evidence Pack",
        "",
        "## User Question",
        pack.question,
        "",
        "## Verified Facts",
    ]
    if pack.verified:
        for entry in pack.verified:
            lines.append(
                f"- [fact_id={entry['fact_id']} status=active confidence={entry['confidence']}]"
            )
            lines.append(f"  Claim: {entry['claim']}")
            lines.append(f"  Evidence: {'; '.join(entry['evidence_ref'])}")
            lines.append(f"  Validity: {entry['validity']}")
            lines.append(f"  Why: {'; '.join(entry['why_selected'])}")
    else:
        lines.append("- 无(没有可注入的已验证事实)")
    lines += ["", "## Conflicts"]
    if pack.conflicts:
        for conflict in pack.conflicts:
            lines.append(f"- {conflict['warning']}")
            for side in conflict["sides"]:
                lines.append(f"  - [{side['status']}] {side['claim']} (fact_id={side['fact_id']})")
    else:
        lines.append("- None detected.")
    lines += ["", "## Unknowns"]
    lines += [f"- {u}" for u in pack.unknowns] or ["- None."]
    lines += ["", "## Do Not Assume"]
    lines += [f"- {d}" for d in pack.do_not_assume] or ["- None."]
    if pack.superseded_history:
        # 条件节:supersession 旧版本,服务 previous/原来 类历史问题。
        lines += ["", "## Superseded History(非现行)"]
        for item in pack.superseded_history:
            observed = f",observed {item['observed_at']}" if item.get("observed_at") else ""
            lines.append(
                f"- 历史值(已被取代{observed},现行值为 {item['current_value']},不得作为现行值):{item['claim']}"
            )
    if pack.semantic_hints:
        # 条件节(同 Warnings 先例):无线索时渲染逐字节不变。
        lines += ["", "## Weak Semantic Hints(非应答)"]
        for hint in pack.semantic_hints:
            lines.append(
                f"- 可能相关(相似度 {hint['similarity']},不作应答依据,可向用户确认):{hint['claim']}"
            )
    if pack.warnings:
        lines += ["", "## Warnings"]
        lines += [f"- {w}" for w in pack.warnings]
    lines += ["", "## Answer Rules"]
    from mase.topic_threads import detect_text_language

    rules = ANSWER_RULES_EN if detect_text_language(pack.question) == "en" else ANSWER_RULES
    lines += [f"- {rule}" for rule in rules]
    return "\n".join(lines) + "\n"


def _unknown_label(keyword: str) -> str:
    # Unknowns are reused in refusal text; do not echo quarantined PII/secrets.
    return keyword if scan_sensitive(keyword).action == PASS else "[敏感查询值已隐藏]"


def _validity_line(observed_at: str, valid_to: str | None) -> str:
    line = f"active since {observed_at}"
    if valid_to:
        line += f", until {valid_to}"
    return line


def _located_spans(cursor: Any, fact_id: str) -> list[Any]:
    return cursor.execute(
        """
        SELECT es.* FROM evidence_spans es
        JOIN fact_evidence fe ON fe.evidence_id = es.evidence_id
        WHERE fe.fact_id = ? AND es.span_start >= 0 AND es.span_end > es.span_start
        ORDER BY es.created_at, es.evidence_id
        """,
        (fact_id,),
    ).fetchall()


def _collect_semantic_hints(
    cursor: Any, plan: Any, *, now: str
) -> tuple[dict[str, Any], ...]:
    """Expose only current, scoped, nonsensitive facts as non-answer hints."""
    hint_refs = (plan.filters.get("semantic") or {}).get("hints") or []
    hints: list[dict[str, Any]] = []
    for ref in hint_refs:
        row = cursor.execute("SELECT * FROM facts WHERE fact_id = ?", (str(ref["fact_id"]),)).fetchone()
        if row is None:
            continue
        fact = FactContract.from_row(row)
        if (
            fact.status != FactStatus.ACTIVE or fact.sensitivity != "normal"
            or fact.claim_type == ClaimType.DERIVED_SUMMARY
            or not _in_scope(fact, plan.filters) or not _within_validity(fact, now)
            or not _located_spans(cursor, fact.fact_id)
        ):
            continue
        hints.append({
            "fact_id": fact.fact_id,
            "claim": f"{fact.subject}.{fact.predicate} = {fact.object_value}",
            "similarity": ref["similarity"],
        })
    return tuple(hints)


def _collect_conflicts(
    cursor: Any, selected: list[ScoredCandidate], *, now: str
) -> list[dict[str, Any]]:
    """Render only unresolved pairs, using the same predicate as score penalties."""
    seen_pairs: set[frozenset[str]] = set()
    conflicts: list[dict[str, Any]] = []
    for candidate in selected:
        for pair in _unresolved_conflicts(cursor, candidate.fact, now):
            identity = frozenset(fact.fact_id for fact in pair)
            if identity in seen_pairs:
                continue
            seen_pairs.add(identity)
            conflicts.append({
                "warning": "同键事实存在未裁决冲突,注入双方供参考,勿单边采信",
                "sides": [
                    {
                        "fact_id": fact.fact_id,
                        "claim": f"{fact.subject}.{fact.predicate} = {fact.object_value}",
                        "status": fact.status,
                    }
                    for fact in sorted(pair, key=lambda fact: fact.fact_id)
                ],
            })
    return conflicts


def _persist_audit(
    pack: EvidencePack,
    plan: Any,
    candidates: list[ScoredCandidate],
    *,
    db_path: str | Path | None,
) -> None:
    now = utc_now()
    with closing(get_connection(db_path)) as conn, conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO retrieval_runs
                (retrieval_id, trace_id, query, plan_json, candidates_json, selected_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"ret_{uuid.uuid4().hex}",
                pack.trace_id,
                pack.question,
                plan.to_json(),
                json.dumps([c.to_dict() for c in candidates], ensure_ascii=False),
                json.dumps(
                    {
                        "verified_fact_ids": [v["fact_id"] for v in pack.verified],
                        "conflicts": list(pack.conflicts),
                        "warnings": list(pack.warnings),
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )
        cursor.execute(
            """
            INSERT INTO context_packs
                (context_pack_id, trace_id, question_hash, fact_ids_json, evidence_ids_json,
                 conflicts_json, unknowns_json, token_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pack.pack_id,
                pack.trace_id,
                hashlib.sha256(pack.question.encode("utf-8")).hexdigest(),
                json.dumps([v["fact_id"] for v in pack.verified], ensure_ascii=False),
                json.dumps(
                    [eid for v in pack.verified for eid in v["evidence_ids"]], ensure_ascii=False
                ),
                json.dumps(list(pack.conflicts), ensure_ascii=False),
                json.dumps(list(pack.unknowns), ensure_ascii=False),
                pack.token_estimate,
                now,
            ),
        )
