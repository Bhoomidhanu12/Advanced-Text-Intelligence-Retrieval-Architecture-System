"""Effective backend status: derived from real instances / runtime outcomes.

Never infers identity from environment-variable labels alone. When no instance
exists yet, a *non-loading* probe (importlib.util.find_spec) decides between
"real, not loaded" and "unavailable". Probes never import heavy packages, load
weights or download anything.
"""

from __future__ import annotations

import importlib.util
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, TypeVar

from app.redaction import redact_text
from app.config import Settings
from app.models.backend import BackendInfo, BackendReport

logger = logging.getLogger(__name__)
T = TypeVar("T")


# --------------------------------------------------------------------------- stats


@dataclass
class InferenceStats:
    calls: int = 0
    successes: int = 0
    failures: int = 0
    last_ok: bool | None = None
    last_error: str | None = None
    last_at: str | None = None

    def record_success(self) -> None:
        self.calls += 1
        self.successes += 1
        self.last_ok = True
        self.last_at = datetime.now(timezone.utc).isoformat()

    def record_failure(self, message: str) -> None:
        self.calls += 1
        self.failures += 1
        self.last_ok = False
        self.last_error = redact_text(message)
        self.last_at = datetime.now(timezone.utc).isoformat()


def stats_of(obj: Any) -> InferenceStats:
    """Per-instance stats stored on the object (works for test doubles too)."""
    try:
        return obj.__dict__.setdefault("_inference_stats", InferenceStats())
    except AttributeError:  # objects without __dict__ cannot be tracked
        return InferenceStats()


def run_tracked(obj: Any, fn: Callable[[], T]) -> T:
    """Run an inference callable and record success/failure on ``obj``."""
    try:
        result = fn()
    except Exception as exc:
        stats_of(obj).record_failure(f"{type(exc).__name__}: {exc}")
        raise
    stats_of(obj).record_success()
    return result


def note_failure(obj: Any, message: str) -> None:
    """Record an inference failure detected *after* the call returned (e.g. NaN scores)."""
    stats_of(obj).record_failure(message)


# --------------------------------------------------------------------------- builders


def _apply_stats(info: BackendInfo, obj: Any) -> BackendInfo:
    s = stats_of(obj)
    info.inference_calls = s.calls
    info.inference_failures = s.failures
    info.inference_succeeded = s.last_ok
    info.last_error = s.last_error
    return info


def info_from_embedding(backend: Any, settings: Settings) -> BackendInfo:
    kind = getattr(backend, "kind", "mock")
    unavailable = kind == "unavailable"
    return _apply_stats(
        BackendInfo(
            component="embedding",
            kind=kind,
            state="unavailable" if unavailable else "loaded",
            backend=getattr(backend, "backend_name", "unknown"),
            configured_backend=settings.embedding_backend,
            model_id=str(getattr(backend, "model_id", settings.embedding_model_id)),
            configured_model_id=settings.embedding_model_id,
            model_revision=getattr(backend, "model_revision", None),
            device=str(getattr(backend, "device", "") or "") or None,
            model_loaded=not unavailable,
            identity_source="instance",
            error_code=getattr(backend, "load_error_code", None),
            error=getattr(backend, "load_error", None),
        ),
        backend,
    )


def info_from_reranker(backend: Any, settings: Settings) -> BackendInfo:
    return _apply_stats(
        BackendInfo(
            component="reranker",
            kind=getattr(backend, "kind", "mock"),
            state="loaded",
            backend=getattr(backend, "backend_name", "unknown"),
            configured_backend=settings.reranker_backend,
            model_id=str(getattr(backend, "model_id", settings.reranker_model_id)),
            configured_model_id=settings.reranker_model_id,
            model_revision=getattr(backend, "revision", None),
            device=getattr(backend, "device", None),
            model_loaded=True,
            identity_source="instance",
        ),
        backend,
    )


def info_from_llm(backend: Any, settings: Settings) -> BackendInfo:
    return _apply_stats(
        BackendInfo(
            component="llm",
            kind=getattr(backend, "kind", "mock"),
            state="loaded",
            backend=getattr(backend, "backend_name", "unknown"),
            configured_backend=settings.llm_backend,
            model_id=str(getattr(backend, "model_id", settings.llm_model_id)),
            configured_model_id=settings.llm_model_id,
            model_revision=getattr(backend, "revision", None),
            device=getattr(backend, "device", None),
            model_loaded=True,
            identity_source="instance",
        ),
        backend,
    )


def _missing(modules: Iterable[str]) -> list[str]:
    missing: list[str] = []
    for name in modules:
        try:
            if importlib.util.find_spec(name) is None:
                missing.append(name)
        except (ImportError, ValueError):
            missing.append(name)
    return missing


