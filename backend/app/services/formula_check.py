"""Decide whether mathematical notation in a claim can be trusted.

Plain PDF text loses superscripts, subscripts, fraction bars and radical extents, so a
claim can match the extracted text exactly and still be wrong (``10000^(2i/d)`` read as
``100002i/d``). Nothing here reconstructs a formula. It only says when one cannot be
confirmed, using span sizes and baselines from the source PDF where they are available.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass

import pymupdf

logger = logging.getLogger(__name__)

_LATEX = re.compile(r"\\[a-zA-Z]+|\\\(|\\\[|_\{")
_SYMBOLS = re.compile("[√∑∏∫≤≥≈∝∈∂∇^⁰¹²³⁴-ₜ]")
_SIMPLE_ASSIGNMENT = re.compile(r"(?<![\w/])[^\W\d]\w{0,11}\s*=\s*\d+(?:\.\d+)?(?![\w/])")
_FUNCTION = re.compile(r"\b(?:softmax|sin|cos|tanh|max|min|log|exp|sqrt|Concat|Attention|MultiHead|FFN|LayerNorm|O)\s*\(")
# Shapes that flattened exponents typically leave behind.
_FLATTENED = re.compile(r"\d{4,}[a-zA-Z]|\d−\d|\b10-\d|\d\s*[·×]\s*10\d")
_OPERATOR = re.compile(r"\w\s+[+×÷]\s+\w")
_STRIP = ".,;:()[]{}\"'?!"


@dataclass(frozen=True)
class PageLayout:
    """Whitespace tokens of a page, and those containing raised or lowered characters."""

    tokens: frozenset[str]
    raised: frozenset[str]
    lowered: frozenset[str]

    def __or__(self, other: "PageLayout") -> "PageLayout":
        return PageLayout(self.tokens | other.tokens, self.raised | other.raised, self.lowered | other.lowered)


def _tokens(text: str) -> list[str]:
    cleaned = unicodedata.normalize("NFKC", text).replace("−", "-")
    return [t for t in (w.strip(_STRIP) for w in cleaned.split()) if t]


def looks_like_formula(claim: str) -> bool:
    if _LATEX.search(claim) or _SYMBOLS.search(claim) or _FUNCTION.search(claim):
        return True
    if _FLATTENED.search(claim) or _OPERATOR.search(claim):
        return True
    return "=" in _SIMPLE_ASSIGNMENT.sub(" ", claim)  # "h = 8" is ordinary prose


def formula_problem(claim: str, layout: PageLayout | None) -> str | None:
    """Why the claim's notation cannot be confirmed, or ``None`` if nothing is in doubt."""
    words = set(_tokens(claim))
    if layout:
        lost = sorted(t for t in words & layout.raised if len(t) >= 3)
        if lost:
            return "Superscript layout is lost in the extracted text; check the page"
    if not looks_like_formula(claim):
        return None
    if _LATEX.search(claim) or _SYMBOLS.search(claim):
        return "Formula with roots, powers or markup cannot be confirmed from extracted text"
    if _FLATTENED.search(claim):
        return "Possible lost exponent or missing symbol; check the page"
    if "\n" in claim.strip():
        return "Displayed formula over several lines; fraction and index layout cannot be confirmed"
    if claim.count("(") != claim.count(")") or claim.count("[") != claim.count("]"):
        return "Unbalanced brackets; a symbol may be missing"
    if layout is None:
        return "The page layout could not be inspected, so the formula is unconfirmed"
    if words & (layout.raised | layout.lowered):
        return "Superscript or subscript layout is lost in the extracted text; check the page"
    if not words <= layout.tokens:
        return "The formula could not be located in the page layout"
    return None


def page_layout(page: "pymupdf.Page") -> PageLayout:
    tokens: set[str] = set()
    raised: set[str] = set()
    lowered: set[str] = set()
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text")]
            if not spans:
                continue
            main = max(spans, key=lambda s: (round(s["size"], 1), len(s["text"].strip())))
            size, baseline = main["size"], main["origin"][1]
            text, marks = "", []
            for span in spans:
                shift = span["origin"][1] - baseline
                small = span["size"] < 0.85 * size
                mark = 0
                if span.get("flags", 0) & 1 or (small and shift < -1.5):
                    mark = 1
                elif small and shift > 0.8:
                    mark = -1
                text += span["text"]
                marks += [mark] * len(span["text"])
            for found in re.finditer(r"\S+", text):
                here = set(marks[found.start() : found.end()])
                for token in _tokens(found.group()):
                    tokens.add(token)
                    if 1 in here:
                        raised.add(token)
                    if -1 in here:
                        lowered.add(token)
    return PageLayout(frozenset(tokens), frozenset(raised), frozenset(lowered))


class LayoutReader:
    """Page layouts of stored PDFs, read once each."""

    def __init__(self, store) -> None:
        self._store = store
        self._cache: dict[tuple[str, int], PageLayout | None] = {}

    def for_pages(self, document_id: str, page_indices: list[int]) -> PageLayout | None:
        """``None`` unless every page could be read and has a text layer."""
        found: PageLayout | None = None
        for index in page_indices:
            key = (document_id, index)
            if key not in self._cache:
                self._cache[key] = self._read(*key)
            layout = self._cache[key]
            if layout is None:
                return None
            found = layout if found is None else found | layout
        return found

    def _read(self, document_id: str, index: int) -> PageLayout | None:
        try:
            with pymupdf.open(self._store.pdf_path(document_id)) as doc:
                if not 0 <= index < doc.page_count:
                    return None
                layout = page_layout(doc[index])
        except Exception:  # unreadable or missing source: formulas stay unconfirmed
            logger.warning("Could not read page layout for %s page %s", document_id, index, exc_info=True)
            return None
        return layout if layout.tokens else None

    def for_evidence(self, records) -> dict[str, PageLayout | None]:
        return {r.evidence_id: self.for_pages(r.document_id, list(r.physical_page_indices)) for r in records}
