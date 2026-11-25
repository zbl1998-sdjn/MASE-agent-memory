"""fact-sheet 构建器共享的文本和元数据 helper。"""
from __future__ import annotations

import json
import re
from typing import Any


def strip_memory_prefixes(content: str, keep_user: bool = False) -> str:
    """去掉 User:/Assistant:/Summary:/Entities: 等记忆包装前缀。"""
    if not content:
        return ""
    text = content
    for marker in ("\nSummary:", "\nEntities:", "\nsummary=", "\nentities="):
        idx = text.find(marker)
        if idx > 0:
            text = text[:idx]
    if not keep_user and text.startswith("User: "):
        asst_idx = text.find("\nAssistant: ")
        if 0 < asst_idx < 600:
            text = text[asst_idx + len("\nAssistant: "):]
    return text.strip()


def extract_focused_window(
    content: str,
    terms_sorted: list[str],
    radius: int = 220,
    max_windows: int = 4,
) -> str:
    """返回覆盖不同查询词的原文窗口，保留匹配词的完整字符跨度。"""
    if not content or radius <= 0 or max_windows <= 0:
        return ""
    # 在原文上定位，避免 lower() 扩展 Unicode 字符后导致偏移错位。
    # 先取每个词的第一次命中，再取第二次；高频词不能耗尽全部名额。
    terms = list(dict.fromkeys(term for term in terms_sorted if term))
    iterators = [re.finditer(re.escape(term), content, flags=re.IGNORECASE) for term in terms]
    spans: list[tuple[int, int, int]] = []
    max_match_collect = max(8, max_windows * 2)
    for _ in range(2):
        for term_index, matches in enumerate(iterators):
            match = next(matches, None)
            if match is not None:
                spans.append((match.start(), match.end(), term_index))
            if len(spans) >= max_match_collect:
                break
        if len(spans) >= max_match_collect:
            break
    if not spans:
        return content[: 2 * radius] + ("…" if len(content) > 2 * radius else "")

    merged: list[tuple[int, int, set[int]]] = []
    for start, end, term_index in sorted(spans):
        lo = max(0, start - radius)
        hi = min(len(content), end + radius)
        if merged and lo <= merged[-1][1] + 40:
            old_lo, old_hi, covered = merged[-1]
            merged[-1] = (old_lo, max(old_hi, hi), covered | {term_index})
        else:
            merged.append((lo, hi, {term_index}))

    # 在窗口数有限时优先覆盖尚未出现的查询词，再恢复原文顺序。
    selected: list[tuple[int, int, set[int]]] = []
    covered_terms: set[int] = set()
    while merged and len(selected) < max_windows:
        best = max(
            range(len(merged)),
            key=lambda index: (
                len(merged[index][2] - covered_terms),
                len(merged[index][2]),
                -merged[index][0],
            ),
        )
        window = merged.pop(best)
        selected.append(window)
        covered_terms.update(window[2])
    snippets: list[str] = []
    for lo, hi, _ in sorted(selected, key=lambda window: window[0]):
        prefix = "…" if lo > 0 else ""
        suffix = "…" if hi < len(content) else ""
        snippets.append(f"{prefix}{content[lo:hi]}{suffix}")
    return " || ".join(snippets)


def _parse_metadata(row: dict[str, Any]) -> dict[str, Any]:
    """从搜索结果行中容错解析 metadata，仅接受 JSON object。"""
    raw = row.get("metadata")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return raw if isinstance(raw, dict) else {}


__all__ = ["strip_memory_prefixes", "extract_focused_window", "_parse_metadata"]
