"""Dense retrieval APIs (M5). BM25 endpoints remain unchanged."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_store
from app.redaction import redact_model_id, redact_text
from app.config import Settings, get_settings
from app.errors import AppError
from app.models.retrieval import (
    DENSE_INDEX_SCHEMA_VERSION,
    DenseIndexBuildResponse,
    DenseIndexStatsResponse,
    DenseIndexStatusResponse,
    SearchRequest,
    SearchResponse,
)
from app.services.dense_index import DenseIndexService
from app.services.dense_retrieval import DenseRetriever
from app.services.backend_status import info_from_embedding
from app.services.embeddings import get_embedding_backend, reset_embedding_backend, resolve_device
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(tags=["dense-retrieval"])


def get_dense_index(settings: Settings = Depends(get_settings)) -> DenseIndexService:
    return DenseIndexService(settings)


def get_dense_retriever(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    index: DenseIndexService = Depends(get_dense_index),
) -> DenseRetriever:
    return DenseRetriever(settings, store, index)


@router.post("/search/dense", response_model=SearchResponse)
def search_dense(
    body: SearchRequest,
    retriever: DenseRetriever = Depends(get_dense_retriever),
) -> SearchResponse:
    return retriever.search(body)


@router.post("/documents/{document_id}/dense-index", response_model=DenseIndexBuildResponse)
def build_dense_index(
    document_id: str,
    force: bool = Query(default=False),
    store: DocumentStore = Depends(get_store),
    index: DenseIndexService = Depends(get_dense_index),
) -> DenseIndexBuildResponse:
    meta = store.get_metadata(document_id)
    manifest = store.get_chunks(document_id)
    current_ids = [c.chunk_id for c in manifest.chunks]
    existing = index.get_document_index(document_id)
    if (
        existing
        and not force
        and not index.is_stale(
            document_id,
            current_chunk_ids=current_ids,
            source_sha256=meta.sha256,
        )
    ):
        return DenseIndexBuildResponse(
            document_id=document_id,
            indexed=True,
            chunk_count=existing.chunk_count,
            index_schema_version=existing.index_schema_version,
            embedding_model_id=redact_model_id(existing.embedding_model_id),
            embedding_dimension=existing.embedding_dimension,
            build_duration_ms=0.0,
            warnings=["Dense index already up to date; pass force=true to rebuild"],
            stale=False,
        )

    artifact, duration_ms = index.build_from_manifest(manifest, source_sha256=meta.sha256)
    meta.dense_index_status = "indexed"
    meta.dense_indexed_chunk_count = artifact.chunk_count
    store.write_metadata(meta)
    return DenseIndexBuildResponse(
        document_id=document_id,
        indexed=True,
        chunk_count=artifact.chunk_count,
        index_schema_version=artifact.index_schema_version,
        embedding_model_id=redact_model_id(artifact.embedding_model_id),
        embedding_dimension=artifact.embedding_dimension,
        build_duration_ms=round(duration_ms, 3),
        warnings=artifact.warnings,
        stale=False,
        backends=[info_from_embedding(index.backend, index.settings)],
    )


@router.get("/documents/{document_id}/dense-index", response_model=DenseIndexStatusResponse)
def dense_index_status(
    document_id: str,
    store: DocumentStore = Depends(get_store),
    index: DenseIndexService = Depends(get_dense_index),
) -> DenseIndexStatusResponse:
    meta = store.get_metadata(document_id)
    current_ids: list[str] = []
    try:
        current_ids = [c.chunk_id for c in store.get_chunks(document_id).chunks]
    except AppError as exc:
        if exc.code != "chunks_not_found":
            raise

    artifact = index.get_document_index(document_id)
    if artifact is None:
        return DenseIndexStatusResponse(
            document_id=document_id,
            indexed=False,
            stale=True,
            current_chunk_ids=current_ids,
            source_sha256=meta.sha256,
            warnings=["No dense index for document"],
        )

    stale = index.is_stale(
        document_id,
        current_chunk_ids=current_ids,
        source_sha256=meta.sha256,
    )
    return DenseIndexStatusResponse(
        document_id=document_id,
        indexed=True,
        stale=stale,
        index_schema_version=artifact.index_schema_version,
        embedding_model_id=redact_model_id(artifact.embedding_model_id),
        embedding_model_revision=artifact.embedding_model_revision,
        embedding_dimension=artifact.embedding_dimension,
        embedding_config_version=artifact.embedding_config_version,
        chunk_count=artifact.chunk_count,
        indexed_chunk_ids=artifact.indexed_chunk_ids,
        current_chunk_ids=current_ids,
        source_sha256=artifact.source_sha256,
        warnings=artifact.warnings + (["Dense index is stale"] if stale else []),
        built_at=artifact.built_at,
    )


@router.delete("/documents/{document_id}/dense-index", status_code=204)
def delete_dense_index(
    document_id: str,
    store: DocumentStore = Depends(get_store),
    index: DenseIndexService = Depends(get_dense_index),
) -> None:
    store.get_metadata(document_id)
    index.remove_document(document_id)
    meta = store.get_metadata(document_id)
    meta.dense_index_status = None
    meta.dense_indexed_chunk_count = None
    store.write_metadata(meta)


@router.get("/dense-index/stats", response_model=DenseIndexStatsResponse)
def dense_index_stats(
    settings: Settings = Depends(get_settings),
    index: DenseIndexService = Depends(get_dense_index),
) -> DenseIndexStatsResponse:
    backend = get_embedding_backend(settings)
    docs = []
    total = 0
    for doc_id in index.list_indexed_document_ids():
        art = index.get_document_index(doc_id)
        if art is None:
            continue
        total += art.chunk_count
        docs.append(
            {
                "document_id": doc_id,
                "chunk_count": art.chunk_count,
                "built_at": art.built_at,
                "embedding_model_id": redact_model_id(art.embedding_model_id),
                "embedding_dimension": art.embedding_dimension,
            }
        )
    return DenseIndexStatsResponse(
        indexed_documents=len(docs),
        indexed_chunks=total,
        index_schema_version=DENSE_INDEX_SCHEMA_VERSION,
        embedding_model_id=redact_model_id(backend.model_id),
        embedding_dimension=backend.dimension,
        # Effective implementation (instance), not the configured label.
        embedding_backend=backend.backend_name,
        configured_embedding_backend=settings.embedding_backend,
        backend_kind=backend.kind,
        backend_error=redact_text(getattr(backend, "load_error", None)),
        device=resolve_device(settings),
        index_dir_bytes=index.index_dir_bytes(),
        documents=docs,
    )


# Re-export for tests that need backend reset after settings change
__all__ = ["router", "reset_embedding_backend"]
