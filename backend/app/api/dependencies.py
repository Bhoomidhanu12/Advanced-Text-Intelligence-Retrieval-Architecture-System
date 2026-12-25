"""Request-scoped service wiring shared by the routers (the composition root)."""

from __future__ import annotations

from fastapi import Depends

from app.config import Settings, get_settings
from app.services.bm25_index import BM25IndexService
from app.services.dense_index import DenseIndexService
from app.services.dense_retrieval import DenseRetriever
from app.services.evidence_service import EvidenceService
from app.services.evidence_store import EvidenceStore
from app.services.hybrid_retrieval import HybridRetriever
from app.services.rerank_service import RerankService
from app.services.retrieval import BM25Retriever
from app.services.storage import DocumentStore


def get_store(settings: Settings = Depends(get_settings)) -> DocumentStore:
    return DocumentStore(settings)


def build_hybrid_retriever(settings: Settings, store: DocumentStore) -> HybridRetriever:
    bm25_index = BM25IndexService(settings)
    dense_index = DenseIndexService(settings)
    return HybridRetriever(
        settings,
        store,
        bm25=BM25Retriever(settings, store, bm25_index),
        dense=DenseRetriever(settings, store, dense_index),
        bm25_index=bm25_index,
        dense_index=dense_index,
    )


def build_evidence_service(
    settings: Settings, store: DocumentStore, evidence_store: EvidenceStore | None = None
) -> EvidenceService:
    hybrid = build_hybrid_retriever(settings, store)
    return EvidenceService(
        settings,
        store,
        evidence_store or EvidenceStore(settings),
        hybrid,
        RerankService(settings, hybrid),
    )
