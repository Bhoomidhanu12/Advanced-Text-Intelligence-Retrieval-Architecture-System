"""Baseline evaluation stubs for Track A.

Without official SearchTome assets, baselines are marked unavailable —
never invent scores.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class BaselineResult:
    name: str
    status: str  # ran | unavailable | blocked
    reason: str
    metrics: dict[str, Any] | None = None


PAPER_REFERENCE_RECALL_AT_1 = {
    "stair": 0.826,
    "dsi": 0.769,
    "bm25": 0.595,
    "dpr": 0.687,
    "mistral_ootb": 0.138,
}


def evaluate_bm25_searchtome() -> BaselineResult:
    return BaselineResult(
        name="BM25",
        status="blocked",
        reason="Official SearchTome leaf corpus absent; Elasticsearch baseline not run",
    )


def evaluate_dpr_searchtome() -> BaselineResult:
    return BaselineResult(
        name="DPR",
        status="blocked",
        reason="Official SearchTome + NV-Embed-v2 protocol assets absent",
    )


def evaluate_mistral_ootb() -> BaselineResult:
    return BaselineResult(
        name="Mistral-OOTB",
        status="blocked",
        reason="No held-out SearchTome test split; refusing OOTB eval that would invent metrics",
    )


def evaluate_dsi() -> BaselineResult:
    return BaselineResult(
        name="DSI",
        status="blocked",
        reason="Requires same official training/test assets as STAIR",
    )


def evaluate_stair() -> BaselineResult:
    return BaselineResult(
        name="STAIR",
        status="blocked",
        reason="Official SearchTome absent; LoRA training refused",
    )


def all_baselines() -> list[BaselineResult]:
    return [
        evaluate_bm25_searchtome(),
        evaluate_dpr_searchtome(),
        evaluate_mistral_ootb(),
        evaluate_dsi(),
        evaluate_stair(),
    ]
