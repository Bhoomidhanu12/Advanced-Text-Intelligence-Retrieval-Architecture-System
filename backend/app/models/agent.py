"""Agentic verification models (M10)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.backend import BackendInfo
from app.models.evidence import CitationRecord, EvidenceRecord
from app.models.qa import AnswerClaim


class ComplexityLevel(str, Enum):
    simple = "simple"
    multi_part = "multi_part"
    comparative = "comparative"
    multi_hop = "multi_hop"


class SubquestionStatus(str, Enum):
    pending = "pending"
    in_progress = "in_progress"
    complete = "complete"
    failed = "failed"


class SufficiencyLevel(str, Enum):
    sufficient = "sufficient"
    partially_sufficient = "partially_sufficient"
    insufficient = "insufficient"
    conflicting = "conflicting"


class VerificationOutcome(str, Enum):
    supported = "supported"
    partially_supported = "partially_supported"
    unsupported = "unsupported"
    contradicted = "contradicted"
    unverifiable = "unverifiable"


class AgenticFinalStatus(str, Enum):
    answered = "answered"
    partially_answered = "partially_answered"
    insufficient_evidence = "insufficient_evidence"
    conflicting_evidence = "conflicting_evidence"
    verification_failed = "verification_failed"
    execution_limit_reached = "execution_limit_reached"
    generation_error = "generation_error"


class Subquestion(BaseModel):
    subquestion_id: str
    text: str
    purpose: str
    dependency_ids: list[str] = Field(default_factory=list)
    status: SubquestionStatus = SubquestionStatus.pending


class RetrievalActionRecord(BaseModel):
    action_id: str
    iteration: int
    action_type: str
    input_query: str
    target_subquestion_id: str | None = None
    retrieval_mode: str
    candidate_top_k: int
    evidence_top_k: int
    result_count: int = 0
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str
    duration_ms: float = 0.0
    outcome: str = "ok"
    warnings: list[str] = Field(default_factory=list)


class SufficiencyAssessment(BaseModel):
    subquestion_id: str | None = None
    level: SufficiencyLevel
    evidence_ids: list[str] = Field(default_factory=list)
    explanation: str
    missing_aspects: list[str] = Field(default_factory=list)


class ClaimVerificationRecord(BaseModel):
    claim_id: str
    claim_text: str
    evidence_ids_examined: list[str] = Field(default_factory=list)
    citation_ids_examined: list[str] = Field(default_factory=list)
    outcome: VerificationOutcome
    explanation: str
    verifier_method: str
    verified_at: datetime | None = None
    warnings: list[str] = Field(default_factory=list)
    # Additive (backend stabilization): verifier attempts used; error set only when
    # every attempt raised (outcome is then always `unverifiable`).
    attempts: int = 1
    error: str | None = None


class AgentIterationRecord(BaseModel):
    iteration: int
    actions: list[RetrievalActionRecord] = Field(default_factory=list)
    sufficiency: list[SufficiencyAssessment] = Field(default_factory=list)
    verifications: list[ClaimVerificationRecord] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class AgenticQARequest(BaseModel):
    query: str
    document_ids: list[str] = Field(default_factory=list)
    retrieval_mode: Literal["hybrid", "rerank"] = "hybrid"
    candidate_top_k: int = Field(default=30, ge=1, le=200)
    evidence_top_k: int = Field(default=5, ge=1, le=50)
    bm25_top_k: int = Field(default=30, ge=1, le=500)
    dense_top_k: int = Field(default=30, ge=1, le=500)
    rrf_k: int = Field(default=60, ge=1, le=10_000)
    max_iterations: int | None = Field(default=None, ge=1, le=10)
    max_subquestions: int | None = Field(default=None, ge=1, le=20)
    section_path_contains: str | None = None


class AgenticQAResponse(BaseModel):
    execution_id: str
    question: str
    subquestions: list[Subquestion]
    answer: str
    status: AgenticFinalStatus
    claims: list[AnswerClaim] = Field(default_factory=list)
    citations: list[CitationRecord] = Field(default_factory=list)
    verification_summaries: list[ClaimVerificationRecord] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    iteration_count: int
    stopping_reason: str
    retrieval_action_count: int
    total_duration_ms: float
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    # Effective backends that actually ran for this execution (additive)
    backends: list[BackendInfo] = Field(default_factory=list)


class AgentExecutionTrace(BaseModel):
    execution_id: str
    original_question: str
    complexity: ComplexityLevel
    subquestions: list[Subquestion] = Field(default_factory=list)
    iterations: list[AgentIterationRecord] = Field(default_factory=list)
    retrieval_actions: list[RetrievalActionRecord] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    sufficiency_assessments: list[SufficiencyAssessment] = Field(default_factory=list)
    claims: list[AnswerClaim] = Field(default_factory=list)
    verifications: list[ClaimVerificationRecord] = Field(default_factory=list)
    stopping_reason: str
    final_status: AgenticFinalStatus
    answer: str = ""
    citation_ids: list[str] = Field(default_factory=list)
    document_ids_filter: list[str] = Field(default_factory=list)
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)
    model_metadata: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AgenticConfigStatusResponse(BaseModel):
    enabled: bool
    max_iterations: int
    max_subquestions: int
    max_retrieval_actions: int
    max_candidates_per_retrieval: int
    max_evidence_records: int
    max_generation_calls: int
    max_verify_attempts: int
    timeout_seconds: float
    verifier_backend: str
    min_claim_overlap: float
    default_retrieval_mode: str
    llm_backend: str
    llm_model_id: str
    capabilities: dict[str, bool] = Field(default_factory=dict)
