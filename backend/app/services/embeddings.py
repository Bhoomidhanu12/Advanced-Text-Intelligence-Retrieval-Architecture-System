"""Embedding backends for dense retrieval (M5).

Default production model (provisional): sentence-transformers/all-MiniLM-L6-v2
- ~22M params, 384-d, Apache-2.0, strong CPU fit, no query/doc prompt required.

Alternative (configurable): BAAI/bge-small-en-v1.5 — set EMBEDDING_MODEL_ID and
EMBEDDING_QUERY_PREFIX='Represent this sentence for searching: '.

`mock` backend: deterministic hash-derived unit vectors for tests (no model download).
It is used ONLY when EMBEDDING_BACKEND=mock is set explicitly. A real
(`sentence_transformers`) configuration whose package or model is unavailable yields an
`UnavailableEmbeddingBackend`: it keeps the configured identity so registry operations
(delete / invalidate / stale checks) still work, but any embedding call raises a 503.
Random-hash vectors are never substituted for real embeddings.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from abc import ABC, abstractmethod
from typing import Literal

import numpy as np

from app.config import Settings
from app.errors import AppError
from app.models.retrieval import EMBEDDING_CONFIG_VERSION
from app.services.backend_status import run_tracked

logger = logging.getLogger(__name__)

Role = Literal["query", "document"]


class EmbeddingBackend(ABC):
    model_id: str
    model_revision: str | None
    dimension: int
    normalize: bool
    config_version: str = EMBEDDING_CONFIG_VERSION
    backend_name: str
    # real | mock | unavailable  (what actually produces the vectors)
    kind: Literal["real", "mock", "unavailable"] = "real"

    @abstractmethod
    def embed(self, texts: list[str], *, role: Role) -> np.ndarray:
        """Return float32 array shape (n, dimension). Empty strings → zero then normalize skip."""

    def ensure_available(self) -> None:
        """Raise AppError(503) if this backend cannot produce embeddings. No-op otherwise."""

    def embed_query(self, text: str) -> np.ndarray:
        return run_tracked(self, lambda: self.embed([text], role="query")[0])

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return run_tracked(self, lambda: self.embed(texts, role="document"))


def resolve_device(settings: Settings) -> str:
    """Select device without silently placing large models on tiny GPUs."""
    requested = settings.embedding_device
    if requested == "cpu":
        return "cpu"
    if requested == "cuda":
        if _cuda_available():
            return "cuda"
        logger.warning("embedding_device=cuda requested but CUDA unavailable; using CPU")
        return "cpu"
    # auto
    profile = settings.hardware_profile
    if profile in ("t4_class", "gpu_24gb_optional") and _cuda_available():
        return "cuda"
    if profile == "low_vram":
        # 2GB VRAM: keep embeddings on CPU by default
        return "cpu"
    return "cpu"


def _cuda_available() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def l2_normalize(vectors: np.ndarray, *, eps: float = 1e-12) -> np.ndarray:
    if vectors.size == 0:
        return vectors
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    norms = np.maximum(norms, eps)
    return (vectors / norms).astype(np.float32)


def cosine_similarity_matrix(query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Cosine similarity; assumes rows may already be L2-normalized."""
    q = query.astype(np.float32).reshape(-1)
    if matrix.size == 0:
        return np.asarray([], dtype=np.float32)
    # If not normalized, normalize for cosine
    qn = q / max(float(np.linalg.norm(q)), 1e-12)
    m_norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    m_norms = np.maximum(m_norms, 1e-12)
    mn = matrix / m_norms
    return (mn @ qn).astype(np.float32)


class MockEmbeddingBackend(EmbeddingBackend):
    """Deterministic pseudo-embeddings from text hashes (unit tests / CPU-only CI)."""

    backend_name = "mock"
    kind = "mock"

    def __init__(self, settings: Settings) -> None:
        self.model_id = f"mock/{settings.embedding_model_id}"
        self.model_revision = "mock-1"
        self.dimension = settings.embedding_dimension
        self.normalize = settings.embedding_normalize
        self.query_prefix = settings.embedding_query_prefix
        self.document_prefix = settings.embedding_document_prefix

    def embed(self, texts: list[str], *, role: Role) -> np.ndarray:
        prefix = self.query_prefix if role == "query" else self.document_prefix
        out = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for i, raw in enumerate(texts):
            text = f"{prefix}{raw or ''}".strip()
            if not text:
                continue
            out[i] = _hash_vector(text, self.dimension)
        if self.normalize:
            # Keep exact zeros for empty inputs
            for i, raw in enumerate(texts):
                text = f"{prefix}{raw or ''}".strip()
                if text:
                    out[i : i + 1] = l2_normalize(out[i : i + 1])
        return out


