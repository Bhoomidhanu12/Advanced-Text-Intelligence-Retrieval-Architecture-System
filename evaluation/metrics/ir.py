"""Information retrieval ranking metrics.

Definitions (binary relevance):
- Recall@K = |relevant ∩ topK| / |relevant| ; 0 if relevant empty
- Precision@K = |relevant ∩ topK| / K ; 0 if K==0
- MRR@K = 1/rank of first relevant in topK ; 0 if none
- nDCG@K = DCG@K / IDCG@K with gain 1 for relevant

Unanswerable queries (empty relevant): per-query Recall/MRR/nDCG are 0;
callers should exclude them from answerable-only aggregates when appropriate.
"""

from __future__ import annotations

import math
import random
from typing import Sequence


def recall_at_k(relevant: set[str], ranked: list[str], k: int) -> float:
    if k <= 0 or not relevant:
        return 0.0
    hit = sum(1 for c in ranked[:k] if c in relevant)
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
    if not relevant or k <= 0:
        return 0.0
    dcg = 0.0
    for i, cid in enumerate(ranked[:k], start=1):
        if cid in relevant:
            dcg += 1.0 / math.log2(i + 1)
    ideal_hits = min(len(relevant), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    return 0.0 if idcg == 0 else dcg / idcg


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
    """Return (mean, ci_low, ci_high). Small-n warning: treat as descriptive only."""
    if not values:
        return 0.0, 0.0, 0.0
    mean = aggregate_mean(values)
    if len(values) < 2:
        return mean, mean, mean
    rng = random.Random(seed)
    n = len(values)
    samples: list[float] = []
    for _ in range(n_boot):
        draw = [values[rng.randrange(n)] for _ in range(n)]
        samples.append(aggregate_mean(draw))
    samples.sort()
    lo = samples[int((alpha / 2) * n_boot)]
    hi = samples[int((1 - alpha / 2) * n_boot) - 1]
    return mean, lo, hi
