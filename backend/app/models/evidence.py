"""Evidence and citation models (M8)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from app.models.backend import BackendInfo
from app.models.retrieval import RetrievalHit


class EvidenceValidationStatus(str, Enum):
    valid = "valid"
    valid_with_warnings = "valid_with_warnings"
    invalid = "invalid"
    stale = "stale"


class EvidenceRecord(BaseModel):
    evidence_id: str
    document_id: str
    chunk_id: str
    node_id: str | None = None
    section_title: str | None = None
    section_path: str | None = None
    source_text: str
    physical_page_indices: list[int] = Field(default_factory=list)
    page_labels: list[str | None] = Field(default_factory=list)
    start_physical_page_index: int | None = None
    end_physical_page_index: int | None = None
    source_start_offset: int | None = None
    source_end_offset: int | None = None
    text_hash: str
    extraction_mode: str = "chunk"
    retrieval_method: str | None = None
    bm25_rank: int | None = None
    dense_rank: int | None = None
    bm25_score: float | None = None
    dense_score: float | None = None
    hybrid_score: float | None = None
    rerank_score: float | None = None
    rerank_rank: int | None = None
    contributing_retrievers: list[str] = Field(default_factory=list)
    validation_status: EvidenceValidationStatus
    warnings: list[str] = Field(default_factory=list)
    query: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    stale: bool = False


class CitationRecord(BaseModel):
    citation_id: str
    evidence_id: str
    document_id: str
    chunk_id: str
    section_title: str | None = None
    section_path: str | None = None
    physical_page_indices: list[int] = Field(default_factory=list)
    page_labels: list[str | None] = Field(default_factory=list)
    source_start_offset: int | None = None
    source_end_offset: int | None = None
    display_label: str
    validation_status: EvidenceValidationStatus
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    stale: bool = False


class EvidenceExtractRequest(BaseModel):
    query: str
    document_ids: list[str] = Field(default_factory=list)
    retrieval_mode: Literal["hybrid", "rerank"] = "hybrid"
    candidate_top_k: int = Field(default=20, ge=1, le=200)
    evidence_top_k: int = Field(default=10, ge=1, le=100)
    extraction_mode: Literal["chunk"] = "chunk"
    bm25_top_k: int = Field(default=30, ge=1, le=500)
    dense_top_k: int = Field(default=30, ge=1, le=500)
    rrf_k: int = Field(default=60, ge=1, le=10_000)
    section_path_contains: str | None = None


class EvidenceExtractResponse(BaseModel):
    query: str
    retrieval_mode: str
    extraction_mode: str
    retrieval_hit_count: int
    evidence_count: int
    citation_count: int
    valid_count: int
    valid_with_warnings_count: int
    invalid_count: int
    retrieval_duration_ms: float
    extraction_duration_ms: float
    validation_duration_ms: float
    citation_duration_ms: float
    total_duration_ms: float
    evidence: list[EvidenceRecord]
    citations: list[CitationRecord]
    retrieval_hits: list[RetrievalHit] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    # Effective backends used for retrieval (additive)
    backends: list[BackendInfo] = Field(default_factory=list)


class DocumentEvidenceListResponse(BaseModel):
    document_id: str
    evidence: list[EvidenceRecord]
    count: int
    include_stale: bool = False