class UnavailableEmbeddingBackend(EmbeddingBackend):
    """Placeholder for a configured real backend that cannot load.

    Carries the *configured* identity (so stored indexes can still be listed, deleted and
    invalidated) but never produces vectors.
    """

    backend_name = "unavailable"
    kind = "unavailable"

    def __init__(self, settings: Settings, *, code: str, message: str) -> None:
        self.model_id = settings.embedding_model_id
        self.model_revision = settings.embedding_model_revision
        self.dimension = settings.embedding_dimension
        self.normalize = settings.embedding_normalize
        self.device = None
        self.load_error_code = code
        self.load_error = message

    def ensure_available(self) -> None:
        raise AppError(self.load_error_code, self.load_error, status_code=503)

    def embed(self, texts: list[str], *, role: Role) -> np.ndarray:
        self.ensure_available()
        raise AssertionError("unreachable")  # pragma: no cover


class SentenceTransformerBackend(EmbeddingBackend):
    backend_name = "sentence_transformers"
    kind = "real"

    def __init__(self, settings: Settings) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise AppError(
                "embedding_backend_unavailable",
                "sentence-transformers is not installed; install it, or set "
                "EMBEDDING_BACKEND=mock explicitly for tests / development (mock vectors "
                "have no semantics).",
                status_code=503,
            ) from exc

        self.model_id = settings.embedding_model_id
        self.model_revision = settings.embedding_model_revision
        self.dimension = settings.embedding_dimension
        self.normalize = settings.embedding_normalize
        self.batch_size = settings.embedding_batch_size
        self.query_prefix = settings.embedding_query_prefix
        self.document_prefix = settings.embedding_document_prefix
        self.device = resolve_device(settings)
        t0 = time.perf_counter()
        kwargs: dict = {"device": self.device}
        if self.model_revision:
            kwargs["revision"] = self.model_revision
        try:
            try:
                self._model = SentenceTransformer(self.model_id, **kwargs)
            except TypeError:
                # Older ST may not accept revision kw
                self._model = SentenceTransformer(self.model_id, device=self.device)
        except Exception as exc:
            raise AppError(
                "embedding_model_load_failed",
                f"Failed to load embedding model '{self.model_id}': {exc}",
                status_code=503,
            ) from exc
        self.load_time_ms = (time.perf_counter() - t0) * 1000
        actual_dim = int(self._model.get_sentence_embedding_dimension())
        if actual_dim != self.dimension:
            logger.warning(
                "Configured embedding_dimension=%s but model reports %s; using model dim",
                self.dimension,
                actual_dim,
            )
            self.dimension = actual_dim
        logger.info(
            "Loaded embedding model %s on %s (dim=%s, load_ms=%.1f)",
            self.model_id,
            self.device,
            self.dimension,
            self.load_time_ms,
        )

    def embed(self, texts: list[str], *, role: Role) -> np.ndarray:
        prefix = self.query_prefix if role == "query" else self.document_prefix
        prepared: list[str] = []
        empty_mask: list[bool] = []
        for raw in texts:
            text = f"{prefix}{raw or ''}".strip()
            empty_mask.append(not bool(text))
            prepared.append(text if text else "")
        if not prepared:
            return np.zeros((0, self.dimension), dtype=np.float32)
        try:
            vectors = self._model.encode(
                prepared,
                batch_size=self.batch_size,
                convert_to_numpy=True,
                normalize_embeddings=False,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise AppError(
                "embedding_failed",
                f"Embedding generation failed: {exc}",
                status_code=500,
            ) from exc
        arr = np.asarray(vectors, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.shape[1] != self.dimension:
            raise AppError(
                "embedding_dimension_mismatch",
                f"Expected dim {self.dimension}, got {arr.shape[1]}",
                status_code=500,
            )
        for i, is_empty in enumerate(empty_mask):
            if is_empty:
                arr[i] = 0.0
        if self.normalize:
            for i, is_empty in enumerate(empty_mask):
                if not is_empty:
                    arr[i : i + 1] = l2_normalize(arr[i : i + 1])
        return arr


_backend_lock = threading.RLock()
_backend_singleton: EmbeddingBackend | None = None
_backend_key: tuple | None = None
# Last load failure per config key (so status reporting can explain "unavailable").
_last_failure: dict[tuple, tuple[str, str]] = {}


def _backend_cache_key(settings: Settings) -> tuple:
    return (
        settings.embedding_backend,
        settings.embedding_model_id,
        settings.embedding_model_revision,
        settings.embedding_dimension,
        settings.embedding_device,
        settings.hardware_profile,
        settings.embedding_normalize,
        settings.embedding_query_prefix,
        settings.embedding_document_prefix,
    )


def _assert_mock_policy(settings: Settings) -> None:
    if settings.embedding_backend != "mock":
        return
    if settings.app_env.lower() == "production" and not settings.embedding_allow_mock_in_production:
        raise AppError(
            "mock_embedding_forbidden",
            "Mock embedding backend is not allowed in production. "
            "Set EMBEDDING_BACKEND=sentence_transformers or explicitly set "
            "EMBEDDING_ALLOW_MOCK_IN_PRODUCTION=true.",
            status_code=403,
        )


def peek_embedding_backend(settings: Settings) -> EmbeddingBackend | None:
    """Return the cached backend for the current config, or None. Never loads a model."""
    if _backend_singleton is not None and _backend_key == _backend_cache_key(settings):
        return _backend_singleton
    return None


def embedding_last_failure(settings: Settings) -> tuple[str, str] | None:
    return _last_failure.get(_backend_cache_key(settings))


def get_embedding_backend(settings: Settings) -> EmbeddingBackend:
    """Return the configured backend. Real mode NEVER falls back to mock.

    If the real backend cannot load, an ``UnavailableEmbeddingBackend`` is returned (not
    cached, so a later install/fix is picked up). Embedding calls on it raise 503.
    """
    key = _backend_cache_key(settings)
    if _backend_singleton is not None and _backend_key == key:
        return _backend_singleton
    with _backend_lock:  # D1: one thread loads the model; concurrent callers wait and reuse it
        if _backend_singleton is not None and _backend_key == key:
            return _backend_singleton
        return _build_embedding_backend(settings, key)


def _build_embedding_backend(settings: Settings, key: tuple) -> EmbeddingBackend:
    global _backend_singleton, _backend_key
    if settings.embedding_backend == "mock":
        _assert_mock_policy(settings)
        backend: EmbeddingBackend = MockEmbeddingBackend(settings)
    elif settings.embedding_backend == "sentence_transformers":
        try:
            backend = SentenceTransformerBackend(settings)
            _last_failure.pop(key, None)
        except AppError as exc:
            if exc.code not in ("embedding_backend_unavailable", "embedding_model_load_failed"):
                raise
            if _last_failure.get(key) != (exc.code, exc.message):  # log once per distinct failure
                logger.error("Real embedding backend unavailable (%s): %s", exc.code, exc.message)
            _last_failure[key] = (exc.code, exc.message)
            return UnavailableEmbeddingBackend(settings, code=exc.code, message=exc.message)
    else:
        raise AppError(
            "invalid_embedding_backend",
            f"Unknown embedding backend: {settings.embedding_backend}",
            status_code=400,
        )
    _backend_singleton = backend
    _backend_key = key
    return backend


def reset_embedding_backend() -> None:
    global _backend_singleton, _backend_key
    with _backend_lock:
        _backend_singleton = None
        _backend_key = None
        _last_failure.clear()


def _hash_vector(text: str, dim: int) -> np.ndarray:
    """Map text to a deterministic dense vector in R^dim."""
    seed = hashlib.sha256(text.encode("utf-8")).digest()
    rng = np.random.default_rng(int.from_bytes(seed[:8], "little"))
    vec = rng.standard_normal(dim).astype(np.float32)
    return vec
