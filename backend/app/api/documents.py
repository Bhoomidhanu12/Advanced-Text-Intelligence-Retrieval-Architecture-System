"""Document ingestion API (M1)."""

from __future__ import annotations

import hashlib
import logging
import uuid

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.api.dependencies import get_store
from app.config import Settings, get_settings
from app.errors import AppError
from app.models.documents import (
    DocumentDetail,
    DocumentListResponse,
    DocumentMetadata,
    DocumentSummary,
    ProcessingStatus,
)
from app.services.pipeline_status import build_pipeline
from app.services.storage import DocumentStore
from app.services.validation import sanitize_filename, validate_pdf_bytes

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("", response_model=DocumentMetadata, status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
) -> DocumentMetadata:
    raw_name = file.filename or "upload.pdf"
    safe_name = sanitize_filename(raw_name)
    declared_type = file.content_type

    # D1: the size limit is enforced while reading (bounded memory), not after buffering everything,
    # and nothing is written to the document store until the PDF has been validated.
    data = await read_bounded(file, settings.max_upload_bytes)
    return await run_in_threadpool(_store_upload, data, safe_name, declared_type, settings, store)


def _store_upload(
    data: bytes, safe_name: str, declared_type: str | None, settings: Settings, store: DocumentStore
) -> DocumentMetadata:
    page_count = validate_pdf_bytes(data, settings, declared_type)

    document_id = uuid.uuid4().hex
    sha256 = hashlib.sha256(data).hexdigest()
    try:
        meta = store.save_new(
            document_id=document_id,
            original_filename=safe_name,
            content_type=declared_type or "application/octet-stream",
            data=data,
            sha256=sha256,
            profile=settings.hardware_profile,
        )
        meta = store.mark_ready(document_id, page_count=page_count)
    except Exception:
        # a failed write must not leave a half-created document behind
        try:
            store.delete(document_id)
        except Exception:  # noqa: BLE001 - best-effort cleanup; the original error is re-raised
            logger.warning("Cleanup after failed upload of %s did not complete", document_id)
        raise
    logger.info("Document %s ready (%s pages)", document_id, page_count)
    return meta


UPLOAD_READ_CHUNK = 1024 * 1024


async def read_bounded(file: UploadFile, max_bytes: int) -> bytes:
    """Read an upload in chunks and stop as soon as it exceeds ``max_bytes`` (413, nothing persisted)."""
    parts: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_READ_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AppError(
                "file_too_large",
                f"File exceeds provisional max size of {max_bytes} bytes",
                status_code=413,
                details={"max_upload_bytes": max_bytes, "provisional": True},
            )
        parts.append(chunk)
    return b"".join(parts)


@router.get("", response_model=DocumentListResponse)
def list_documents(store: DocumentStore = Depends(get_store)) -> DocumentListResponse:
    items = [
        DocumentSummary(
            document_id=m.document_id,
            original_filename=m.original_filename,
            size_bytes=m.size_bytes,
            status=m.status,
            created_at=m.created_at,
            page_count=m.page_count,
            error_message=m.error_message,
            parse_status=m.parse_status,
            structure_confidence=m.structure_confidence,
            chunk_status=m.chunk_status,
            chunk_count=m.chunk_count,
            index_status=m.index_status,
            indexed_chunk_count=m.indexed_chunk_count,
            dense_index_status=m.dense_index_status,
            dense_indexed_chunk_count=m.dense_indexed_chunk_count,
            pipeline=build_pipeline(store, m),
        )
        for m in store.list_metadata()
        if m.status != ProcessingStatus.deleted
    ]
    return DocumentListResponse(documents=items, count=len(items))


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: str, store: DocumentStore = Depends(get_store)) -> DocumentDetail:
    meta = store.get_metadata(document_id)
    return DocumentDetail(**meta.model_dump(), pipeline=build_pipeline(store, meta))


@router.get("/{document_id}/file")
def get_document_file(document_id: str, store: DocumentStore = Depends(get_store)) -> FileResponse:
    meta = store.get_metadata(document_id)
    pdf = store.pdf_path(document_id)
    if not pdf.exists():
        raise AppError("pdf_missing", "Stored PDF file is missing", status_code=404)
    return FileResponse(
        path=pdf,
        media_type="application/pdf",
        filename=meta.original_filename,
        content_disposition_type="inline",
    )


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, store: DocumentStore = Depends(get_store)) -> None:
    store.delete(document_id)
