"""Hybrid BM25 + Dense RRF search API (M6)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from app.api.dependencies import build_hybrid_retriever, get_store
from app.config import Settings, get_settings
from app.models.retrieval import HybridSearchRequest, HybridSearchResponse
from app.services.hybrid_retrieval import HybridRetriever
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(tags=["hybrid-retrieval"])


def get_hybrid_retriever(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
) -> HybridRetriever:
    return build_hybrid_retriever(settings, store)


@router.post("/search/hybrid", response_model=HybridSearchResponse)
def search_hybrid(
    body: HybridSearchRequest,
    retriever: HybridRetriever = Depends(get_hybrid_retriever),
) -> HybridSearchResponse:
    logger.info(
        "Hybrid search query_len=%s top_k=%s bm25_top_k=%s dense_top_k=%s rrf_k=%s",
        len(body.query),
        body.top_k,
        body.bm25_top_k,
        body.dense_top_k,
        body.rrf_k,
    )
    return retriever.search(body)
