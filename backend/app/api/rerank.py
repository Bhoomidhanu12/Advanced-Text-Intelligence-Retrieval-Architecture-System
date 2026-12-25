"""Cross-encoder reranking API (M7)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from app.api.dependencies import build_hybrid_retriever, get_store
from app.config import Settings, get_settings
from app.models.retrieval import RerankSearchRequest, RerankSearchResponse
from app.services.rerank_service import RerankService
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(tags=["reranking"])


def get_rerank_service(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
) -> RerankService:
    return RerankService(settings, build_hybrid_retriever(settings, store))


@router.post("/search/rerank", response_model=RerankSearchResponse)
def search_rerank(
    body: RerankSearchRequest,
    service: RerankService = Depends(get_rerank_service),
) -> RerankSearchResponse:
    logger.info(
        "Rerank search query_len=%s candidates=%s top_k=%s mode=%s",
        len(body.query),
        body.candidate_top_k,
        body.top_k,
        body.candidate_mode,
    )
    return service.search(body)
