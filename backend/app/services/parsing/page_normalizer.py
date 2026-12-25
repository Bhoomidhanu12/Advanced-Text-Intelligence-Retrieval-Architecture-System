"""Normalize LiteParse pages into zero-based physical page texts."""

from __future__ import annotations

from typing import Any, Sequence

from app.errors import AppError


def page_text_from_liteparse_page(page: Any) -> str:
    """Prefer page.text; fall back to joining text_items in order."""
    text = getattr(page, "text", None)
    if isinstance(text, str):
        return text
    items = getattr(page, "text_items", None) or []
    parts: list[str] = []
    for item in items:
        t = getattr(item, "text", None)
        if t:
            parts.append(str(t))
    return "\n".join(parts) if parts else ""


def normalize_liteparse_pages(
    pages: Sequence[Any],
    *,
    expected_page_count: int,
) -> list[str]:
    """Map LiteParse 1-based page_num → zero-based index; keep empty pages.

    Fails safely if a page cannot be aligned or counts disagree.
    """
    if expected_page_count <= 0:
        raise AppError("empty_pdf", "PDF has no pages", status_code=400)

    by_index: dict[int, str] = {}
    for page in pages:
        page_num = getattr(page, "page_num", None)
        if page_num is None:
            raise AppError(
                "page_alignment_error",
                "LiteParse page missing page_num; cannot align to PDF pages",
                status_code=502,
            )
        try:
            num = int(page_num)
        except (TypeError, ValueError) as exc:
            raise AppError(
                "page_alignment_error",
                f"Invalid LiteParse page_num={page_num!r}",
                status_code=502,
            ) from exc
        # LiteParse page_num is 1-based document position
        idx = num - 1
        if idx < 0 or idx >= expected_page_count:
            raise AppError(
                "page_alignment_error",
                f"LiteParse page_num={num} out of range for page_count={expected_page_count}",
                status_code=502,
            )
        if idx in by_index:
            raise AppError(
                "page_alignment_error",
                f"Duplicate LiteParse page_num={num}",
                status_code=502,
            )
        by_index[idx] = page_text_from_liteparse_page(page)

    if len(by_index) != expected_page_count:
        missing = [i for i in range(expected_page_count) if i not in by_index]
        raise AppError(
            "page_alignment_error",
            "LiteParse page count does not match PDF page count; "
            f"got {len(by_index)} aligned pages, expected {expected_page_count}; "
            f"missing indices={missing[:20]}",
            status_code=502,
        )

    # Explicit empty strings for pages with no OCR/text
    return [by_index[i] for i in range(expected_page_count)]
