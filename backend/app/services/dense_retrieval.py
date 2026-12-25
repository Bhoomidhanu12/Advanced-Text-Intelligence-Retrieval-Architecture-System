"""DenseRetriever — semantic search independent of BM25 (M5)."""

from __future__ import annotations

import logging
import time

import numpy as np

from app.config import Settings
from app.errors import AppError
from app.models.retrieval import (
    DENSE_INDEX_SCHEMA_VERSION,
    RETRIEVAL_METHOD_DENSE,
    DenseChunkMeta,
    RetrievalHit,
    SearchRequest,
    SearchResponse,
)
from app.services.dense_index import DenseIndexService
from app.services.backend_status import info_from_embedding
from app.services.embeddings import cosine_similarity_matrix, get_embedding_backend
from app.services.storage import DocumentStore
from app.services.pipeline_events import stage_span
from app.services.storage_factory import get_vector_backend

logger = logging.getLogger(__name__)


class DenseRetriever:
    retrieval_method = RETRIEVAL_METHOD_DENSE

    def __init__(
        self,
        settings: Settings,
        store: DocumentStore,
        index: DenseIndexService | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.backend = get_embedding_backend(settings)
        self.index = index or DenseIndexService(settings, self.backend)

    def search(self, request: SearchRequest) -> SearchResponse:
        resp = self._search(request)
        resp.backends = [info_from_embedding(self.backend, self.settings)]
        resp.vector_store_backend = self.settings.vector_store_backend
        return resp

    def _search(self, request: SearchRequest) -> SearchResponse:
        t0 = time.perf_counter()
        query = (request.query or "").strip()
        if not query:
            raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)
        if request.top_k < 1 or request.top_k > 200:
            raise AppError("invalid_top_k", "top_k must be between 1 and 200", status_code=400)

        # Fail loudly (503) before touching indexes if the real backend is unavailable.
        self.backend.ensure_available()

        min_score = (
            request.min_score
            if request.min_score is not None
            else self.settings.dense_min_score
        )
        min_score_out = float("-inf") if min_score is None else float(min_score)

        doc_filter = list(dict.fromkeys(request.document_ids or []))
        for doc_id in doc_filter:
            self.store.get_metadata(doc_id)

        warnings: list[str] = []
        if doc_filter:
            missing = [d for d in doc_filter if self.index.get_document_index(d) is None]
            if missing:
                warnings.append("Documents not dense-indexed (skipped): " + ", ".join(missing))
            stale = []
            for d in doc_filter:
                try:
                    chunks = self.store.get_chunks(d)
                    meta = self.store.get_metadata(d)
                    if self.index.is_stale(
                        d,
                        current_chunk_ids=[c.chunk_id for c in chunks.chunks],
                        source_sha256=meta.sha256,
                    ):
                        stale.append(d)
                except AppError:
                    continue
            if stale:
                warnings.append("Stale dense index detected for: " + ", ".join(stale))

        with stage_span(
            "query_embedding",
            {
                "model_id": self.backend.model_id,
                "backend": self.backend.backend_name,
                "backend_kind": self.backend.kind,
                "device": getattr(self.backend, "device", None),
                "embedding_dimension": self.backend.dimension,
            },
        ):
            qvec = self.backend.embed_query(query)
        scores: np.ndarray | None = None
        candidate_count = 0
        with stage_span(
            "semantic_retrieval",
            {
                "vector_store_backend": self.settings.vector_store_backend,
                "model_id": self.backend.model_id,
            },
        ) as semantic_meta:
            if self.settings.vector_store_backend == "qdrant":
                vector_backend = get_vector_backend(self.settings)
                # Selected Qdrant must be reachable; never fall back to NumPy.
                vector_backend.ping()
                candidate_count = vector_backend.count_candidates(
                    document_ids=doc_filter or None,
                    section_path_contains=request.section_path_contains,
                )
                fetch_k = max(candidate_count, request.top_k)
                hits = vector_backend.search(
                    qvec,
                    top_k=max(fetch_k, 1),
                    document_ids=doc_filter or None,
                    section_path_contains=request.section_path_contains,
                )
                metas = [meta for meta, _score in hits]
                scores = np.asarray([score for _meta, score in hits], dtype=np.float32)
                matrix = np.zeros((len(metas), self.backend.dimension), dtype=np.float32)
            else:
                metas, matrix = self.index.collect(
                    document_ids=doc_filter or None,
                    section_path_contains=request.section_path_contains,
                )
                candidate_count = len(metas)
            semantic_meta["candidate_count"] = candidate_count

            if not metas:
                semantic_meta["result_count"] = 0
                return SearchResponse(
                    query=query,
                    query_tokens=[],
                    retrieval_method=self.retrieval_method,
                    index_schema_version=DENSE_INDEX_SCHEMA_VERSION,
                    embedding_model_id=self.backend.model_id,
                    embedding_dimension=self.backend.dimension,
                    similarity_metric="cosine",
                    top_k=request.top_k,
                    min_score=min_score_out,
                    document_ids_filter=doc_filter,
                    section_path_contains=request.section_path_contains,
                    total_candidates=candidate_count,
                    total_results=0,
                    search_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
                    results=[],
                    warnings=[*warnings, "No dense-indexed candidates matched filters"],
                )

            # Empty query embedding (shouldn't happen for non-empty query) → no results
            if float(np.linalg.norm(qvec)) < 1e-12:
                semantic_meta["result_count"] = 0
                return SearchResponse(
                    query=query,
                    retrieval_method=self.retrieval_method,
                    index_schema_version=DENSE_INDEX_SCHEMA_VERSION,
                    embedding_model_id=self.backend.model_id,
                    embedding_dimension=self.backend.dimension,
                    similarity_metric="cosine",
                    top_k=request.top_k,
                    min_score=min_score_out,
                    document_ids_filter=doc_filter,
                    section_path_contains=request.section_path_contains,
                    total_candidates=candidate_count,
                    total_results=0,
                    search_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
                    results=[],
                    warnings=[*warnings, "Query embedding was empty"],
                )

            if scores is None:
                scores = cosine_similarity_matrix(qvec, matrix)
            ranked = _rank_dense(
                metas,
                scores,
                min_score=min_score,
                top_k=request.top_k,
            )
            semantic_meta["result_count"] = len(ranked)
            return SearchResponse(
                query=query,
                retrieval_method=self.retrieval_method,
                index_schema_version=DENSE_INDEX_SCHEMA_VERSION,
                embedding_model_id=self.backend.model_id,
                embedding_dimension=self.backend.dimension,
                similarity_metric="cosine",
                top_k=request.top_k,
                min_score=min_score_out,
                document_ids_filter=doc_filter,
                section_path_contains=request.section_path_contains,
                total_candidates=candidate_count,
                total_results=len(ranked),
                search_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
                results=ranked,
                warnings=warnings,
            )


