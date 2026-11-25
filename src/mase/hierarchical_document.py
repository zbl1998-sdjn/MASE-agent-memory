"""Deterministic hierarchical document index with exact source spans."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mase.contracts.fact_contract import FactContract

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,}|[\u4e00-\u9fff]{2,}")


@dataclass(frozen=True)
class DocumentEvidence:
    """Exact evidence span returned by a hierarchical section."""

    source_id: str
    section_id: str
    section_path: tuple[str, ...]
    span_start: int
    span_end: int
    quote: str
    quote_hash: str


@dataclass(frozen=True)
class DocumentSection:
    """One Markdown section with global source offsets."""

    section_id: str
    source_id: str
    title: str
    level: int
    parent_id: str | None
    path: tuple[str, ...]
    start: int
    end: int
    text: str

    def locate(self, quote: str) -> DocumentEvidence:
        """Locate a quote exactly; ambiguous or absent evidence fails visibly."""
        needle = str(quote or "")
        if not needle:
            raise ValueError("quote must be non-empty")
        local = self.text.find(needle)
        if local < 0:
            raise ValueError(f"quote not found in section {self.section_id}")
        if self.text.find(needle, local + 1) >= 0:
            raise ValueError(f"quote is ambiguous in section {self.section_id}")
        span_start = self.start + local
        span_end = span_start + len(needle)
        return DocumentEvidence(
            source_id=self.source_id,
            section_id=self.section_id,
            section_path=self.path,
            span_start=span_start,
            span_end=span_end,
            quote=needle,
            quote_hash=hashlib.sha256(needle.encode("utf-8")).hexdigest(),
        )


@dataclass(frozen=True)
class DocumentSearchHit:
    """Ranked section hit with an explainable score."""

    section: DocumentSection
    score: float
    matched_terms: tuple[str, ...]

    @property
    def breadcrumb(self) -> tuple[str, ...]:
        return self.section.path


@dataclass(frozen=True)
class HierarchicalDocumentIndex:
    """Immutable per-document section tree."""

    source_id: str
    source_text: str
    sections: tuple[DocumentSection, ...]

    def search(self, query: str, *, top_k: int = 5) -> list[DocumentSearchHit]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        terms = _terms(query)
        if not terms:
            return []
        hits: list[DocumentSearchHit] = []
        for section in self.sections:
            title_terms = set(_terms(section.title))
            body_terms = set(_terms(section.text))
            path_terms = set(_terms(" ".join(section.path[:-1])))
            matched = tuple(sorted(terms & (title_terms | body_terms | path_terms)))
            if not matched:
                continue
            title_hits = len(terms & title_terms)
            body_hits = len(terms & body_terms)
            path_hits = len(terms & path_terms)
            score = float(title_hits * 4 + body_hits * 2 + path_hits)
            hits.append(DocumentSearchHit(section=section, score=score, matched_terms=matched))
        hits.sort(key=lambda item: (-item.score, item.section.level, item.section.start))
        return hits[:top_k]

    def to_manifest(self) -> dict[str, Any]:
        """Return a serializable tree manifest without duplicating full document text."""
        return {
            "source_id": self.source_id,
            "source_sha256": hashlib.sha256(self.source_text.encode("utf-8")).hexdigest(),
            "sections": [
                {
                    "section_id": section.section_id,
                    "title": section.title,
                    "level": section.level,
                    "parent_id": section.parent_id,
                    "path": list(section.path),
                    "start": section.start,
                    "end": section.end,
                }
                for section in self.sections
            ],
        }


def _terms(text: str) -> set[str]:
    return {match.group(0).lower() for match in _TOKEN.finditer(str(text or ""))}


def build_document_index(text: str, *, source_id: str) -> HierarchicalDocumentIndex:
    """Build a Markdown heading tree while retaining global character offsets."""
    source = str(text or "")
    identifier = str(source_id or "").strip()
    if not identifier:
        raise ValueError("source_id must be non-empty")
    matches = list(_HEADING.finditer(source))
    if not matches:
        section_id = hashlib.sha256(f"{identifier}:root".encode()).hexdigest()[:16]
        section = DocumentSection(
            section_id=section_id,
            source_id=identifier,
            title=identifier,
            level=1,
            parent_id=None,
            path=(identifier,),
            start=0,
            end=len(source),
            text=source,
        )
        return HierarchicalDocumentIndex(identifier, source, (section,))
    sections: list[DocumentSection] = []
    stack: list[DocumentSection] = []
    for index, match in enumerate(matches):
        level = len(match.group(1))
        title = match.group(2).strip()
        start = match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(source)
        while stack and stack[-1].level >= level:
            stack.pop()
        parent = stack[-1] if stack else None
        path = (*parent.path, title) if parent else (title,)
        identity = f"{identifier}:{start}:{level}:{title}"
        section = DocumentSection(
            section_id=hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16],
            source_id=identifier,
            title=title,
            level=level,
            parent_id=parent.section_id if parent else None,
            path=path,
            start=start,
            end=end,
            text=source[start:end],
        )
        sections.append(section)
        stack.append(section)
    return HierarchicalDocumentIndex(identifier, source, tuple(sections))


def propose_indexed_document_claim(
    contract: FactContract,
    *,
    index: HierarchicalDocumentIndex,
    section: DocumentSection,
    quote: str,
    trust_level: int,
    db_path: str | Path | None = None,
) -> FactContract:
    """Bind an indexed section quote and submit it through the governance gate.

    The selected section must belong to ``index`` and the quote must have one
    unambiguous location in the complete source document.  This keeps the
    evidence offsets stored by the canonical fact store aligned with the
    hierarchy's global offsets.
    """
    indexed = next((item for item in index.sections if item.section_id == section.section_id), None)
    if indexed != section or section.source_id != index.source_id:
        raise ValueError("section does not belong to the supplied document index")
    evidence = section.locate(quote)
    first = index.source_text.find(evidence.quote)
    if first != evidence.span_start or index.source_text.find(evidence.quote, first + 1) >= 0:
        raise ValueError("quote must be unique in the complete source document")

    # Lazy import preserves the contracts -> governance -> retrieval dependency direction.
    from mase.governance.fact_store import propose_fact

    return propose_fact(
        contract,
        evidence.quote,
        source_type="hierarchical_document",
        source_id=index.source_id,
        trust_level=trust_level,
        source_full_text=index.source_text,
        db_path=db_path,
    )


__all__ = [
    "DocumentEvidence",
    "DocumentSearchHit",
    "DocumentSection",
    "HierarchicalDocumentIndex",
    "build_document_index",
    "propose_indexed_document_claim",
]
