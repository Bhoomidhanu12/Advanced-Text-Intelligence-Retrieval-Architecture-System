"""LiteParse + OCRia-nano-1.5 optional extraction adapter (M11.2).

Native bookmarks and page labels come from the existing PyMuPDF shell.
LiteParse supplies per-page text only. Markdown headings are never treated
as native PDF bookmarks.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from app.config import Settings
from app.errors import AppError
from app.models.structure import ParseResult
from app.services.parsing.existing_parser import assemble_structure, read_pdf_shell_metadata
from app.services.parsing.page_normalizer import normalize_liteparse_pages

logger = logging.getLogger(__name__)

OCRIA_PACKAGE = "ocria-nano"
OCRIA_MODEL_LABEL = "OCRia-nano-1.5"


def liteparse_package_available() -> tuple[bool, str | None]:
    """Return (ok, error_message). Does not download models."""
    try:
        # Importing LiteParse loads the native extension.
        from liteparse import LiteParse  # noqa: F401

        return True, None
    except Exception as exc:  # ImportError / OSError / DLL policy
        return False, f"liteparse package/native extension unavailable: {exc}"


def ocria_model_available() -> tuple[bool, str | None, list[dict[str, Any]]]:
    """Check installed model packages via liteparse.models.list (no pull)."""
    try:
        from liteparse import models
    except Exception as exc:
        return False, f"Cannot import liteparse.models: {exc}", []
    try:
        installed = models.list()
    except Exception as exc:
        return False, f"Cannot list LiteParse models: {exc}", []
    rows = [
        {
            "name": m.name,
            "version": m.version,
            "complete": bool(m.complete),
            "size_bytes": m.size_bytes,
        }
        for m in installed
    ]
    for m in installed:
        if m.name == OCRIA_PACKAGE and m.complete:
            return True, None, rows
    return (
        False,
        f"Model '{OCRIA_PACKAGE}' ({OCRIA_MODEL_LABEL}) not installed. "
        "Run: lit models pull ocria-nano",
        rows,
    )


def parse_with_liteparse(
    document_id: str,
    pdf_path: str,
    settings: Settings,
) -> ParseResult:
    ok, err = liteparse_package_available()
    if not ok:
        raise AppError(
            "liteparse_unavailable",
            err or "liteparse unavailable",
            status_code=503,
        )

    model_ok, model_err, _ = ocria_model_available()
    if not model_ok:
        raise AppError(
            "liteparse_model_unavailable",
            model_err or "OCRia model unavailable",
            status_code=503,
        )

    page_count, labels, toc, has_native = read_pdf_shell_metadata(pdf_path)

    try:
        from liteparse import LiteParse
        import liteparse as liteparse_mod
    except Exception as exc:
        raise AppError(
            "liteparse_unavailable",
            f"Failed to import LiteParse: {exc}",
            status_code=503,
        ) from exc

    parser_version = getattr(liteparse_mod, "__version__", None)
    ocr_backend = settings.liteparse_ocr_backend
    t0 = time.perf_counter()
    try:
        parser = LiteParse(
            ocr_backend=ocr_backend,
            ocr_enabled=True,
            output_format="text",
            quiet=True,
        )
        raw = parser.parse(pdf_path)
    except AppError:
        raise
    except Exception as exc:
        raise AppError(
            "liteparse_failed",
            f"LiteParse extraction failed: {exc}",
            status_code=502,
        ) from exc
    duration_ms = (time.perf_counter() - t0) * 1000

    raw_pages = getattr(raw, "pages", None)
    if raw_pages is None:
        raise AppError(
            "liteparse_failed",
            "LiteParse result missing pages; refusing combined-text substitute",
            status_code=502,
        )

    page_texts = normalize_liteparse_pages(raw_pages, expected_page_count=page_count)
    pages, nodes, warnings, confidence, hierarchy_strategy, text_extractable = assemble_structure(
        document_id,
        page_count=page_count,
        page_texts=page_texts,
        printed_labels=labels,
        toc=toc,
        has_native=has_native,
    )
    warnings = list(warnings)
    warnings.append(
        f"Text extracted via LiteParse ocr_backend={ocr_backend} ({OCRIA_MODEL_LABEL}); "
        "native bookmarks/labels from PyMuPDF shell"
    )

    pages_with_text = sum(1 for t in page_texts if t.strip())
    empty_pages = page_count - pages_with_text

    return ParseResult(
        document_id=document_id,
        page_count=page_count,
        pages=pages,
        nodes=nodes,
        warnings=warnings,
        structure_confidence=confidence,
        has_native_bookmarks=has_native,
        text_extractable=text_extractable,
        hierarchy_strategy=hierarchy_strategy,
        page_texts=page_texts,
        parser_backend="liteparse",
        parser_model=OCRIA_MODEL_LABEL,
        parser_version=parser_version,
        extraction_duration_ms=round(duration_ms, 3),
        pages_with_text=pages_with_text,
        empty_pages=empty_pages,
        ocr_status="ocria-nano",
    )
