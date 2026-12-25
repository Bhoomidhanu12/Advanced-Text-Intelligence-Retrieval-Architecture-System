"""Select PDF extraction backend (M11.2)."""

from __future__ import annotations

import logging
import time

from app.config import Settings, get_settings
from app.errors import AppError
from app.models.structure import ParseResult
from app.services.parsing.existing_parser import extract_page_text, parse_pdf as parse_existing
from app.services.parsing.liteparse_adapter import parse_with_liteparse

logger = logging.getLogger(__name__)

SUPPORTED_BACKENDS = frozenset({"existing", "liteparse"})


def resolve_parser_backend(
    settings: Settings,
    *,
    request_backend: str | None = None,
) -> str:
    backend = (request_backend or settings.pdf_parser_backend or "existing").strip().lower()
    if backend not in SUPPORTED_BACKENDS:
        raise AppError(
            "invalid_parser_backend",
            f"Unknown PDF_PARSER_BACKEND={backend!r}; supported: existing, liteparse",
            status_code=400,
        )
    return backend


def parse_pdf(
    document_id: str,
    pdf_path: str,
    *,
    settings: Settings | None = None,
    backend: str | None = None,
) -> ParseResult:
    """Parse using configured or request-selected backend. Default remains existing."""
    settings = settings or get_settings()
    selected = resolve_parser_backend(settings, request_backend=backend)

    if selected == "existing":
        t0 = time.perf_counter()
        result = parse_existing(document_id, pdf_path)
        if result.extraction_duration_ms is None:
            result.extraction_duration_ms = round((time.perf_counter() - t0) * 1000, 3)
        result.parser_backend = result.parser_backend or "existing"
        return result

    # liteparse — no silent fallback unless explicitly configured
    try:
        return parse_with_liteparse(document_id, pdf_path, settings)
    except AppError as exc:
        if settings.pdf_parser_allow_fallback and exc.code in (
            "liteparse_unavailable",
            "liteparse_model_unavailable",
            "liteparse_failed",
        ):
            logger.warning(
                "LiteParse failed (%s); falling back to existing because "
                "pdf_parser_allow_fallback=true",
                exc.code,
            )
            result = parse_existing(document_id, pdf_path)
            result.warnings = list(
                dict.fromkeys(
                    [
                        *result.warnings,
                        f"Fell back to existing parser after LiteParse error: {exc.message}",
                    ]
                )
            )
            return result
        raise


__all__ = ["parse_pdf", "resolve_parser_backend", "extract_page_text", "SUPPORTED_BACKENDS"]
