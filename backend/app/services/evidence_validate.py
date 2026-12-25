"""Evidence provenance validation against stored documents/chunks (M8)."""

from __future__ import annotations

from app.errors import AppError
from app.models.evidence import EvidenceRecord, EvidenceValidationStatus
from app.services.ids import text_hash
from app.services.storage import DocumentStore


def validate_evidence(record: EvidenceRecord, store: DocumentStore) -> EvidenceRecord:
    """Mutate/return record with validation_status and warnings."""
    warnings = list(record.warnings)
    hard_errors: list[str] = []

    # Document exists
    try:
        meta = store.get_metadata(record.document_id)
    except AppError as exc:
        if exc.code == "document_not_found":
            hard_errors.append("Document does not exist")
            return _finalize(record, hard_errors, warnings)
        raise

    # Chunk exists and belongs to document
    try:
        chunk = store.get_chunk(record.document_id, record.chunk_id)
    except AppError as exc:
        if exc.code in ("chunk_not_found", "chunks_not_found"):
            hard_errors.append("Chunk does not exist for document")
            return _finalize(record, hard_errors, warnings)
        raise

    if chunk.document_id != record.document_id:
        hard_errors.append("Chunk/document mismatch")

    # Exact source text match against stored chunk (full-chunk extraction)
    if record.extraction_mode == "chunk":
        if record.source_text != chunk.text:
            hard_errors.append("Source text does not match stored chunk text")
        if text_hash(record.source_text) != record.text_hash:
            hard_errors.append("Source text hash mismatch")

    if not record.source_text or not record.source_text.strip():
        hard_errors.append("Evidence text is empty")

    # Offsets
    if record.source_start_offset is not None and record.source_end_offset is not None:
        if record.source_start_offset < 0 or record.source_end_offset < 0:
            hard_errors.append("Offsets must be non-negative")
        if record.source_end_offset < record.source_start_offset:
            hard_errors.append("Offsets are unordered (end < start)")
        # Prefer comparing against chunk offsets when full-chunk
        if record.extraction_mode == "chunk":
            if (
                chunk.source_start_offset != record.source_start_offset
                or chunk.source_end_offset != record.source_end_offset
            ):
                warnings.append(
                    "Evidence offsets differ from stored chunk offsets; using evidence offsets"
                )
    elif record.source_start_offset is None or record.source_end_offset is None:
        warnings.append("Character offsets missing")

    # Pages
    page_count = meta.page_count
    if page_count is not None:
        for pi in record.physical_page_indices:
            if pi < 0 or pi >= page_count:
                hard_errors.append(f"Physical page index out of range: {pi}")
        if record.start_physical_page_index is not None:
            if (
                record.start_physical_page_index < 0
                or record.start_physical_page_index >= page_count
            ):
                hard_errors.append("start_physical_page_index out of range")
        if record.end_physical_page_index is not None:
            if record.end_physical_page_index < 0 or record.end_physical_page_index >= page_count:
                hard_errors.append("end_physical_page_index out of range")
    elif not record.physical_page_indices:
        warnings.append("Page indices missing and document page_count unknown")

    if len(record.page_labels) not in (0, len(record.physical_page_indices)):
        warnings.append("page_labels length does not align with physical_page_indices")

    # Section/node when supplied
    if record.node_id:
        try:
            parse = store.get_parse_result(record.document_id)
            node_ids = {n.node_id for n in parse.nodes}
            if record.node_id not in node_ids:
                warnings.append("node_id not found in current parse structure")
        except AppError as exc:
            if exc.code == "parse_not_found":
                warnings.append("Parse result missing; cannot verify node_id")
            else:
                raise

    return _finalize(record, hard_errors, warnings)


def _finalize(
    record: EvidenceRecord,
    hard_errors: list[str],
    warnings: list[str],
) -> EvidenceRecord:
    record.warnings = list(dict.fromkeys([*warnings, *hard_errors]))
    if hard_errors:
        record.validation_status = EvidenceValidationStatus.invalid
    elif warnings:
        record.validation_status = EvidenceValidationStatus.valid_with_warnings
    else:
        record.validation_status = EvidenceValidationStatus.valid
    return record
