"""Identify missing information for targeted retrieval (M10)."""

from __future__ import annotations

from dataclasses import dataclass

from app.models.agent import (
    SufficiencyAssessment,
    SufficiencyLevel,
    Subquestion,
    SubquestionStatus,
)


@dataclass
class RetrievalGap:
    subquestion_id: str
    query: str
    reason: str
    expand_candidates: bool = False
    seek_contradiction: bool = False


def identify_gaps(
    subquestions: list[Subquestion],
    assessments: list[SufficiencyAssessment],
    *,
    seek_contradiction_on_conflict: bool = True,
) -> list[RetrievalGap]:
    by_sq = {a.subquestion_id: a for a in assessments if a.subquestion_id}
    gaps: list[RetrievalGap] = []

    for sq in subquestions:
        if sq.status == SubquestionStatus.complete:
            continue
        a = by_sq.get(sq.subquestion_id)
        if a is None:
            gaps.append(
                RetrievalGap(
                    subquestion_id=sq.subquestion_id,
                    query=sq.text,
                    reason="No sufficiency assessment yet",
                )
            )
            continue
        if a.level == SufficiencyLevel.sufficient:
            continue
        if a.level == SufficiencyLevel.conflicting and seek_contradiction_on_conflict:
            gaps.append(
                RetrievalGap(
                    subquestion_id=sq.subquestion_id,
                    query=sq.text + " conflict_marker",
                    reason="Conflicting evidence — search for clarifying passages",
                    seek_contradiction=True,
                )
            )
            continue
        if a.level in (
            SufficiencyLevel.insufficient,
            SufficiencyLevel.partially_sufficient,
        ):
            extra = " ".join(a.missing_aspects[:4])
            q = f"{sq.text} {extra}".strip() if extra else sq.text
            gaps.append(
                RetrievalGap(
                    subquestion_id=sq.subquestion_id,
                    query=q,
                    reason=f"Sufficiency={a.level.value}: {a.explanation}",
                    expand_candidates=a.level == SufficiencyLevel.partially_sufficient,
                )
            )
    return gaps
