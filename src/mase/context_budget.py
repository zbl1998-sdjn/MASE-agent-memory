"""Deterministic packing of complete evidence blocks within a context budget.

No models, tokenizer downloads, storage, or process-global state are used here.
A caller may provide its model's tokenizer. Without one, a requested token cap
uses UTF-8 byte length as a deliberately conservative accounting unit, not an
assertion about a provider's actual usage.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ContextBlock:
    """An indivisible evidence block with independent selection/display order."""

    key: str
    text: str
    priority: int = 0
    order: int = 0


@dataclass(frozen=True)
class PackedContext:
    """Serialized context and a replayable explanation of its selected blocks."""

    text: str
    selected_keys: tuple[str, ...]
    omitted: tuple[tuple[str, str], ...]
    max_chars: int
    max_tokens: int | None
    used_tokens: int | None
    token_count_method: str

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-compatible budget diagnostics without copying memory text."""
        return {
            "used_chars": len(self.text),
            "max_chars": self.max_chars,
            "max_tokens": self.max_tokens,
            "used_tokens": self.used_tokens,
            "token_count_method": self.token_count_method,
            "selected_keys": list(self.selected_keys),
            "omitted": [{"key": key, "reason": reason} for key, reason in self.omitted],
        }


def pack_context_blocks(
    blocks: Iterable[ContextBlock],
    *,
    max_chars: int,
    max_tokens: int | None = None,
    token_counter: Callable[[str], int] | None = None,
    prefix: str = "",
    separator: str = "\n",
) -> PackedContext:
    """Select whole blocks; account for the final header, labels and separators.

    Lower priority values are selected first. Accepted blocks are displayed by
    their order field. A block that cannot fit is skipped so smaller later evidence
    can still be included. Duplicate keys are not counted as independent evidence.
    """
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 0:
        raise ValueError("max_chars must be a non-negative integer")
    if max_tokens is not None and (
        isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 0
    ):
        raise ValueError("max_tokens must be a non-negative integer")

    counter = token_counter or (lambda text: len(text.encode("utf-8")))
    count_method = (
        "not_requested" if max_tokens is None
        else "provided_counter" if token_counter is not None
        else "utf8_bytes_conservative"
    )

    def count(text: str) -> int:
        value = counter(text)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("token_counter must return a non-negative integer")
        return value

    def rejection(text: str) -> str:
        if len(text) > max_chars:
            return "character_budget"
        if max_tokens is not None and count(text) > max_tokens:
            return "token_budget"
        return ""

    candidates = sorted(enumerate(blocks), key=lambda item: (item[1].priority, item[0]))
    chosen: list[tuple[int, ContextBlock]] = []
    used_chars = len(prefix)
    omitted: list[tuple[str, str]] = []
    seen: set[str] = set()

    if rejection(prefix):
        return PackedContext(
            "", (), tuple((block.key, "header_budget") for _, block in candidates),
            max_chars, max_tokens, 0 if max_tokens is not None else None, count_method,
        )

    def render(items: list[tuple[int, ContextBlock]]) -> str:
        ordered = sorted(items, key=lambda item: (item[1].order, item[0]))
        return separator.join(part for part in (prefix, *(block.text for _, block in ordered)) if part)

    for item in candidates:
        _, block = item
        if not block.text.strip():
            omitted.append((block.key, "empty"))
            continue
        if block.key in seen:
            omitted.append((block.key, "duplicate"))
            continue
        added_chars = len(block.text) + (len(separator) if prefix or chosen else 0)
        if used_chars + added_chars > max_chars:
            omitted.append((block.key, "character_budget"))
            continue
        # Character accounting is additive regardless of display order. Avoid
        # re-rendering a full context for every rejected long-history candidate.
        if max_tokens is not None and count(render([*chosen, item])) > max_tokens:
            omitted.append((block.key, "token_budget"))
            continue
        chosen.append(item)
        seen.add(block.key)
        used_chars += added_chars

    text = render(chosen)
    ordered_chosen = sorted(chosen, key=lambda item: (item[1].order, item[0]))
    return PackedContext(
        text=text,
        selected_keys=tuple(block.key for _, block in ordered_chosen),
        omitted=tuple(omitted),
        max_chars=max_chars,
        max_tokens=max_tokens,
        used_tokens=count(text) if max_tokens is not None else None,
        token_count_method=count_method,
    )


__all__ = ["ContextBlock", "PackedContext", "pack_context_blocks"]
