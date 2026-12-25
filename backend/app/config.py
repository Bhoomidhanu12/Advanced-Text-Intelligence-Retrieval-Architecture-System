"""Application configuration.

Provisional values for OPEN-UQ-14 (upload limits) are documented as provisional
and must not be treated as stakeholder-approved architecture locks.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# D1: the data root must not depend on the launch directory. A relative DATA_DIR is resolved against
# the backend directory (the parent of ``app/``), which is also where existing data already lives.
BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BACKEND_DIR / "data"

HardwareProfile = Literal["cpu", "low_vram", "t4_class", "gpu_24gb_optional"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),  # not CWD-relative (D1)
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Structure-Aware Agentic Document Intelligence System"
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"
    # Host headers the API answers to (DNS-rebinding guard). "*" disables the check.
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1", "::1", "testserver"])
    # Interactive API docs (/docs, /openapi.json)
    api_docs_enabled: bool = True
    # Extra attempts to reach PostgreSQL/Qdrant at startup, 2 s apart
    storage_startup_retries: int = Field(default=5, ge=0, le=60)
    shutdown_grace_seconds: float = Field(default=20.0, ge=0, le=600)
    hardware_profile: HardwareProfile = "cpu"

    # Provisional (OPEN-UQ-14) — configurable; not locked architecture
    max_upload_bytes: int = Field(default=50 * 1024 * 1024, description="Provisional OPEN-UQ-14")
    max_pdf_pages: int = Field(default=500, description="Provisional OPEN-UQ-14")

    # Provisional M3 chunking defaults — not stakeholder-locked
    chunk_max_chars: int = Field(default=1200, description="Provisional M3 chunk size")
    chunk_overlap: int = Field(default=150, description="Provisional M3 chunk overlap")

    # Provisional M4 BM25 defaults (Okapi BM25 literature norms; not locked)
    bm25_k1: float = Field(default=1.5, description="Provisional BM25 k1")
    bm25_b: float = Field(default=0.75, description="Provisional BM25 b")
    # None = no numeric floor. rank-bm25 Okapi IDF can be negative on small corpora.
    bm25_min_score: float | None = Field(
        default=None, description="Provisional optional min BM25 score (exclusive)"
    )
    bm25_default_top_k: int = Field(default=10, description="Provisional default top_k")

    # Provisional M5 dense retrieval — not stakeholder-locked
    # backend: mock (deterministic, tests) | sentence_transformers (local open-weight)
    embedding_backend: Literal["mock", "sentence_transformers"] = Field(
        default="sentence_transformers",
        description="Provisional M5 embedding backend",
    )
    embedding_model_id: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        description="Provisional default embedding model",
    )
    embedding_model_revision: str | None = Field(
        default=None, description="Optional HF revision pin"
    )
    embedding_dimension: int = Field(default=384, description="Expected embedding dim")
    embedding_normalize: bool = Field(default=True, description="L2-normalize embeddings")
    embedding_batch_size: int = Field(default=32, ge=1, le=256)
    embedding_device: Literal["auto", "cpu", "cuda"] = Field(
        default="auto", description="Device selection; auto prefers CPU unless cuda+profile"
    )
    embedding_query_prefix: str = Field(
        default="",
        description="Query prefix for models that need it (e.g. BGE)",
    )
    embedding_document_prefix: str = Field(
        default="",
        description="Document prefix when model requires asymmetric encoding",
    )
    embedding_allow_mock_in_production: bool = Field(
        default=False,
        description="Explicit override; mock embeddings are never silent and blocked in production",
    )
    dense_min_score: float | None = Field(
        default=None, description="Optional exclusive min cosine similarity"
    )
    dense_default_top_k: int = Field(default=10, description="Provisional dense top_k")

    # Provisional M6 hybrid RRF — not stakeholder-locked
    rrf_k: int = Field(default=60, description="Provisional RRF constant k")
    hybrid_bm25_top_k: int = Field(default=30, description="Provisional BM25 candidate count")
    hybrid_dense_top_k: int = Field(default=30, description="Provisional dense candidate count")
    hybrid_default_top_k: int = Field(default=10, description="Provisional hybrid final top_k")

    # Provisional M7 cross-encoder reranking — not stakeholder-locked
    reranker_enabled: bool = Field(default=True, description="Allow /api/search/rerank")
    # cross_encoder = sentence-transformers CrossEncoder; mock = tests only
    reranker_backend: Literal["cross_encoder", "mock"] = Field(
        default="cross_encoder",
        description="Production must use cross_encoder; mock is for CI only",
    )
    reranker_model_id: str = Field(
        default="cross-encoder/ms-marco-MiniLM-L-6-v2",
        description="Provisional default cross-encoder",
    )
    reranker_allow_mock_in_production: bool = Field(
        default=False, description="Explicit override; mock reranker blocked in production"
    )
    reranker_model_revision: str | None = Field(default=None)
    reranker_device: Literal["auto", "cpu", "cuda"] = Field(default="auto")
    reranker_batch_size: int = Field(default=16, ge=1, le=128)
    reranker_max_candidates: int = Field(default=50, ge=1, le=200)
    reranker_max_length: int = Field(default=512, ge=32, le=2048)

    # Provisional M9 grounded QA — not stakeholder-locked
    # huggingface = local transformers; mock = CI only (blocked in production unless allowed)
    llm_backend: Literal["huggingface", "mock"] = Field(
        default="huggingface",
        description="Production must use huggingface; mock is for CI",
    )
    llm_allow_mock_in_production: bool = Field(
        default=False, description="Explicit override; never silent"
    )
    llm_model_id: str = Field(
        default="Qwen/Qwen2.5-1.5B-Instruct",
        description="Provisional default small instruct model (~1.5B)",
    )
    llm_model_revision: str | None = Field(default=None)
    llm_device: Literal["auto", "cpu", "cuda"] = Field(default="auto")
    llm_max_new_tokens: int = Field(default=512, ge=16, le=4096)
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_max_question_chars: int = Field(default=2000, ge=1, le=20_000)
    llm_max_evidence_count: int = Field(default=5, ge=1, le=50)
    llm_max_evidence_chars: int = Field(default=6000, ge=200, le=100_000)
    llm_enabled: bool = Field(default=True)
    llm_max_generation_calls: int = Field(
        default=8, ge=1, le=20, description="Provisional: model calls allowed per answer"
    )
    llm_passages_per_call: int = Field(
        default=1, ge=1, le=5, description="Provisional: 1 gives exact citation of each statement"
    )
    llm_generation_budget_seconds: float = Field(
        default=900.0, ge=10, le=7200, description="Provisional: no new call starts after this"
    )

    # Provisional M10 agentic verification — not stakeholder-locked
    agent_enabled: bool = Field(default=True)
    agent_max_iterations: int = Field(default=3, ge=1, le=10)
    agent_max_subquestions: int = Field(default=5, ge=1, le=20)
    agent_max_retrieval_actions: int = Field(default=6, ge=1, le=30)
    agent_max_evidence_records: int = Field(default=20, ge=1, le=100)
    agent_max_generation_calls: int = Field(default=3, ge=1, le=10)
    agent_max_verify_attempts: int = Field(default=2, ge=1, le=10)
    # ADVISORY: checked between orchestration steps only. It cannot interrupt a model load or an
    # in-flight generation/embedding/rerank call, so wall time can exceed it (see D0 audit H-4).
    agent_timeout_seconds: float = Field(
        default=120.0,
        ge=0.001,
        le=600.0,
        description="Advisory between-step deadline; does not interrupt an active model call",
    )
    agent_verifier_backend: Literal["structural", "mock"] = Field(
        default="structural",
        description="structural token-overlap+consistency; mock for fixtures",
    )
    agent_min_claim_overlap: float = Field(
        default=0.25, ge=0.0, le=1.0, description="Min token overlap for supported"
    )
    agent_max_candidates_per_retrieval: int = Field(default=50, ge=1, le=200)

    # M11.2 optional LiteParse / OCRia-nano — existing remains default
    pdf_parser_backend: Literal["existing", "liteparse"] = Field(
        default="existing",
        description="PDF text extraction backend; existing=PyMuPDF (default)",
    )
    pdf_parser_allow_fallback: bool = Field(
        default=False,
        description="If true, LiteParse failures may fall back to existing (explicit only)",
    )
    liteparse_ocr_backend: str = Field(
        default="ocria-nano",
        description="LiteParse ocr_backend value (ocria-nano → OCRia-nano-1.5 weights)",
    )

    data_dir: Path = DEFAULT_DATA_DIR
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:5174",
            "http://localhost:5174",
        ]
    )

    # Durable storage adapters (OPEN-UQ-01). Defaults keep the working filesystem + NumPy path.
    document_metadata_backend: Literal["filesystem", "postgres"] = Field(
        default="filesystem",
        description="Provisional metadata/chunk catalog; filesystem remains the default",
    )
    vector_store_backend: Literal["numpy", "qdrant"] = Field(
        default="numpy",
        description="numpy = local exact cosine; qdrant = persistent dense search",
    )
    database_url: str | None = Field(
        default=None,
        description="PostgreSQL DSN used only when DOCUMENT_METADATA_BACKEND=postgres",
    )
    qdrant_url: str | None = Field(
        default=None,
        description="Qdrant HTTP URL used when VECTOR_STORE_BACKEND=qdrant",
    )
    qdrant_path: Path | None = Field(
        default=None,
        description="Local on-disk Qdrant path when QDRANT_URL is unset",
    )
    qdrant_api_key: str | None = Field(
        default=None,
        description="Optional Qdrant API key; never logged",
    )
    qdrant_collection: str = Field(
        default="stair_dense_v1",
        description="Qdrant collection for dense chunk vectors",
    )
    storage_dual_write_filesystem: bool = Field(
        default=True,
        description="When a durable backend is selected, also write filesystem artifacts",
    )
    storage_migrate_on_start: bool = Field(
        default=True,
        description="Copy existing filesystem artifacts into the selected durable backend",
    )

    @field_validator("data_dir", mode="after")
    @classmethod
    def _absolute_data_dir(cls, v: Path) -> Path:
        v = v.expanduser()
        return (v if v.is_absolute() else BACKEND_DIR / v).resolve()

    @field_validator("qdrant_path", mode="after")
    @classmethod
    def _absolute_qdrant_path(cls, v: Path | None) -> Path | None:
        if v is None:
            return None
        v = v.expanduser()
        return (v if v.is_absolute() else BACKEND_DIR / v).resolve()

    @property
    def documents_dir(self) -> Path:
        return self.data_dir / "documents"

    @property
    def metadata_dir(self) -> Path:
        return self.data_dir / "metadata"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.documents_dir.mkdir(parents=True, exist_ok=True)
    settings.metadata_dir.mkdir(parents=True, exist_ok=True)
    return settings
