"""STAIR SearchTome-style ranking metrics (binary relevance on leaf id)."""

from __future__ import annotations

import math
from typing import Sequence


def recall_at_k(gold_id: str, ranked_ids: Sequence[str], k: int) -> float:
    if k <= 0 or not gold_id:
        return 0.0
    return 1.0 if gold_id in list(ranked_ids)[:k] else 0.0


def ndcg_at_k(gold_id: str, ranked_ids: Sequence[str], k: int) -> float:
    if k <= 0 or not gold_id:
        return 0.0
    for i, rid in enumerate(list(ranked_ids)[:k], start=1):
        if rid == gold_id:
            return 1.0 / math.log2(i + 1)
    return 0.0


def invalid_title_rate(valid_flags: Sequence[bool]) -> float:
    if not valid_flags:
        return 0.0
    return sum(1 for v in valid_flags if not v) / len(valid_flags)


def structural_validity_rate(valid_flags: Sequence[bool]) -> float:
    if not valid_flags:
        return 0.0
    return sum(1 for v in valid_flags if v) / len(valid_flags)


def macro_mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0
