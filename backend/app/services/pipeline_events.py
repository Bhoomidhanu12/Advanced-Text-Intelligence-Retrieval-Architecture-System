"""Live pipeline stage events for conversational runs.

Events are emitted only when a sink is bound to the current context. Existing
search/QA endpoints keep their contracts and do not invent timings.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from app.errors import AppError
from app.redaction import redact_text

StageStatus = str
EventSink = Callable[[dict[str, Any]], None]

PIPELINE_STAGES: tuple[tuple[str, str], ...] = (
    ("request_understanding", "Request understanding"),
    ("document_selection", "Document selection"),
    ("query_embedding", "Query embedding"),
    ("bm25_retrieval", "BM25 retrieval"),
    ("semantic_retrieval", "Semantic retrieval"),
    ("hybrid_fusion", "Hybrid fusion"),
    ("crossencoder_rerank", "CrossEncoder reranking"),
    ("evidence_selection", "Evidence selection"),
    ("answer_generation", "Answer generation"),
    ("citation_verification", "Citation check"),
    ("final_response", "Final response"),
)

_SINK: ContextVar[EventSink | None] = ContextVar("pipeline_event_sink", default=None)
_SAFE_META_KEYS = {
    "query_chars",
    "document_ids",
    "document_labels",
    "selection_source",
    "document_count",
    "ready_document_count",
    "candidate_count",
    "result_count",
    "evidence_count",
    "citation_count",
    "usable_evidence_count",
    "model_id",
    "model_revision",
    "backend",
    "backend_kind",
    "device",
    "vector_store_backend",
    "embedding_dimension",
    "retrieval_mode",
    "answer_status",
    "llm_invoked",
    "reason",
    "search_count",
    "calls_done",
    "calls_planned",
    "quoted_claims",
    "unverified_claims",
    "withheld_claims",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def bind_sink(sink: EventSink | None):
    return _SINK.set(sink)


def reset_sink(token) -> None:
    _SINK.reset(token)


def current_sink() -> EventSink | None:
    return _SINK.get()


def _safe_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    out: dict[str, Any] = {}
    for key, value in metadata.items():
        if key not in _SAFE_META_KEYS:
            continue
        if isinstance(value, str):
            out[key] = redact_text(value)
        elif isinstance(value, (int, float, bool)) or value is None:
            out[key] = value
        elif isinstance(value, list) and all(isinstance(x, str) for x in value):
            out[key] = value[:50]
        else:
            out[key] = value
    return out


def emit_event(payload: dict[str, Any]) -> None:
    sink = current_sink()
    if sink is None:
        return
    sink(payload)


def emit_stage(
    stage: str,
    status: StageStatus,
    *,
    started_at: str | None = None,
    ended_at: str | None = None,
    duration_ms: float | None = None,
    metadata: dict[str, Any] | None = None,
    error_code: str | None = None,
    error: str | None = None,
) -> None:
    emit_event(
        {
            "event": "stage",
            "stage": stage,
            "label": dict(PIPELINE_STAGES).get(stage, stage),
            "status": status,
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_ms": None if duration_ms is None else round(float(duration_ms), 3),
            "metadata": _safe_metadata(metadata),
            "error_code": error_code,
            "error": None if error is None else redact_text(error),
        }
    )


def pending_snapshot() -> list[dict[str, Any]]:
    return [
        {
            "event": "stage",
            "stage": stage,
            "label": label,
            "status": "pending",
            "started_at": None,
            "ended_at": None,
            "duration_ms": None,
            "metadata": {},
            "error_code": None,
            "error": None,
        }
        for stage, label in PIPELINE_STAGES
    ]


@contextmanager
def accumulate_stages() -> Iterator[None]:
    """For repeated searches: report each stage's total time and how often it ran."""
    outer = current_sink()
    if outer is None:
        yield
        return
    totals: dict[str, float] = {}
    counts: dict[str, int] = {}

    def forward(event: dict[str, Any]) -> None:
        if event.get("event") == "stage" and event.get("status") == "completed":
            stage = event["stage"]
            totals[stage] = totals.get(stage, 0.0) + (event.get("duration_ms") or 0.0)
            counts[stage] = counts.get(stage, 0) + 1
            event = {**event, "duration_ms": round(totals[stage], 3), "metadata": {**event.get("metadata", {}), "search_count": counts[stage]}}
        outer(event)

    token = bind_sink(forward)
    try:
        yield
    finally:
        reset_sink(token)


@contextmanager
def stage_span(stage: str, metadata: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
    """Emit running/completed around a real operation. Failures are recorded then re-raised."""
    live = dict(metadata or {})
    if current_sink() is None:
        yield live
        return
    started = utc_now()
    t0 = datetime.now(timezone.utc)
    emit_stage(stage, "running", started_at=started, metadata=live)
    try:
        yield live
    except AppError as exc:
        ended = utc_now()
        duration = (datetime.now(timezone.utc) - t0).total_seconds() * 1000
        emit_stage(
            stage,
            "failed",
            started_at=started,
            ended_at=ended,
            duration_ms=duration,
            metadata=live,
            error_code=exc.code,
            error=exc.message,
        )
        raise
    except Exception as exc:  # noqa: BLE001 - unexpected failures must still be visible
        ended = utc_now()
        duration = (datetime.now(timezone.utc) - t0).total_seconds() * 1000
        emit_stage(
            stage,
            "failed",
            started_at=started,
            ended_at=ended,
            duration_ms=duration,
            metadata=live,
            error_code="pipeline_stage_failed",
            error=str(exc),
        )
        raise
    else:
        ended = utc_now()
        duration = (datetime.now(timezone.utc) - t0).total_seconds() * 1000
        emit_stage(
            stage,
            "completed",
            started_at=started,
            ended_at=ended,
            duration_ms=duration,
            metadata=live,
        )


def skip_stage(stage: str, reason: str, metadata: dict[str, Any] | None = None) -> None:
    now = utc_now()
    meta = dict(metadata or {})
    meta["reason"] = reason
    emit_stage(stage, "skipped", started_at=now, ended_at=now, duration_ms=0.0, metadata=meta)
