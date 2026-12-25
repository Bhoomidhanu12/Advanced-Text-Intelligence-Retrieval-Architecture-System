"""Grounded QA response models (M9)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.backend import BackendInfo
from app.models.evidence import CitationRecord, EvidenceRecord


class AnswerStatus(str, Enum):
    answered = "answered"
    insufficient_evidence = "insufficient_evidence"
    conflicting_evidence = "conflicting_evidence"
    generation_error = "generation_error"


class ClaimSupportStatus(str, Enum):
    supported = "supported"
    unsupported = "unsupported"
    partial = "partial"
    # Cites evidence that was sent to the model; support has not been checked.
    unverified = "unverified"
    # Set by the conservative verifier (claim_support). "supported"/"partial" are legacy values.
    fully_supported = "fully_supported"
    partially_supported = "partially_supported"
    contradicted = "contradicted"


class EvidenceRef(BaseModel):
    """One passage a claim is attributed to, exactly as the model received it."""

    evidence_id: str
    document_id: str
    chunk_id: str
    physical_page_indices: list[int] = Field(default_factory=list)
    page_labels: list[str | None] = Field(default_factory=list)
    text_hash: str | None = None
    text: str


class AnswerClaim(BaseModel):
    claim_id: str
    claim_text: str
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    support_status: ClaimSupportStatus = ClaimSupportStatus.unverified
    # 1-based requested part the model says this addresses (self-reported)
    part: int | None = None
    # Further parts the same statement was produced for
    also_parts: list[int] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    limitation: str | None = None
    # How the support status was reached
    verification: str | None = None
    # Partial support only: the quoted text and the text the source does not confirm
    supported_text: str | None = None
    unsupported_text: str | None = None


class WithheldClaim(BaseModel):
    """A statement kept for diagnostics and not shown as part of the answer."""

    claim_text: str
    part: int | None = None
    reason: str
    support_status: ClaimSupportStatus = ClaimSupportStatus.unsupported
    evidence_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    physical_page_indices: list[int] = Field(default_factory=list)


class PartCoverage(BaseModel):
    part: int
    text: str
    # answered | partially_answered | support_not_established | no_evidence | not_answered
    status: str
    reason: str | None = None
    # Passages given to the model for this part
    evidence_ids: list[str] = Field(default_factory=list)
    physical_page_indices: list[int] = Field(default_factory=list)


class GenerationRecord(BaseModel):
    """Diagnostics for one model call."""

    part: int | None = None
    question: str
    evidence_ids: list[str]
    outcome: str = "pending"  # statements | no_answer | failed
    error_code: str | None = None
    raw_output: str | None = None
    output_tokens: int | None = None
    truncated: bool = False
    seconds: float | None = None


class PromptExcerpt(BaseModel):
    """Exactly what one evidence record contributed to the model prompt."""

    evidence_id: str
    document_id: str
    chunk_id: str
    physical_page_indices: list[int] = Field(default_factory=list)
    text: str
    chars_sent: int
    chars_total: int
    truncated: bool = False


class QAAnswerRequest(BaseModel):
    query: str
    document_ids: list[str] = Field(default_factory=list)
    retrieval_mode: Literal["hybrid", "rerank"] = "rerank"
    candidate_top_k: int = Field(default=30, ge=1, le=200)
    evidence_top_k: int = Field(default=5, ge=1, le=50)
    bm25_top_k: int = Field(default=30, ge=1, le=500)
    dense_top_k: int = Field(default=30, ge=1, le=500)
    rrf_k: int = Field(default=60, ge=1, le=10_000)
    section_path_contains: str | None = None


class QAAnswerResponse(BaseModel):
    question: str
    answer: str
    status: AnswerStatus
    claims: list[AnswerClaim] = Field(default_factory=list)
    citations: list[CitationRecord] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    retrieval_mode: str
    generation_backend: str
    generation_model: str
    retrieval_duration_ms: float = 0.0
    evidence_duration_ms: float = 0.0
    generation_duration_ms: float = 0.0
    validation_duration_ms: float = 0.0
    total_duration_ms: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    # Evidence text the model actually received; empty if it was not invoked
    prompt_evidence: list[PromptExcerpt] = Field(default_factory=list)
    coverage: list[PartCoverage] = Field(default_factory=list)
    withheld_claims: list[WithheldClaim] = Field(default_factory=list)
    generation_records: list[GenerationRecord] = Field(default_factory=list)
    # Effective backends that actually ran for this answer (additive)
    backends: list[BackendInfo] = Field(default_factory=list)


class QAModelStatusResponse(BaseModel):
    enabled: bool
    backend: str
    model_id: str
    model_revision: str | None
    device_resolved: str
    loaded: bool
    max_new_tokens: int
    temperature: float
    max_evidence_count: int
    max_evidence_chars: int
    max_question_chars: int
    app_env: str
    mock_allowed: bool
    # Additive: effective identity/kind (never inferred from env labels alone)
    backend_kind: str | None = None
    effective_model_id: str | None = None
    model_state: str | None = None
    backend_error: str | None = None
