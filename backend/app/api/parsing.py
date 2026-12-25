"""Parse API (M2 + M11.2 optional LiteParse)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_store
from app.config import Settings, get_settings
from app.errors import AppError
from app.models.structure import ParseResult
from app.services.parsing import extract_page_text, parse_pdf
from app.services.parsing.liteparse_adapter import (
    liteparse_package_available,
    ocria_model_available,
)
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["parsing"])


@router.post("/{document_id}/parse", response_model=ParseResult)
def parse_document(
    document_id: str,
    store: DocumentStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
    parser_backend: str | None = Query(
        default=None,
        description="Optional override: existing | liteparse (default from PDF_PARSER_BACKEND)",
    ),
) -> ParseResult:
    meta = store.get_metadata(document_id)
    pdf = store.pdf_path(document_id)
    if not pdf.exists():
        raise AppError("pdf_missing", "Stored PDF file is missing", status_code=404)
    result = parse_pdf(
        document_id,
        str(pdf),
        settings=settings,
        backend=parser_backend,
    )
    store.save_parse_result(result)
    logger.info(
        "Parsed %s: pages=%s nodes=%s confidence=%s backend=%s",
        document_id,
        result.page_count,
        len(result.nodes),
        result.structure_confidence,
        result.parser_backend,
    )
    _ = meta
    return result


@router.get("/{document_id}/parse", response_model=ParseResult)
def get_parse(document_id: str, store: DocumentStore = Depends(get_store)) -> ParseResult:
    store.get_metadata(document_id)
    return store.get_parse_result(document_id)


@router.get("/{document_id}/pages/{page_index}/text")
def get_page_text(
    document_id: str,
    page_index: int,
    store: DocumentStore = Depends(get_store),
) -> dict:
    store.get_metadata(document_id)
    pdf = store.pdf_path(document_id)
    if not pdf.exists():
        raise AppError("pdf_missing", "Stored PDF file is missing", status_code=404)
    text = extract_page_text(str(pdf), page_index)
    return {
        "document_id": document_id,
        "physical_page_index": page_index,
        "text": text,
    }


@router.get("/parser/status")
def parser_status(settings: Settings = Depends(get_settings)) -> dict:
    """Configured parser + LiteParse/OCRia availability (no filesystem paths)."""
    pkg_ok, pkg_err = liteparse_package_available()
    model_ok, model_err, models = (False, "liteparse unavailable", [])
    if pkg_ok:
        model_ok, model_err, models = ocria_model_available()
    return {
        "configured_backend": settings.pdf_parser_backend,
        "allow_fallback": settings.pdf_parser_allow_fallback,
        "liteparse_ocr_backend": settings.liteparse_ocr_backend,
        "liteparse_package_available": pkg_ok,
        "liteparse_package_error": pkg_err,
        "ocria_model_available": model_ok,
        "ocria_model_error": model_err,
        "installed_models": [
            {"name": m["name"], "version": m["version"], "complete": m["complete"]}
            for m in models
        ],
        "supported_backends": ["existing", "liteparse"],
        "default_backend": "existing",
    }
