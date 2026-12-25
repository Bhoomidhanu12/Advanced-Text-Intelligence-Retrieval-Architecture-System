"""IR metrics for labelled evaluation fixtures (M6+) and M11.

Binary relevance definitions shared with evaluation/metrics/ir.py.
"""

from __future__ import annotations

import math
import random
from typing import Sequence


def recall_at_k(relevant: set[str], ranked: list[str], k: int) -> float:
    if k <= 0 or not relevant:
        return 0.0
    top = ranked[:k]
    hit = sum(1 for c in top if c in relevant)
    return hit / len(relevant)


def precision_at_k(relevant: set[str], ranked: list[str], k: int) -> float:
    if k <= 0:
        return 0.0
    hit = sum(1 for c in ranked[:k] if c in relevant)
    return hit / k


def mrr_at_k(relevant: set[str], ranked: list[str], k: int) -> float:
    if not relevant:
        return 0.0
    for i, cid in enumerate(ranked[:k], start=1):
        if cid in relevant:
            return 1.0 / i
    return 0.0


def ndcg_at_k(relevant: set[str], ranked: list[str], k: int) -> float:
    """Binary relevance nDCG@k."""
    if not relevant or k <= 0:
        return 0.0
    dcg = 0.0
    for i, cid in enumerate(ranked[:k], start=1):
        rel = 1.0 if cid in relevant else 0.0
        if rel:
            dcg += rel / math.log2(i + 1)
    ideal_hits = min(len(relevant), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    if idcg == 0:
        return 0.0
    return dcg / idcg


def aggregate_mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def bootstrap_ci_mean(
    values: Sequence[float],
    *,
    n_boot: int = 1000,
    alpha: float = 0.05,
    seed: int = 42,
) -> tuple[float, float, float]:
    if not values:
        return 0.0, 0.0, 0.0
    mean = aggregate_mean(values)
    if len(values) < 2:
        return mean, mean, mean
    rng = random.Random(seed)
    n = len(values)
    samples = [
        aggregate_mean([values[rng.randrange(n)] for _ in range(n)]) for _ in range(n_boot)
    ]
    samples.sort()
    lo = samples[int((alpha / 2) * n_boot)]
    hi = samples[int((1 - alpha / 2) * n_boot) - 1]
    return mean, lo, hi
