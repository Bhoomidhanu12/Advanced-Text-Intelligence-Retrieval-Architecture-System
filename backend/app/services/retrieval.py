"""Retrieval services. M4: BM25Retriever. Dense/Hybrid deferred to later milestones."""

from __future__ import annotations

import logging
import time

from app.config import Settings
from app.errors import AppError
from app.models.retrieval import (
    INDEX_SCHEMA_VERSION,
    RETRIEVAL_METHOD_BM25,
    IndexedChunkRecord,
    RetrievalHit,
    SearchRequest,
    SearchResponse,
)
from app.services.bm25_index import BM25IndexService, score_corpus
from app.services.tokenize import TOKENIZER_VERSION, tokenize
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)


class BM25Retriever:
    """Sparse lexical retriever over the BM25 index."""

    retrieval_method = RETRIEVAL_METHOD_BM25

    def __init__(self, settings: Settings, store: DocumentStore, index: BM25IndexService) -> None:
        self.settings = settings
        self.store = store
        self.index = index

    def search(self, request: SearchRequest) -> SearchResponse:
        t0 = time.perf_counter()
        query = (request.query or "").strip()
        if not query:
            raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)

        if request.top_k < 1 or request.top_k > 200:
            raise AppError("invalid_top_k", "top_k must be between 1 and 200", status_code=400)

        min_score = (
            request.min_score
            if request.min_score is not None
            else self.settings.bm25_min_score
        )
        if min_score is not None and min_score < 0:
            # Allow negative floors: Okapi IDF from rank-bm25 can be negative
            pass

        doc_filter = list(dict.fromkeys(request.document_ids or []))
        for doc_id in doc_filter:
            # Validate existence when filter provided
            self.store.get_metadata(doc_id)

        warnings: list[str] = []
        if doc_filter:
            missing_index = [d for d in doc_filter if self.index.get_document_index(d) is None]
            if missing_index:
                warnings.append(
                    "Documents not indexed (skipped): " + ", ".join(missing_index)
                )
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
                warnings.append("Stale index detected for: " + ", ".join(stale))

        records = self.index.collect_records(
            document_ids=doc_filter or None,
            section_path_contains=request.section_path_contains,
        )
        query_tokens = tokenize(query)
        duration_base = (time.perf_counter() - t0) * 1000

        min_score_out = float("-inf") if min_score is None else float(min_score)

        if not query_tokens:
            return SearchResponse(
                query=query,
                query_tokens=[],
                retrieval_method=self.retrieval_method,
                index_schema_version=INDEX_SCHEMA_VERSION,
                tokenizer_version=TOKENIZER_VERSION,
                bm25_k1=self.index.k1,
                bm25_b=self.index.b,
                top_k=request.top_k,
                min_score=min_score_out,
                document_ids_filter=doc_filter,
                section_path_contains=request.section_path_contains,
                total_candidates=len(records),
                total_results=0,
                search_duration_ms=duration_base,
                results=[],
                warnings=[*warnings, "Query produced no tokens after preprocessing"],
            )

        if not records:
            return SearchResponse(
                query=query,
                query_tokens=query_tokens,
                retrieval_method=self.retrieval_method,
                index_schema_version=INDEX_SCHEMA_VERSION,
                tokenizer_version=TOKENIZER_VERSION,
                bm25_k1=self.index.k1,
                bm25_b=self.index.b,
                top_k=request.top_k,
                min_score=min_score_out,
                document_ids_filter=doc_filter,
                section_path_contains=request.section_path_contains,
                total_candidates=0,
                total_results=0,
                search_duration_ms=duration_base,
                results=[],
                warnings=[*warnings, "No indexed candidates matched filters"],
            )

        bm25 = self.index.make_bm25(records)
        assert bm25 is not None
        scores = score_corpus(bm25, query_tokens)

        ranked = _rank_hits(
            records,
            scores,
            query_tokens=query_tokens,
            min_score=min_score,
            top_k=request.top_k,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000

        return SearchResponse(
            query=query,
            query_tokens=query_tokens,
            retrieval_method=self.retrieval_method,
            index_schema_version=INDEX_SCHEMA_VERSION,
            tokenizer_version=TOKENIZER_VERSION,
            bm25_k1=self.index.k1,
            bm25_b=self.index.b,
            top_k=request.top_k,
            min_score=min_score_out,
            document_ids_filter=doc_filter,
            section_path_contains=request.section_path_contains,
            total_candidates=len(records),
            total_results=len(ranked),
            search_duration_ms=round(elapsed_ms, 3),
            results=ranked,
            warnings=warnings,
        )


def _rank_hits(
    records: list[IndexedChunkRecord],
    scores: list[float],
    *,
    query_tokens: list[str],
    min_score: float | None,
    top_k: int,
) -> list[RetrievalHit]:
    qset = set(query_tokens)
    paired: list[tuple[float, IndexedChunkRecord]] = []
    for rec, score in zip(records, scores, strict=True):
        # Relevance gate: require lexical overlap (avoids padding; handles negative IDF)
        if not qset.intersection(rec.tokens):
            continue
        if min_score is not None and float(score) <= min_score:
            continue
        paired.append((float(score), rec))

    # Deterministic tie-break: score desc, document_id asc, chunk_id asc
    paired.sort(key=lambda x: (-x[0], x[1].document_id, x[1].chunk_id))
    paired = paired[:top_k]

    hits: list[RetrievalHit] = []
    for rank, (score, rec) in enumerate(paired, start=1):
        hits.append(
            RetrievalHit(
                chunk_id=rec.chunk_id,
                document_id=rec.document_id,
                rank=rank,
                score=score,
                score_type="bm25",
                bm25_score=score,
                text=rec.text,
                section_title=rec.section_title,
                section_path=rec.section_path,
                physical_page_indices=rec.physical_page_indices,
                page_labels=rec.page_labels,
                start_physical_page_index=rec.start_physical_page_index,
                end_physical_page_index=rec.end_physical_page_index,
                node_id=rec.node_id,
                parent_node_id=rec.parent_node_id,
                chunk_index=rec.chunk_index,
                text_hash=rec.text_hash,
                retrieval_method=RETRIEVAL_METHOD_BM25,
            )
        )
    return hits
