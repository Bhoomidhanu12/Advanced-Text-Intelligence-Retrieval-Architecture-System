"""Evidence extraction and citation APIs (M8)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import build_evidence_service, get_store
from app.config import Settings, get_settings
from app.errors import AppError
from app.models.evidence import (
    CitationRecord,
    DocumentEvidenceListResponse,
    EvidenceExtractRequest,
    EvidenceExtractResponse,
    EvidenceRecord,
)
from app.services.evidence_service import EvidenceService
from app.services.evidence_store import EvidenceStore
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(tags=["evidence"])


def get_evidence_store(settings: Settings = Depends(get_settings)) -> EvidenceStore:
    return EvidenceStore(settings)


def get_evidence_service(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    evidence_store: EvidenceStore = Depends(get_evidence_store),
) -> EvidenceService:
    return build_evidence_service(settings, store, evidence_store)


@router.post("/evidence/extract", response_model=EvidenceExtractResponse)
def extract_evidence(
    body: EvidenceExtractRequest,
    service: EvidenceService = Depends(get_evidence_service),
) -> EvidenceExtractResponse:
    logger.info(
        "Evidence extract mode=%s query_len=%s evidence_top_k=%s",
        body.retrieval_mode,
        len(body.query),
        body.evidence_top_k,
    )
    return service.extract(body)


@router.get("/evidence/{evidence_id}", response_model=EvidenceRecord)
def get_evidence(
    evidence_id: str,
    evidence_store: EvidenceStore = Depends(get_evidence_store),
) -> EvidenceRecord:
    rec = evidence_store.get_evidence(evidence_id)
    assert rec is not None
    if rec.stale or rec.validation_status.value == "stale":
        # Still returnable for inspection, but clients should not treat as verified
        return rec
    return rec


@router.get("/documents/{document_id}/evidence", response_model=DocumentEvidenceListResponse)
def list_document_evidence(
    document_id: str,
    include_stale: bool = Query(default=False),
    store: DocumentStore = Depends(get_store),
    evidence_store: EvidenceStore = Depends(get_evidence_store),
) -> DocumentEvidenceListResponse:
    store.get_metadata(document_id)
    items = evidence_store.list_document_evidence(document_id, include_stale=include_stale)
    return DocumentEvidenceListResponse(
        document_id=document_id,
        evidence=items,
        count=len(items),
        include_stale=include_stale,
    )


@router.get("/evidence/{evidence_id}/citation", response_model=CitationRecord)
def get_evidence_citation(
    evidence_id: str,
    evidence_store: EvidenceStore = Depends(get_evidence_store),
) -> CitationRecord:
    evidence = evidence_store.get_evidence(evidence_id)
    assert evidence is not None
    if evidence.stale or evidence.validation_status.value in ("invalid", "stale"):
        raise AppError(
            "citation_unavailable",
            "No verified citation for invalid or stale evidence",
            status_code=404,
            details={"evidence_id": evidence_id, "status": evidence.validation_status.value},
        )
    cit = evidence_store.get_citation_for_evidence(evidence_id)
    if cit is None or cit.stale:
        raise AppError(
            "citation_not_found",
            "Citation not found for evidence",
            status_code=404,
        )
    return cit
