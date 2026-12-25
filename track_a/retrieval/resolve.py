"""Resolve predicted leaf titles to stable leaf IDs and section text."""

from __future__ import annotations

from dataclasses import dataclass

from track_a.preprocessing.toc import BookToc, TocNode


@dataclass
class ResolvedLeaf:
    book_id: str
    leaf_id: str
    leaf_title: str
    display: str
    section_path: str
    page_start: int | None
    page_end: int | None
    text: str
    valid: bool
    reason: str = ""


def resolve_prediction(book: BookToc, prediction: str) -> ResolvedLeaf:
    pred = (prediction or "").strip()
    # Exact display match first, then title
    for n in book.leaves():
        if pred == n.display or pred == n.title:
            return _ok(book, n)
        # Tolerate optional "leaf " prefix from ToC serialization
        if pred == f"leaf {n.display}" or pred == f"leaf {n.title}":
            return _ok(book, n)
    return ResolvedLeaf(
        book_id=book.book_id,
        leaf_id="",
        leaf_title=pred,
        display=pred,
        section_path="",
        page_start=None,
        page_end=None,
        text="",
        valid=False,
        reason="prediction not in book leaf set",
    )


def _ok(book: BookToc, n: TocNode) -> ResolvedLeaf:
    return ResolvedLeaf(
        book_id=book.book_id,
        leaf_id=n.node_id,
        leaf_title=n.title,
        display=n.display,
        section_path=n.section_path,
        page_start=n.page_start,
        page_end=n.page_end,
        text=n.text,
        valid=True,
    )


def book_isolate_check(book_a: BookToc, book_b: BookToc, pred: str) -> bool:
    """True if pred resolves in A but not B (candidate isolation property)."""
    return resolve_prediction(book_a, pred).valid and not resolve_prediction(book_b, pred).valid
