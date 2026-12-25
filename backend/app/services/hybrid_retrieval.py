"""Hybrid retrieval: BM25 + Dense fused with RRF (M6).

Does not add raw BM25 and cosine scores. Does not silently fall back to a
single retriever when an index is missing or stale for requested documents.
"""

from __future__ import annotations

import logging
import time

from app.config import Settings
from app.errors import AppError
from app.models.retrieval import (
    HYBRID_FUSION_VERSION,
    HybridSearchRequest,
    HybridSearchResponse,
    SearchRequest,
)
from app.services.bm25_index import BM25IndexService
from app.services.dense_index import DenseIndexService
from app.services.dense_retrieval import DenseRetriever
from app.services.document_scope import restrict_to_documents
from app.services.backend_status import info_from_embedding
from app.services.embeddings import get_embedding_backend
from app.services.retrieval import BM25Retriever
from app.services.rrf import reciprocal_rank_fusion
from app.services.pipeline_events import stage_span
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)


class HybridRetriever:
    retrieval_method = "hybrid"

    def __init__(
        self,
        settings: Settings,
        store: DocumentStore,
        bm25: BM25Retriever | None = None,
        dense: DenseRetriever | None = None,
        bm25_index: BM25IndexService | None = None,
        dense_index: DenseIndexService | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.bm25_index = bm25_index or BM25IndexService(settings)
        backend = get_embedding_backend(settings)
        self.dense_index = dense_index or DenseIndexService(settings, backend)
        self.bm25 = bm25 or BM25Retriever(settings, store, self.bm25_index)
        self.dense = dense or DenseRetriever(settings, store, self.dense_index)

    def search(self, request: HybridSearchRequest) -> HybridSearchResponse:
        t0 = time.perf_counter()
        query = (request.query or "").strip()
        if not query:
            raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)

        rrf_k = request.rrf_k
        if rrf_k < 1:
            raise AppError("invalid_rrf_k", "rrf_k must be >= 1", status_code=400)

        doc_filter = list(dict.fromkeys(request.document_ids or []))
        for doc_id in doc_filter:
            self.store.get_metadata(doc_id)

        # Strict index readiness — no silent mode switch
        search_docs = self._assert_indexes_ready(doc_filter)

        warnings: list[str] = []
        # Always scope both retrievers to docs that have BOTH indexes
        effective_docs = search_docs if search_docs else doc_filter

        bm25_req = SearchRequest(
            query=query,
            top_k=request.bm25_top_k,
            document_ids=effective_docs,
            section_path_contains=request.section_path_contains,
        )
        dense_req = SearchRequest(
            query=query,
            top_k=request.dense_top_k,
            document_ids=effective_docs,
            section_path_contains=request.section_path_contains,
        )

        t_bm25 = time.perf_counter()
        with stage_span("bm25_retrieval") as bm25_meta:
            bm25_resp = self.bm25.search(bm25_req)
            bm25_resp.results = restrict_to_documents(
                bm25_resp.results, effective_docs, stage="bm25_retrieval", warnings=warnings
            )
            bm25_meta["result_count"] = len(bm25_resp.results)
            bm25_meta["candidate_count"] = bm25_resp.total_candidates
        bm25_ms = (time.perf_counter() - t_bm25) * 1000
        warnings.extend(bm25_resp.warnings)

        t_dense = time.perf_counter()
        dense_resp = self.dense.search(dense_req)
        dense_resp.results = restrict_to_documents(
            dense_resp.results, effective_docs, stage="semantic_retrieval", warnings=warnings
        )
        dense_ms = (time.perf_counter() - t_dense) * 1000
        warnings.extend(dense_resp.warnings)

        t_fuse = time.perf_counter()
        with stage_span("hybrid_fusion") as fuse_meta:
            fused = reciprocal_rank_fusion(
                bm25_hits=bm25_resp.results,
                dense_hits=dense_resp.results,
                k=rrf_k,
                top_k=request.top_k,
            )
            fuse_meta["candidate_count"] = len({h.chunk_id for h in bm25_resp.results} | {h.chunk_id for h in dense_resp.results})
            fuse_meta["result_count"] = len(fused)
        fusion_ms = (time.perf_counter() - t_fuse) * 1000

        # Enrich character offsets from stored chunks when available
        self._enrich_offsets(fused)

        union_ids = {h.chunk_id for h in bm25_resp.results} | {
            h.chunk_id for h in dense_resp.results
        }
        total_ms = (time.perf_counter() - t0) * 1000

        if not bm25_resp.results and not dense_resp.results:
            warnings.append("Both BM25 and dense returned no results")
        elif not bm25_resp.results:
            warnings.append("BM25 returned no results; fusion used dense ranks only")
        elif not dense_resp.results:
            warnings.append("Dense returned no results; fusion used BM25 ranks only")

        return HybridSearchResponse(
            query=query,
            retrieval_method="hybrid",
            fusion_method="rrf",
            fusion_version=HYBRID_FUSION_VERSION,
            rrf_k=rrf_k,
            top_k=request.top_k,
            bm25_top_k=request.bm25_top_k,
            dense_top_k=request.dense_top_k,
            document_ids_filter=effective_docs,
            section_path_contains=request.section_path_contains,
            bm25_result_count=len(bm25_resp.results),
            dense_result_count=len(dense_resp.results),
            bm25_duration_ms=round(bm25_ms, 3),
            dense_duration_ms=round(dense_ms, 3),
            fusion_duration_ms=round(fusion_ms, 3),
            search_duration_ms=round(total_ms, 3),
            total_candidates=len(union_ids),
            total_results=len(fused),
            results=fused,
            warnings=list(dict.fromkeys(warnings)),
            backends=[info_from_embedding(self.dense.backend, self.settings)],
            vector_store_backend=self.settings.vector_store_backend,
        )

    def _assert_indexes_ready(self, document_ids: list[str]) -> list[str]:
        """Require usable BM25 and dense indexes; return document IDs to search.

        Does not silently fall back to a single retriever.
        """
        bm25_ids = set(self.bm25_index.list_indexed_document_ids())
        dense_ids = set(self.dense_index.list_indexed_document_ids())

        if document_ids:
            targets = document_ids
            missing_bm25 = [d for d in targets if d not in bm25_ids]
            missing_dense = [d for d in targets if d not in dense_ids]
            if missing_bm25:
                raise AppError(
                    "bm25_index_unavailable",
                    "BM25 index missing for: "
                    + ", ".join(missing_bm25)
                    + ". Run POST /api/documents/{id}/index (or generate chunks).",
                    status_code=409,
                    details={"document_ids": missing_bm25},
                )
            if missing_dense:
                raise AppError(
                    "dense_index_unavailable",
                    "Dense index missing for: "
                    + ", ".join(missing_dense)
                    + ". Run POST /api/documents/{id}/dense-index.",
                    status_code=409,
                    details={"document_ids": missing_dense},
                )
        else:
            if not bm25_ids:
                raise AppError(
                    "bm25_index_unavailable",
                    "No BM25 indexes found. Build with POST /api/documents/{id}/index "
                    "after chunking.",
                    status_code=409,
                )
            if not dense_ids:
                raise AppError(
                    "dense_index_unavailable",
                    "No dense indexes found. Build with POST /api/documents/{id}/dense-index "
                    "after chunking.",
                    status_code=409,
                )
            targets = sorted(bm25_ids & dense_ids)
            if not targets:
                raise AppError(
                    "hybrid_indexes_unavailable",
                    "No documents have both BM25 and dense indexes. "
                    "Build both indexes for at least one document.",
                    status_code=409,
                )

        stale_bm25: list[str] = []
        stale_dense: list[str] = []
        for doc_id in targets:
            try:
                chunks = self.store.get_chunks(doc_id)
                meta = self.store.get_metadata(doc_id)
                ids = [c.chunk_id for c in chunks.chunks]
                if self.bm25_index.is_stale(
                    doc_id, current_chunk_ids=ids, source_sha256=meta.sha256
                ):
                    stale_bm25.append(doc_id)
                if self.dense_index.is_stale(
                    doc_id, current_chunk_ids=ids, source_sha256=meta.sha256
                ):
                    stale_dense.append(doc_id)
            except AppError as exc:
                if exc.code == "chunks_not_found":
                    raise AppError(
                        "chunks_not_found",
                        f"Chunks missing for {doc_id}; re-run chunking before hybrid search",
                        status_code=409,
                    ) from exc
                raise

        if stale_bm25:
            raise AppError(
                "stale_bm25_index",
                "Stale BM25 index for: "
                + ", ".join(stale_bm25)
                + ". Rebuild with POST /api/documents/{id}/index?force=true",
                status_code=409,
                details={"document_ids": stale_bm25},
            )
        if stale_dense:
            raise AppError(
                "stale_dense_index",
                "Stale dense index for: "
                + ", ".join(stale_dense)
                + ". Rebuild with POST /api/documents/{id}/dense-index?force=true",
                status_code=409,
                details={"document_ids": stale_dense},
            )
        return list(targets)

    def _enrich_offsets(self, hits: list) -> None:
        for hit in hits:
            if hit.source_start_offset is not None:
                continue
            try:
                chunk = self.store.get_chunk(hit.document_id, hit.chunk_id)
                hit.source_start_offset = chunk.source_start_offset
                hit.source_end_offset = chunk.source_end_offset
            except AppError:
                continue
