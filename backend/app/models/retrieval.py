"""Retrieval contracts shared across sparse (M4) and future dense/hybrid retrievers."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.backend import BackendInfo


INDEX_SCHEMA_VERSION = "bm25_index_v1"
DENSE_INDEX_SCHEMA_VERSION = "dense_index_v1"
RETRIEVAL_METHOD_BM25 = "bm25"
RETRIEVAL_METHOD_DENSE = "dense"
RETRIEVAL_METHOD_HYBRID = "hybrid"
RETRIEVAL_METHOD_RERANK = "rerank"
EMBEDDING_CONFIG_VERSION = "embed_v1"
HYBRID_FUSION_VERSION = "rrf_v1"
RERANK_VERSION = "cross_encoder_v1"


class IndexedChunkRecord(BaseModel):
    """Searchable record preserving M3 provenance (index schema bm25_index_v1)."""

    chunk_id: str
    document_id: str
    node_id: str
    parent_node_id: str | None = None
    section_title: str
    section_path: str
    physical_page_indices: list[int]
    page_labels: list[str | None]
    start_physical_page_index: int
    end_physical_page_index: int
    text: str
    text_hash: str
    chunk_index: int
    tokens: list[str] = Field(default_factory=list)


class DocumentIndexArtifact(BaseModel):
    document_id: str
    index_schema_version: str = INDEX_SCHEMA_VERSION
    tokenizer_version: str
    chunking_config_version: str | None = None
    source_sha256: str | None = None
    bm25_k1: float
    bm25_b: float
    chunk_count: int
    indexed_chunk_ids: list[str] = Field(default_factory=list)
    records: list[IndexedChunkRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    built_at: str | None = None


class RetrievalHit(BaseModel):
    """Method-agnostic hit; score_type identifies the scoring family.

    `score` is the generic field for sparse/dense/hybrid retrievers.
    `bm25_score` / `dense_score` retained for component inspectability.
    Hybrid adds `hybrid_score`, component ranks, and `contributing_retrievers`.
    RRF/hybrid scores are ranking scores — not probabilities or confidence.
    """

    chunk_id: str
    document_id: str
    rank: int
    score: float
    score_type: str
    bm25_score: float | None = None
    dense_score: float | None = None
    hybrid_score: float | None = None
    bm25_rank: int | None = None
    dense_rank: int | None = None
    contributing_retrievers: list[str] = Field(default_factory=list)
    text: str
    section_title: str
    section_path: str
    physical_page_indices: list[int]
    page_labels: list[str | None]
    start_physical_page_index: int
    end_physical_page_index: int
    node_id: str
    parent_node_id: str | None = None
    chunk_index: int
    text_hash: str
    retrieval_method: str
    source_start_offset: int | None = None
    source_end_offset: int | None = None
    # M7 cross-encoder reranking (ordering only; not calibrated confidence)
    rerank_score: float | None = None
    rerank_rank: int | None = None
    reranker_model: str | None = None


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=10, ge=1, le=200)
    document_ids: list[str] = Field(default_factory=list)
    section_path_contains: str | None = None
    min_score: float | None = Field(default=None)


class HybridSearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=10, ge=1, le=200)
    bm25_top_k: int = Field(default=30, ge=1, le=500)
    dense_top_k: int = Field(default=30, ge=1, le=500)
    rrf_k: int = Field(default=60, ge=1, le=10_000)
    document_ids: list[str] = Field(default_factory=list)
    section_path_contains: str | None = None


class SearchResponse(BaseModel):
    query: str
    query_tokens: list[str] = Field(default_factory=list)
    retrieval_method: str
    index_schema_version: str
    tokenizer_version: str | None = None
    bm25_k1: float | None = None
    bm25_b: float | None = None
    embedding_model_id: str | None = None
    embedding_dimension: int | None = None
    similarity_metric: str | None = None
    top_k: int
    min_score: float
    document_ids_filter: list[str] = Field(default_factory=list)
    section_path_contains: str | None = None
    total_candidates: int
    total_results: int
    search_duration_ms: float
    results: list[RetrievalHit]
    warnings: list[str] = Field(default_factory=list)
    # Effective backends used (additive). BM25 responses leave this empty.
    backends: list[BackendInfo] = Field(default_factory=list)
    # Additive: numpy (default exact cosine) or qdrant when that store is selected.
    vector_store_backend: str | None = None


class HybridSearchResponse(BaseModel):
    query: str
    retrieval_method: str = RETRIEVAL_METHOD_HYBRID
    fusion_method: str = "rrf"
    fusion_version: str = HYBRID_FUSION_VERSION
    rrf_k: int
    top_k: int
    bm25_top_k: int
    dense_top_k: int
    document_ids_filter: list[str] = Field(default_factory=list)
    section_path_contains: str | None = None
    bm25_result_count: int
    dense_result_count: int
    bm25_duration_ms: float
    dense_duration_ms: float
    fusion_duration_ms: float
    search_duration_ms: float
    total_candidates: int
    total_results: int
    results: list[RetrievalHit]
    warnings: list[str] = Field(default_factory=list)
    backends: list[BackendInfo] = Field(default_factory=list)
    # Additive: numpy or qdrant, matching the dense store used for this hybrid search.
    vector_store_backend: str | None = None


class RerankSearchRequest(BaseModel):
    query: str
    candidate_mode: Literal["hybrid"] = "hybrid"
    candidate_top_k: int = Field(default=30, ge=1, le=200)
    top_k: int = Field(default=10, ge=1, le=200)
    bm25_top_k: int = Field(default=30, ge=1, le=500)
    dense_top_k: int = Field(default=30, ge=1, le=500)
    rrf_k: int = Field(default=60, ge=1, le=10_000)
    document_ids: list[str] = Field(default_factory=list)
    section_path_contains: str | None = None


class RerankSearchResponse(BaseModel):
    query: str
    retrieval_method: str = RETRIEVAL_METHOD_RERANK
    candidate_mode: str
    rerank_version: str = RERANK_VERSION
    reranker_model: str
    reranker_backend: str
    top_k: int
    candidate_top_k: int
    candidate_count: int
    total_results: int
    document_ids_filter: list[str] = Field(default_factory=list)
    section_path_contains: str | None = None
    hybrid_duration_ms: float
    rerank_duration_ms: float
    search_duration_ms: float
    results: list[RetrievalHit]
    warnings: list[str] = Field(default_factory=list)
    backends: list[BackendInfo] = Field(default_factory=list)
    # Additive: numpy or qdrant, matching the dense store used before reranking.
    vector_store_backend: str | None = None


class DenseChunkMeta(BaseModel):
    """Provenance sidecar for dense vectors (vectors live in .npy)."""

    chunk_id: str
    document_id: str
    node_id: str
    parent_node_id: str | None = None
    section_title: str
    section_path: str
    physical_page_indices: list[int]
    page_labels: list[str | None]
    start_physical_page_index: int
    end_physical_page_index: int
    text: str
    text_hash: str
    chunk_index: int


class DenseDocumentIndexArtifact(BaseModel):
    document_id: str
    index_schema_version: str = DENSE_INDEX_SCHEMA_VERSION
    embedding_config_version: str = EMBEDDING_CONFIG_VERSION
    embedding_model_id: str
    embedding_model_revision: str | None = None
    embedding_dimension: int
    normalize_embeddings: bool = True
    similarity_metric: str = "cosine"
    device: str = "cpu"
    chunking_config_version: str | None = None
    source_sha256: str | None = None
    chunk_count: int
    indexed_chunk_ids: list[str] = Field(default_factory=list)
    records: list[DenseChunkMeta] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    built_at: str | None = None
    vectors_file: str = "dense_vectors.npy"


class DenseIndexStatusResponse(BaseModel):
    document_id: str
    indexed: bool
    stale: bool = False
    index_schema_version: str | None = None
    embedding_model_id: str | None = None
    embedding_model_revision: str | None = None
    embedding_dimension: int | None = None
    embedding_config_version: str | None = None
    chunk_count: int = 0
    indexed_chunk_ids: list[str] = Field(default_factory=list)
    current_chunk_ids: list[str] = Field(default_factory=list)
    source_sha256: str | None = None
    warnings: list[str] = Field(default_factory=list)
    built_at: str | None = None


class DenseIndexBuildResponse(BaseModel):
    document_id: str
    indexed: bool
    chunk_count: int
    index_schema_version: str
    embedding_model_id: str
    embedding_dimension: int
    build_duration_ms: float
    warnings: list[str] = Field(default_factory=list)
    stale: bool = False
    backends: list[BackendInfo] = Field(default_factory=list)


class DenseIndexStatsResponse(BaseModel):
    indexed_documents: int
    indexed_chunks: int
    index_schema_version: str
    embedding_model_id: str
    embedding_dimension: int | None = None
    # Effective implementation: sentence_transformers | mock | unavailable
    embedding_backend: str
    # Additive: what was configured, and whether it is real / mock / unavailable
    configured_embedding_backend: str | None = None
    backend_kind: str | None = None
    backend_error: str | None = None
    device: str
    index_dir_bytes: int | None = None
    documents: list[dict[str, Any]] = Field(default_factory=list)


class IndexStatusResponse(BaseModel):
    document_id: str
    indexed: bool
    stale: bool = False
    index_schema_version: str | None = None
    tokenizer_version: str | None = None
    chunk_count: int = 0
    indexed_chunk_ids: list[str] = Field(default_factory=list)
    current_chunk_ids: list[str] = Field(default_factory=list)
    source_sha256: str | None = None
    warnings: list[str] = Field(default_factory=list)
    built_at: str | None = None


class IndexBuildResponse(BaseModel):
    document_id: str
    indexed: bool
    chunk_count: int
    index_schema_version: str
    tokenizer_version: str
    build_duration_ms: float
    warnings: list[str] = Field(default_factory=list)
    stale: bool = False


class IndexStatsResponse(BaseModel):
    indexed_documents: int
    indexed_chunks: int
    index_schema_version: str
    tokenizer_version: str
    bm25_k1: float
    bm25_b: float
    index_dir_bytes: int | None = None
    documents: list[dict[str, Any]] = Field(default_factory=list)
