"""Orchestrate retrieval → extract → validate → cite (M8)."""

from __future__ import annotations

import logging
import time

from app.config import Settings
from app.errors import AppError
from app.models.evidence import (
    CitationRecord,
    EvidenceExtractRequest,
    EvidenceExtractResponse,
    EvidenceRecord,
    EvidenceValidationStatus,
)
from app.models.retrieval import HybridSearchRequest, RerankSearchRequest
from app.models.backend import BackendInfo
from app.services.backend_status import collect_backends, info_from_reranker
from app.services.citations import build_citation
from app.services.document_scope import restrict_to_documents
from app.services.evidence_extract import extract_from_hits
from app.services.evidence_store import EvidenceStore
from app.services.evidence_validate import validate_evidence
from app.services.hybrid_retrieval import HybridRetriever
from app.services.rerank_service import RerankService
from app.services.pipeline_events import stage_span
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)


class EvidenceService:
    def __init__(
        self,
        settings: Settings,
        store: DocumentStore,
        evidence_store: EvidenceStore,
        hybrid: HybridRetriever,
        rerank: RerankService | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.evidence_store = evidence_store
        self.hybrid = hybrid
        self.rerank = rerank

    def extract(self, request: EvidenceExtractRequest) -> EvidenceExtractResponse:
        t0 = time.perf_counter()
        query = (request.query or "").strip()
        if not query:
            raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)

        for doc_id in request.document_ids or []:
            self.store.get_metadata(doc_id)

        t_ret = time.perf_counter()
        hits, warnings = self._retrieve(request, query)
        hits = restrict_to_documents(
            hits, request.document_ids, stage="evidence_selection", warnings=warnings
        )
        retrieval_ms = (time.perf_counter() - t_ret) * 1000

        t_ext = time.perf_counter()
        with stage_span("evidence_selection") as evidence_meta:
            raw = extract_from_hits(
                hits,
                query=query,
                extraction_mode=request.extraction_mode,
                evidence_top_k=request.evidence_top_k,
            )
            raw = restrict_to_documents(
                raw, request.document_ids, stage="evidence_extraction", warnings=warnings
            )
            extraction_ms = (time.perf_counter() - t_ext) * 1000

            t_val = time.perf_counter()
            validated: list[EvidenceRecord] = []
            for rec in raw:
                validated.append(validate_evidence(rec, self.store))
            validation_ms = (time.perf_counter() - t_val) * 1000

            t_cit = time.perf_counter()
            citations: list[CitationRecord] = []
            for rec in validated:
                # Persist evidence always (including invalid) for auditability
                self.evidence_store.save_evidence(rec)
                if rec.validation_status in (
                    EvidenceValidationStatus.valid,
                    EvidenceValidationStatus.valid_with_warnings,
                ):
                    try:
                        cit = build_citation(rec, self.store)
                        self.evidence_store.save_citation(cit)
                        citations.append(cit)
                    except AppError as exc:
                        warnings.append(f"Citation skipped for {rec.evidence_id}: {exc.message}")
            citation_ms = (time.perf_counter() - t_cit) * 1000
            evidence_meta["candidate_count"] = len(hits)
            evidence_meta["evidence_count"] = len(validated)
            evidence_meta["citation_count"] = len(citations)
            evidence_meta["retrieval_mode"] = request.retrieval_mode

        valid_count = sum(
            1 for e in validated if e.validation_status == EvidenceValidationStatus.valid
        )
        warn_count = sum(
            1
            for e in validated
            if e.validation_status == EvidenceValidationStatus.valid_with_warnings
        )
        invalid_count = sum(
            1 for e in validated if e.validation_status == EvidenceValidationStatus.invalid
        )

        return EvidenceExtractResponse(
            query=query,
            retrieval_mode=request.retrieval_mode,
            extraction_mode=request.extraction_mode,
            retrieval_hit_count=len(hits),
            evidence_count=len(validated),
            citation_count=len(citations),
            valid_count=valid_count,
            valid_with_warnings_count=warn_count,
            invalid_count=invalid_count,
            retrieval_duration_ms=round(retrieval_ms, 3),
            extraction_duration_ms=round(extraction_ms, 3),
            validation_duration_ms=round(validation_ms, 3),
            citation_duration_ms=round(citation_ms, 3),
            total_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
            evidence=validated,
            citations=citations,
            retrieval_hits=hits,
            warnings=list(dict.fromkeys(warnings)),
            backends=self.retrieval_backends(request.retrieval_mode),
        )

    def retrieval_backends(self, retrieval_mode: str) -> list[BackendInfo]:
        """Effective embedding (+ reranker in rerank mode) status for this service."""
        infos = collect_backends(self.settings, "embedding")
        if retrieval_mode == "rerank" and self.rerank is not None:
            infos.append(info_from_reranker(self.rerank.backend, self.settings))
        return infos

    def _retrieve(self, request: EvidenceExtractRequest, query: str):
        warnings: list[str] = []
        if request.retrieval_mode == "hybrid":
            resp = self.hybrid.search(
                HybridSearchRequest(
                    query=query,
                    top_k=request.candidate_top_k,
                    bm25_top_k=request.bm25_top_k,
                    dense_top_k=request.dense_top_k,
                    rrf_k=request.rrf_k,
                    document_ids=list(request.document_ids or []),
                    section_path_contains=request.section_path_contains,
                )
            )
            warnings.extend(resp.warnings)
            return resp.results, warnings

        if request.retrieval_mode == "rerank":
            if self.rerank is None:
                raise AppError(
                    "reranker_unavailable",
                    "Rerank service not configured for evidence extraction",
                    status_code=503,
                )
            resp = self.rerank.search(
                RerankSearchRequest(
                    query=query,
                    candidate_mode="hybrid",
                    candidate_top_k=max(request.candidate_top_k, request.evidence_top_k),
                    top_k=request.candidate_top_k,
                    bm25_top_k=request.bm25_top_k,
                    dense_top_k=request.dense_top_k,
                    rrf_k=request.rrf_k,
                    document_ids=list(request.document_ids or []),
                    section_path_contains=request.section_path_contains,
                )
            )
            warnings.extend(resp.warnings)
            return resp.results, warnings

        raise AppError(
            "unsupported_retrieval_mode",
            f"Unsupported retrieval_mode: {request.retrieval_mode}",
            status_code=400,
        )
