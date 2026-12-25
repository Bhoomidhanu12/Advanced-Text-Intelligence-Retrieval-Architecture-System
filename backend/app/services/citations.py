"""Citation construction grounded in evidence metadata (M8)."""

from __future__ import annotations

from app.errors import AppError
from app.models.evidence import CitationRecord, EvidenceRecord, EvidenceValidationStatus
from app.models.documents import DocumentMetadata
from app.services.ids import stable_citation_id
from app.services.storage import DocumentStore


def build_citation(
    evidence: EvidenceRecord,
    store: DocumentStore,
) -> CitationRecord:
    """Build a citation for valid or valid_with_warnings evidence only."""
    if evidence.validation_status == EvidenceValidationStatus.invalid:
        raise AppError(
            "invalid_evidence_citation",
            "Cannot construct a verified citation for invalid evidence",
            status_code=400,
            details={"evidence_id": evidence.evidence_id},
        )
    if evidence.validation_status == EvidenceValidationStatus.stale or evidence.stale:
        raise AppError(
            "stale_evidence_citation",
            "Cannot construct a verified citation for stale evidence",
            status_code=400,
            details={"evidence_id": evidence.evidence_id},
        )

    meta = store.get_metadata(evidence.document_id)
    label, warnings = format_citation_label(evidence, meta)
    return CitationRecord(
        citation_id=stable_citation_id(evidence.evidence_id),
        evidence_id=evidence.evidence_id,
        document_id=evidence.document_id,
        chunk_id=evidence.chunk_id,
        section_title=evidence.section_title,
        section_path=evidence.section_path,
        physical_page_indices=list(evidence.physical_page_indices),
        page_labels=list(evidence.page_labels),
        source_start_offset=evidence.source_start_offset,
        source_end_offset=evidence.source_end_offset,
        display_label=label,
        validation_status=evidence.validation_status,
        warnings=warnings,
        stale=False,
    )


def format_citation_label(
    evidence: EvidenceRecord,
    meta: DocumentMetadata,
) -> tuple[str, list[str]]:
    """Build display label from available metadata only — never invent titles/pages."""
    warnings: list[str] = []
    parts: list[str] = []

    title = (meta.original_filename or "").strip()
    if title:
        parts.append(title)
    else:
        parts.append(f"Document {evidence.document_id[:8]}")
        warnings.append("Document title unavailable; used document_id prefix")

    if evidence.section_path:
        parts.append(evidence.section_path)
    elif evidence.section_title:
        parts.append(evidence.section_title)
    else:
        warnings.append("Section metadata unavailable for citation label")

    page_part = _format_pages(evidence)
    if page_part:
        parts.append(page_part)
    else:
        warnings.append("No page references available for citation label")

    return " — ".join(parts), warnings


def _format_pages(evidence: EvidenceRecord) -> str | None:
    """Prefer printed labels when present; otherwise physical indices. Never invent."""
    labels = [lab for lab in (evidence.page_labels or []) if lab]
    if labels:
        uniq = list(dict.fromkeys(labels))
        if len(uniq) == 1:
            return f"pp. {uniq[0]}"
        return f"pp. {uniq[0]}–{uniq[-1]}"

    indices = evidence.physical_page_indices or []
    if not indices:
        if evidence.start_physical_page_index is not None:
            start = evidence.start_physical_page_index
            end = evidence.end_physical_page_index
            if end is None or end == start:
                return f"physical p. {start + 1}"
            return f"physical pp. {start + 1}–{end + 1}"
        return None

    # Stored indices are 0-based; show the 1-based PDF page, clearly marked as physical.
    start = indices[0] + 1
    end = indices[-1] + 1
    if start == end:
        return f"physical p. {start}"
    return f"physical pp. {start}–{end}"
