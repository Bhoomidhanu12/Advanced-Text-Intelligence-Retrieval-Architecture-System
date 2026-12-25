"""QA / citation / abstention metric helpers."""

from __future__ import annotations

from typing import Iterable, Sequence


def citation_validity_rate(
    *,
    predicted_citation_ids: Sequence[str],
    valid_citation_ids: set[str],
) -> float:
    """Fraction of predicted citation IDs that exist in the valid M8 set."""
    if not predicted_citation_ids:
        return 1.0  # vacuously valid when abstaining with no cites
    ok = sum(1 for c in predicted_citation_ids if c in valid_citation_ids)
    return ok / len(predicted_citation_ids)


def citation_coverage(
    *,
    claims_with_citations: int,
    total_claims: int,
) -> float:
    if total_claims <= 0:
        return 0.0
    return claims_with_citations / total_claims


def abstention_precision_recall(
    *,
    gold_should_abstain: Sequence[bool],
    predicted_abstain: Sequence[bool],
) -> dict[str, float]:
    """Abstention = system refuses to answer (insufficient / conflict / limit)."""
    if len(gold_should_abstain) != len(predicted_abstain):
        raise ValueError("Length mismatch")
    tp = fp = fn = tn = 0
    for g, p in zip(gold_should_abstain, predicted_abstain, strict=True):
        if g and p:
            tp += 1
        elif not g and p:
            fp += 1
        elif g and not p:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "precision": precision,
        "recall": recall,
        "tp": float(tp),
        "fp": float(fp),
        "fn": float(fn),
        "tn": float(tn),
    }


def claim_verification_precision_recall(
    *,
    gold_supported_claim_ids: set[str],
    predicted_supported_claim_ids: Iterable[str],
) -> dict[str, float]:
    pred = set(predicted_supported_claim_ids)
    if not pred and not gold_supported_claim_ids:
        return {"precision": 1.0, "recall": 1.0}
    tp = len(pred & gold_supported_claim_ids)
    precision = tp / len(pred) if pred else 0.0
    recall = tp / len(gold_supported_claim_ids) if gold_supported_claim_ids else 0.0
    return {"precision": precision, "recall": recall}
