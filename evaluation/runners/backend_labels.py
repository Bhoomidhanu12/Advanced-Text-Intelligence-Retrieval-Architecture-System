"""Backend labelling for evaluation runs, derived from live runtime state.

Labels come from the effective backend *instances* (``app.services.backend_status``),
never from environment-variable names. A configured-real backend that could not
load is ``unavailable`` and its arms are *blocked*, not silently mocked.

Result placement rules:
- ``benchmark`` : every component the arm needs is real (and the arm ran)
- ``diagnostic``: at least one required component is mock -> non-production, never
                  quality evidence, kept out of the benchmark summary
- ``blocked``   : a required component is unavailable (or the arm errored)
"""

from __future__ import annotations

from typing import Any, Iterable

# Components each Track B arm depends on (BM25 is a lexical algorithm, no model).
ARM_REQUIRES: dict[str, tuple[str, ...]] = {
    "bm25": (),
    "dense": ("embedding",),
    "hybrid": ("embedding",),
    "hybrid_rerank": ("embedding", "reranker"),
}
_SHORT = {"embedding": "st", "reranker": "ce", "llm": "hf"}
_NAME = {"embedding": "dense", "reranker": "rerank", "llm": "llm"}


def component_label(info: Any) -> str:
    """'mock' | 'unavailable' | 'st:<model>@<rev|unpinned>' (rev from the instance)."""
    if info.kind == "mock":
        return "mock"
    if info.kind == "unavailable":
        return "unavailable"
    rev = info.model_revision or "unpinned"
    return f"{_SHORT[info.component]}:{info.model_id}@{rev}"


def backend_mode(infos: Iterable[Any], components: tuple[str, ...] = ("embedding", "reranker")) -> str:
    by = {i.component: i for i in infos}
    parts = ["bm25=real"]
    for c in components:
        parts.append(f"{_NAME[c]}={component_label(by[c])}" if c in by else f"{_NAME[c]}=unknown")
    return ";".join(parts)


def classify_arm(arm: str, infos: Iterable[Any], *, ran_ok: bool = True) -> dict[str, Any]:
    """Placement + labels for one arm from effective backend kinds."""
    by = {i.component: i for i in infos}
    required = ARM_REQUIRES[arm]
    kinds = {c: (by[c].kind if c in by else "unavailable") for c in required}
    if any(k == "unavailable" for k in kinds.values()) or not ran_ok:
        placement = "blocked"
    elif any(k == "mock" for k in kinds.values()):
        placement = "diagnostic"
    else:
        placement = "benchmark"
    label = ";".join(
        ["bm25=real", *[f"{_NAME[c]}={component_label(by[c])}" for c in required if c in by]]
    )
    return {
        "arm": arm,
        "placement": placement,
        "required_components": list(required),
        "component_kinds": kinds,
        "backend_label": label,
        "model_ids": {c: by[c].model_id for c in required if c in by},
        "note": (
            "mock, non-production: not evidence of model quality"
            if placement == "diagnostic"
            else None
        ),
    }


def split_summary(
    summary: dict[str, dict],
    arm_info: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict], dict[str, dict], dict[str, Any]]:
    """(benchmark_summary, diagnostic_summary, blocked) -- mock arms never in benchmark."""
    bench: dict[str, dict] = {}
    diag: dict[str, dict] = {}
    blocked: dict[str, Any] = {}
    for arm, stats in summary.items():
        info = arm_info[arm]
        if info["placement"] == "benchmark":
            bench[arm] = stats
        elif info["placement"] == "diagnostic":
            diag[arm] = stats
        else:
            blocked[arm] = {"reason": info.get("blocked_reason"), **info}
    return bench, diag, blocked
