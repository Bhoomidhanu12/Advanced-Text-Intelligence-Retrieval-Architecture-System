"""Cross-encoder reranking backends (M7).

Default production model (provisional): cross-encoder/ms-marco-MiniLM-L-6-v2
- ~22M MiniLM, Apache-2.0, MS MARCO trained, strong CPU/T4 fit.
- Joint query–passage scoring (true cross-encoder), unlike bi-encoder cosine.

`mock` backend is for automated tests only. Production must use cross_encoder;
unavailable models raise AppError — never silently invent scores.
"""

from __future__ import annotations

import threading

import hashlib
import logging
import re
import time
from abc import ABC, abstractmethod

from app.config import Settings
from app.errors import AppError
logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


class RerankerBackend(ABC):
    model_id: str
    backend_name: str
    kind: str = "real"  # real | mock

    @abstractmethod
    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Score (query, document) pairs; higher = more relevant."""


class MockRerankerBackend(RerankerBackend):
    """Deterministic lexical-overlap scores for CI (not production quality)."""

    backend_name = "mock"
    kind = "mock"

    def __init__(self, settings: Settings) -> None:
        self.model_id = f"mock/{settings.reranker_model_id}"

    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
        out: list[float] = []
        for query, doc in pairs:
            out.append(_mock_relevance(query, doc))
        return out


class CrossEncoderBackend(RerankerBackend):
    backend_name = "cross_encoder"
    kind = "real"

    def __init__(self, settings: Settings) -> None:
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as exc:
            raise AppError(
                "reranker_unavailable",
                "sentence-transformers is not installed. "
                "Install sentence-transformers or disable reranking. "
                "Mock backend is not used in production.",
                status_code=503,
            ) from exc

        self.model_id = settings.reranker_model_id
        self.revision = settings.reranker_model_revision
        self.batch_size = settings.reranker_batch_size
        self.max_length = settings.reranker_max_length
        self.device = resolve_reranker_device(settings)
        t0 = time.perf_counter()
        try:
            kwargs: dict = {"device": self.device, "max_length": self.max_length}
            if self.revision:
                kwargs["revision"] = self.revision
            try:
                self._model = CrossEncoder(self.model_id, **kwargs)
            except TypeError:
                self._model = CrossEncoder(self.model_id, device=self.device)
        except Exception as exc:
            raise AppError(
                "reranker_load_failed",
                f"Failed to load cross-encoder '{self.model_id}': {exc}",
                status_code=503,
            ) from exc
        self.load_time_ms = (time.perf_counter() - t0) * 1000
        logger.info(
            "Loaded cross-encoder %s on %s (load_ms=%.1f)",
            self.model_id,
            self.device,
            self.load_time_ms,
        )

    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
        if not pairs:
            return []
        try:
            scores = self._model.predict(
                pairs,
                batch_size=self.batch_size,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise AppError(
                "reranker_inference_failed",
                f"Cross-encoder inference failed: {exc}",
                status_code=500,
            ) from exc
        return [float(s) for s in scores]


_reranker_singleton: RerankerBackend | None = None
_reranker_key: tuple | None = None
# D1: one thread builds the (slow) CrossEncoder; concurrent callers wait and reuse it.
_reranker_lock = threading.RLock()
# Last load failure per config key so status reporting can explain "unavailable".
_reranker_last_failure: dict[tuple, tuple[str, str]] = {}


def _reranker_cache_key(settings: Settings) -> tuple:
    return (
        settings.reranker_backend,
        settings.reranker_model_id,
        settings.reranker_model_revision,
        settings.reranker_device,
        settings.hardware_profile,
        settings.reranker_batch_size,
        settings.reranker_max_length,
    )


def reranker_last_failure(settings: Settings) -> tuple[str, str] | None:
    return _reranker_last_failure.get(_reranker_cache_key(settings))


def get_reranker_backend(settings: Settings) -> RerankerBackend:
    """Load (or reuse) the configured reranker. No silent mock fallback in production."""
    global _reranker_singleton, _reranker_key
    if not settings.reranker_enabled:
        raise AppError(
            "reranker_disabled",
            "Reranking is disabled (RERANKER_ENABLED=false).",
            status_code=403,
        )

    key = _reranker_cache_key(settings)
    if _reranker_singleton is not None and _reranker_key == key:
        return _reranker_singleton

    with _reranker_lock:
        if _reranker_singleton is not None and _reranker_key == key:
            return _reranker_singleton
        if settings.reranker_backend == "mock":
            _assert_mock_policy(settings)
            backend: RerankerBackend = MockRerankerBackend(settings)
        elif settings.reranker_backend == "cross_encoder":
            try:
                backend = CrossEncoderBackend(settings)
                _reranker_last_failure.pop(key, None)
            except AppError as exc:
                if exc.code not in ("reranker_unavailable", "reranker_load_failed"):
                    raise
                if _reranker_last_failure.get(key) != (exc.code, exc.message):
                    logger.error("Real reranker backend unavailable (%s): %s", exc.code, exc.message)
                _reranker_last_failure[key] = (exc.code, exc.message)
                raise
        else:
            raise AppError(
                "invalid_reranker_backend",
                f"Unknown reranker backend: {settings.reranker_backend}",
                status_code=400,
            )

        _reranker_singleton = backend
        _reranker_key = key
        return backend


def _assert_mock_policy(settings: Settings) -> None:
    if settings.app_env.lower() == "production" and not settings.reranker_allow_mock_in_production:
        raise AppError(
            "mock_reranker_forbidden",
            "Mock reranker backend is not allowed in production. "
            "Set RERANKER_BACKEND=cross_encoder or explicitly set "
            "RERANKER_ALLOW_MOCK_IN_PRODUCTION=true.",
            status_code=403,
        )


def peek_reranker_backend(settings: Settings) -> RerankerBackend | None:
    """Cached reranker for the current config, or None. Never loads a model."""
    key = _reranker_cache_key(settings)
    if _reranker_singleton is not None and _reranker_key == key:
        return _reranker_singleton
    return None


def reset_reranker_backend() -> None:
    global _reranker_singleton, _reranker_key
    with _reranker_lock:
        _reranker_singleton = None
        _reranker_key = None
        _reranker_last_failure.clear()


def build_query_chunk_pairs(query: str, texts: list[str]) -> list[tuple[str, str]]:
    q = (query or "").strip()
    return [(q, (t or "")) for t in texts]


def resolve_reranker_device(settings: Settings) -> str:
    """CPU fallback; do not silently place models on tiny GPUs."""
    from app.services.embeddings import _cuda_available

    requested = settings.reranker_device
    if requested == "cpu":
        return "cpu"
    if requested == "cuda":
        if _cuda_available():
            return "cuda"
        logger.warning("reranker_device=cuda requested but CUDA unavailable; using CPU")
        return "cpu"
    if settings.hardware_profile in ("t4_class", "gpu_24gb_optional") and _cuda_available():
        return "cuda"
    return "cpu"


def _mock_relevance(query: str, doc: str) -> float:
    """Higher when query tokens overlap document; tiny hash jitter for ties."""
    q_toks = set(_WORD_RE.findall(query.casefold()))
    d_toks = set(_WORD_RE.findall(doc.casefold()))
    if not q_toks:
        return 0.0
    overlap = len(q_toks & d_toks) / len(q_toks)
    digest = hashlib.sha256(f"{query}\0{doc}".encode("utf-8")).hexdigest()
    jitter = int(digest[:6], 16) / 0xFFFFFF * 1e-6
    return float(overlap + jitter)