def _probe_info(
    *,
    component: str,
    settings_backend: str,
    real_backend_name: str,
    configured_model_id: str,
    revision: str | None,
    device: str | None,
    required_modules: tuple[str, ...],
    enabled: bool = True,
    last_error: tuple[str, str] | None = None,
) -> BackendInfo:
    """Status without an instance: configuration + non-loading dependency probe."""
    if settings_backend == "mock":
        return BackendInfo(
            component=component,  # type: ignore[arg-type]
            kind="mock",
            state="disabled" if not enabled else "not_loaded",
            backend="mock",
            configured_backend=settings_backend,
            model_id=f"mock/{configured_model_id}",
            configured_model_id=configured_model_id,
            model_revision=None,
            device=device,
            model_loaded=False,
            identity_source="configuration",
        )
    missing = _missing(required_modules)
    if last_error is not None:
        code, message = last_error
        return BackendInfo(
            component=component,  # type: ignore[arg-type]
            kind="unavailable",
            state="unavailable",
            backend="unavailable",
            configured_backend=settings_backend,
            model_id=configured_model_id,
            configured_model_id=configured_model_id,
            model_revision=revision,
            device=device,
            model_loaded=False,
            identity_source="configuration",
            error_code=code,
            error=message,
        )
    if missing:
        return BackendInfo(
            component=component,  # type: ignore[arg-type]
            kind="unavailable",
            state="disabled" if not enabled else "unavailable",
            backend="unavailable",
            configured_backend=settings_backend,
            model_id=configured_model_id,
            configured_model_id=configured_model_id,
            model_revision=revision,
            device=device,
            model_loaded=False,
            identity_source="configuration",
            error_code=f"{component}_backend_unavailable",
            error="Required package(s) not installed: " + ", ".join(missing),
        )
    return BackendInfo(
        component=component,  # type: ignore[arg-type]
        kind="real",
        state="disabled" if not enabled else "not_loaded",
        backend=real_backend_name,
        configured_backend=settings_backend,
        model_id=configured_model_id,
        configured_model_id=configured_model_id,
        model_revision=revision,
        device=device,
        model_loaded=False,
        identity_source="configuration",
    )


def embedding_status(settings: Settings) -> BackendInfo:
    from app.services.embeddings import embedding_last_failure, peek_embedding_backend

    inst = peek_embedding_backend(settings)
    if inst is not None:
        return info_from_embedding(inst, settings)
    return _probe_info(
        component="embedding",
        settings_backend=settings.embedding_backend,
        real_backend_name="sentence_transformers",
        configured_model_id=settings.embedding_model_id,
        revision=settings.embedding_model_revision,
        device=settings.embedding_device,
        required_modules=("sentence_transformers",),
        last_error=embedding_last_failure(settings),
    )


def reranker_status(settings: Settings) -> BackendInfo:
    from app.services.reranker import peek_reranker_backend, reranker_last_failure

    inst = peek_reranker_backend(settings)
    if inst is not None:
        return info_from_reranker(inst, settings)
    return _probe_info(
        component="reranker",
        settings_backend=settings.reranker_backend,
        real_backend_name="cross_encoder",
        configured_model_id=settings.reranker_model_id,
        revision=settings.reranker_model_revision,
        device=settings.reranker_device,
        required_modules=("sentence_transformers",),
        enabled=settings.reranker_enabled,
        last_error=reranker_last_failure(settings),
    )


def llm_status(settings: Settings) -> BackendInfo:
    from app.services.llm import llm_last_failure, peek_llm_generator

    inst = peek_llm_generator(settings)
    if inst is not None:
        return info_from_llm(inst, settings)
    return _probe_info(
        component="llm",
        settings_backend=settings.llm_backend,
        real_backend_name="huggingface",
        configured_model_id=settings.llm_model_id,
        revision=settings.llm_model_revision,
        device=settings.llm_device,
        required_modules=("torch", "transformers"),
        enabled=settings.llm_enabled,
        last_error=llm_last_failure(settings),
    )


def system_report(settings: Settings) -> BackendReport:
    infos = [embedding_status(settings), reranker_status(settings), llm_status(settings)]
    return BackendReport(
        backends=infos,
        all_real=all(i.kind == "real" for i in infos),
        any_mock=any(i.kind == "mock" for i in infos),
        any_unavailable=any(i.kind == "unavailable" for i in infos),
        mode=backend_mode_string(infos),
    )


# --------------------------------------------------------------------------- labels


def backend_mode_string(infos: Iterable[BackendInfo], *, bm25: str = "real") -> str:
    """Experiment label derived from effective kinds, e.g. 'bm25=real;dense=mock;rerank=mock;llm=mock'."""
    names = {"embedding": "dense", "reranker": "rerank", "llm": "llm"}
    parts = [f"bm25={bm25}"]
    for info in infos:
        parts.append(f"{names[info.component]}={info.kind}")
    return ";".join(parts)


def real_benchmark_eligible(infos: Iterable[BackendInfo], required: tuple[str, ...]) -> bool:
    """True only if every *required* component is a real, available backend."""
    by = {i.component: i for i in infos}
    return all(c in by and by[c].kind == "real" for c in required)


def collect_backends(settings: Settings, *components: str) -> list[BackendInfo]:
    """Effective status for the named components (instances if loaded, probe otherwise)."""
    fns = {"embedding": embedding_status, "reranker": reranker_status, "llm": llm_status}
    return [fns[c](settings) for c in components]
