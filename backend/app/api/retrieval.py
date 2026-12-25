"""BM25 sparse retrieval APIs (M4)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_store
from app.config import Settings, get_settings
from app.errors import AppError
from app.models.retrieval import (
    INDEX_SCHEMA_VERSION,
    IndexBuildResponse,
    IndexStatsResponse,
    IndexStatusResponse,
    SearchRequest,
    SearchResponse,
)
from app.services.bm25_index import BM25IndexService
from app.services.retrieval import BM25Retriever
from app.services.storage import DocumentStore
from app.services.tokenize import TOKENIZER_VERSION

logger = logging.getLogger(__name__)
router = APIRouter(tags=["retrieval"])


def get_index(settings: Settings = Depends(get_settings)) -> BM25IndexService:
    return BM25IndexService(settings)


def get_retriever(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    index: BM25IndexService = Depends(get_index),
) -> BM25Retriever:
    return BM25Retriever(settings, store, index)


@router.post("/search", response_model=SearchResponse)
def search(
    body: SearchRequest,
    retriever: BM25Retriever = Depends(get_retriever),
) -> SearchResponse:
    return retriever.search(body)


@router.post("/documents/{document_id}/index", response_model=IndexBuildResponse)
def build_document_index(
    document_id: str,
    force: bool = Query(default=False),
    store: DocumentStore = Depends(get_store),
    index: BM25IndexService = Depends(get_index),
) -> IndexBuildResponse:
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
        return IndexBuildResponse(
            document_id=document_id,
            indexed=True,
            chunk_count=existing.chunk_count,
            index_schema_version=existing.index_schema_version,
            tokenizer_version=existing.tokenizer_version,
            build_duration_ms=0.0,
            warnings=["Index already up to date; pass force=true to rebuild"],
            stale=False,
        )

    artifact, duration_ms = index.build_from_manifest(
        manifest, source_sha256=meta.sha256
    )
    meta.index_status = "indexed"
    meta.indexed_chunk_count = artifact.chunk_count
    store.write_metadata(meta)
    return IndexBuildResponse(
        document_id=document_id,
        indexed=True,
        chunk_count=artifact.chunk_count,
        index_schema_version=artifact.index_schema_version,
        tokenizer_version=artifact.tokenizer_version,
        build_duration_ms=round(duration_ms, 3),
        warnings=artifact.warnings,
        stale=False,
    )


@router.get("/documents/{document_id}/index", response_model=IndexStatusResponse)
def get_index_status(
    document_id: str,
    store: DocumentStore = Depends(get_store),
    index: BM25IndexService = Depends(get_index),
) -> IndexStatusResponse:
    meta = store.get_metadata(document_id)
    current_ids: list[str] = []
    try:
        current_ids = [c.chunk_id for c in store.get_chunks(document_id).chunks]
    except AppError as exc:
        if exc.code != "chunks_not_found":
            raise

    artifact = index.get_document_index(document_id)
    if artifact is None:
        return IndexStatusResponse(
            document_id=document_id,
            indexed=False,
            stale=True,
            current_chunk_ids=current_ids,
            source_sha256=meta.sha256,
            warnings=["No BM25 index for document"],
        )

    stale = index.is_stale(
        document_id,
        current_chunk_ids=current_ids,
        source_sha256=meta.sha256,
    )
    return IndexStatusResponse(
        document_id=document_id,
        indexed=True,
        stale=stale,
        index_schema_version=artifact.index_schema_version,
        tokenizer_version=artifact.tokenizer_version,
        chunk_count=artifact.chunk_count,
        indexed_chunk_ids=artifact.indexed_chunk_ids,
        current_chunk_ids=current_ids,
        source_sha256=artifact.source_sha256,
        warnings=artifact.warnings + (["Index is stale relative to chunks"] if stale else []),
        built_at=artifact.built_at,
    )


@router.delete("/documents/{document_id}/index", status_code=204)
def delete_document_index(
    document_id: str,
    store: DocumentStore = Depends(get_store),
    index: BM25IndexService = Depends(get_index),
) -> None:
    store.get_metadata(document_id)
    index.remove_document(document_id)
    meta = store.get_metadata(document_id)
    meta.index_status = None
    meta.indexed_chunk_count = None
    store.write_metadata(meta)


@router.get("/index/stats", response_model=IndexStatsResponse)
def index_stats(
    settings: Settings = Depends(get_settings),
    index: BM25IndexService = Depends(get_index),
) -> IndexStatsResponse:
    docs = []
    total_chunks = 0
    for doc_id in index.list_indexed_document_ids():
        art = index.get_document_index(doc_id)
        if art is None:
            continue
        total_chunks += art.chunk_count
        docs.append(
            {
                "document_id": doc_id,
                "chunk_count": art.chunk_count,
                "built_at": art.built_at,
                "source_sha256": art.source_sha256,
            }
        )
    return IndexStatsResponse(
        indexed_documents=len(docs),
        indexed_chunks=total_chunks,
        index_schema_version=INDEX_SCHEMA_VERSION,
        tokenizer_version=TOKENIZER_VERSION,
        bm25_k1=settings.bm25_k1,
        bm25_b=settings.bm25_b,
        index_dir_bytes=index.index_dir_bytes(),
        documents=docs,
    )
