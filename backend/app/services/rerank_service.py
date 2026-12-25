"""Reranking orchestration: hybrid candidates → cross-encoder → final top-K (M7)."""

from __future__ import annotations

import logging
import math
import time

from app.config import Settings
from app.errors import AppError
from app.models.retrieval import (
    RERANK_VERSION,
    RETRIEVAL_METHOD_RERANK,
    HybridSearchRequest,
    RerankSearchRequest,
    RerankSearchResponse,
    RetrievalHit,
)
from app.services.backend_status import (
    collect_backends,
    info_from_reranker,
    note_failure,
    run_tracked,
)
from app.services.document_scope import restrict_to_documents
from app.services.hybrid_retrieval import HybridRetriever
from app.services.pipeline_events import stage_span
from app.services.reranker import (
    RerankerBackend,
    build_query_chunk_pairs,
    get_reranker_backend,
)

logger = logging.getLogger(__name__)


class RerankService:
    def __init__(
        self,
        settings: Settings,
        hybrid: HybridRetriever,
        backend: RerankerBackend | None = None,
    ) -> None:
        self.settings = settings
        self.hybrid = hybrid
        self._backend = backend

    @property
    def backend(self) -> RerankerBackend:
        if self._backend is None:
            self._backend = get_reranker_backend(self.settings)
        return self._backend

    def search(self, request: RerankSearchRequest) -> RerankSearchResponse:
        t0 = time.perf_counter()
        query = (request.query or "").strip()
        if not query:
            raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)
        if not self.settings.reranker_enabled:
            raise AppError(
                "reranker_disabled",
                "Reranking is disabled (RERANKER_ENABLED=false).",
                status_code=403,
            )
        if request.candidate_mode != "hybrid":
            raise AppError(
                "unsupported_candidate_mode",
                "Only candidate_mode='hybrid' is supported in M7.",
                status_code=400,
            )

        candidate_top_k = min(request.candidate_top_k, self.settings.reranker_max_candidates)
        if candidate_top_k < 1:
            raise AppError("invalid_candidate_top_k", "candidate_top_k must be >= 1", status_code=400)

        hybrid_req = HybridSearchRequest(
            query=query,
            top_k=candidate_top_k,
            bm25_top_k=request.bm25_top_k,
            dense_top_k=request.dense_top_k,
            rrf_k=request.rrf_k,
            document_ids=list(request.document_ids or []),
            section_path_contains=request.section_path_contains,
        )

        t_hybrid = time.perf_counter()
        hybrid_resp = self.hybrid.search(hybrid_req)
        hybrid_ms = (time.perf_counter() - t_hybrid) * 1000

        warnings = list(hybrid_resp.warnings)
        candidates = restrict_to_documents(
            hybrid_resp.results,
            request.document_ids,
            stage="crossencoder_rerank",
            warnings=warnings,
        )

        t_rerank = time.perf_counter()
        with stage_span(
            "crossencoder_rerank",
            {
                "candidate_count": len(candidates),
                "model_id": self.backend.model_id,
                "backend": self.backend.backend_name,
                "backend_kind": self.backend.kind,
            },
        ) as rerank_meta:
            ranked = self.rerank_candidates(query, candidates, top_k=request.top_k)
            rerank_meta["result_count"] = len(ranked)
        rerank_ms = (time.perf_counter() - t_rerank) * 1000

        return RerankSearchResponse(
            query=query,
            retrieval_method=RETRIEVAL_METHOD_RERANK,
            candidate_mode=request.candidate_mode,
            rerank_version=RERANK_VERSION,
            reranker_model=self.backend.model_id,
            reranker_backend=self.backend.backend_name,
            top_k=request.top_k,
            candidate_top_k=candidate_top_k,
            candidate_count=len(candidates),
            total_results=len(ranked),
            document_ids_filter=hybrid_resp.document_ids_filter,
            section_path_contains=request.section_path_contains,
            hybrid_duration_ms=round(hybrid_ms, 3),
            rerank_duration_ms=round(rerank_ms, 3),
            search_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
            results=ranked,
            warnings=list(dict.fromkeys(warnings)),
            backends=[
                *collect_backends(self.settings, "embedding"),
                info_from_reranker(self.backend, self.settings),
            ],
            vector_store_backend=self.settings.vector_store_backend,
        )

    def rerank_candidates(
        self,
        query: str,
        candidates: list[RetrievalHit],
        *,
        top_k: int,
    ) -> list[RetrievalHit]:
        """Score and reorder candidates; preserves provenance and prior scores."""
        if top_k < 1:
            raise AppError("invalid_top_k", "top_k must be >= 1", status_code=400)
        if not candidates:
            return []

        pairs = build_query_chunk_pairs(query, [c.text for c in candidates])
        scores = run_tracked(self.backend, lambda: self.backend.score_pairs(pairs))
        if len(scores) != len(candidates):
            note_failure(self.backend, f"score count {len(scores)} != candidates {len(candidates)}")
            raise AppError(
                "reranker_inference_failed",
                f"Score count {len(scores)} != candidate count {len(candidates)}",
                status_code=500,
            )

        scored: list[tuple[float, RetrievalHit]] = []
        for hit, score in zip(candidates, scores, strict=True):
            value = float(score)
            if not math.isfinite(value):
                # NaN/inf make sort order arbitrary; never emit a fabricated ranking.
                note_failure(self.backend, f"non-finite rerank score for {hit.chunk_id}")
                raise AppError(
                    "reranker_inference_failed",
                    f"Non-finite rerank score for chunk {hit.chunk_id}",
                    status_code=500,
                )
            scored.append((value, hit))

        # Deterministic tie-break: score desc, chunk_id asc
        scored.sort(key=lambda x: (-x[0], x[1].chunk_id))
        scored = scored[:top_k]

        out: list[RetrievalHit] = []
        for rank, (score, hit) in enumerate(scored, start=1):
            updated = hit.model_copy(deep=True)
            updated.rerank_score = score
            updated.rerank_rank = rank
            updated.reranker_model = self.backend.model_id
            updated.rank = rank
            updated.score = score
            updated.score_type = "cross_encoder"
            updated.retrieval_method = RETRIEVAL_METHOD_RERANK
            # Preserve hybrid/bm25/dense fields already on hit
            out.append(updated)
        return out
