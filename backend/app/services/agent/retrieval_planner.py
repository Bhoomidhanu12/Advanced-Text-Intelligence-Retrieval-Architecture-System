"""Decide next retrieval action under orchestrator budgets (M10)."""

from __future__ import annotations

from dataclasses import dataclass

from app.services.agent.gap_analyzer import RetrievalGap


@dataclass
class PlannedAction:
    action_type: str
    query: str
    target_subquestion_id: str | None
    candidate_top_k: int
    evidence_top_k: int
    reason: str


def plan_next_action(
    gaps: list[RetrievalGap],
    *,
    base_candidate_top_k: int,
    base_evidence_top_k: int,
    seen_queries: set[str],
    remaining_actions: int,
) -> PlannedAction | None:
    if remaining_actions <= 0 or not gaps:
        return None

    for gap in gaps:
        key = gap.query.strip().casefold()
        if key in seen_queries and not gap.expand_candidates:
            continue
        cand = base_candidate_top_k
        evid = base_evidence_top_k
        action_type = "retrieve_subquestion"
        if gap.expand_candidates:
            cand = min(base_candidate_top_k * 2, 100)
            evid = min(base_evidence_top_k + 2, 20)
            action_type = "expand_candidates"
        if gap.seek_contradiction:
            action_type = "seek_contradiction"
        if key in seen_queries and gap.expand_candidates:
            # Allow one expand pass with different top_k
            action_type = "expand_candidates"
        return PlannedAction(
            action_type=action_type,
            query=gap.query,
            target_subquestion_id=gap.subquestion_id,
            candidate_top_k=cand,
            evidence_top_k=evid,
            reason=gap.reason,
        )
    return None