def _rank_dense(
    metas: list[DenseChunkMeta],
    scores: np.ndarray,
    *,
    min_score: float | None,
    top_k: int,
) -> list[RetrievalHit]:
    paired: list[tuple[float, DenseChunkMeta]] = []
    for meta, score in zip(metas, scores.tolist(), strict=True):
        s = float(score)
        # Do not pad: require positive evidence of similarity when threshold unset
        # Use exclusive min_score when provided; otherwise drop non-positive if desired?
        # Cosine can be negative for dissimilar — keep only score > min_score when set;
        # when unset, keep all with score > 0 to avoid padding with anti-correlated noise.
        if min_score is not None:
            if s <= min_score:
                continue
        elif s <= 0.0:
            continue
        paired.append((s, meta))

    paired.sort(key=lambda x: (-x[0], x[1].document_id, x[1].chunk_id))
    paired = paired[:top_k]
    hits: list[RetrievalHit] = []
    for rank, (score, meta) in enumerate(paired, start=1):
        hits.append(
            RetrievalHit(
                chunk_id=meta.chunk_id,
                document_id=meta.document_id,
                rank=rank,
                score=score,
                score_type="dense",
                dense_score=score,
                text=meta.text,
                section_title=meta.section_title,
                section_path=meta.section_path,
                physical_page_indices=meta.physical_page_indices,
                page_labels=meta.page_labels,
                start_physical_page_index=meta.start_physical_page_index,
                end_physical_page_index=meta.end_physical_page_index,
                node_id=meta.node_id,
                parent_node_id=meta.parent_node_id,
                chunk_index=meta.chunk_index,
                text_hash=meta.text_hash,
                retrieval_method=RETRIEVAL_METHOD_DENSE,
            )
        )
    return hits
