"""Evidence sufficiency assessment (M10).

Scores and ranks are not treated as sufficiency. Assessment uses validated M8
records, lexical coverage of subquestion tokens, and explicit conflict markers.
"""

from __future__ import annotations

import re

from app.models.agent import SufficiencyAssessment, SufficiencyLevel
from app.models.evidence import EvidenceRecord, EvidenceValidationStatus
from app.services.qa_validate import usable_evidence

_TOKEN = re.compile(r"[a-z0-9]{3,}", re.I)
_CONFLICT_A = "conflict_marker_a"
_CONFLICT_B = "conflict_marker_b"


def assess_subquestion_sufficiency(
    *,
    subquestion_id: str,
    subquestion_text: str,
    evidence: list[EvidenceRecord],
    min_overlap: float = 0.2,
) -> SufficiencyAssessment:
    usable = usable_evidence(evidence)
    eids = [e.evidence_id for e in usable]

    if _has_conflict(usable):
        return SufficiencyAssessment(
            subquestion_id=subquestion_id,
            level=SufficiencyLevel.conflicting,
            evidence_ids=eids,
            explanation="Validated evidence contains explicit contradictory markers",
            missing_aspects=[],
        )

    if not usable:
        return SufficiencyAssessment(
            subquestion_id=subquestion_id,
            level=SufficiencyLevel.insufficient,
            evidence_ids=[],
            explanation="No validated M8 evidence available for this subquestion",
            missing_aspects=[subquestion_text],
        )

    q_tokens = _tokens(subquestion_text)
    if not q_tokens:
        return SufficiencyAssessment(
            subquestion_id=subquestion_id,
            level=SufficiencyLevel.partially_sufficient,
            evidence_ids=eids,
            explanation="Subquestion has no informative tokens; treating as partial",
            missing_aspects=[],
        )

    covered = 0
    for tok in q_tokens:
        if any(tok in e.source_text.casefold() for e in usable):
            covered += 1
    ratio = covered / len(q_tokens)
    missing = [t for t in q_tokens if not any(t in e.source_text.casefold() for e in usable)]

    if ratio >= max(min_overlap, 0.45):
        level = SufficiencyLevel.sufficient
        expl = f"Token coverage {ratio:.2f} across {len(usable)} validated records"
    elif ratio >= min_overlap:
        level = SufficiencyLevel.partially_sufficient
        expl = f"Partial token coverage {ratio:.2f}; some aspects missing"
    else:
        level = SufficiencyLevel.insufficient
        expl = f"Low token coverage {ratio:.2f}; retrieval scores ignored"

    return SufficiencyAssessment(
        subquestion_id=subquestion_id,
        level=level,
        evidence_ids=eids,
        explanation=expl,
        missing_aspects=missing[:8],
    )


def assess_overall(
    assessments: list[SufficiencyAssessment],
) -> SufficiencyLevel:
    if not assessments:
        return SufficiencyLevel.insufficient
    if any(a.level == SufficiencyLevel.conflicting for a in assessments):
        return SufficiencyLevel.conflicting
    if all(a.level == SufficiencyLevel.sufficient for a in assessments):
        return SufficiencyLevel.sufficient
    if all(a.level == SufficiencyLevel.insufficient for a in assessments):
        return SufficiencyLevel.insufficient
    return SufficiencyLevel.partially_sufficient


def _has_conflict(evidence: list[EvidenceRecord]) -> bool:
    texts = [e.source_text.casefold() for e in evidence]
    return any(_CONFLICT_A in t for t in texts) and any(_CONFLICT_B in t for t in texts)


def _tokens(text: str) -> list[str]:
    stop = {
        "the",
        "and",
        "for",
        "what",
        "how",
        "does",
        "with",
        "from",
        "that",
        "this",
        "are",
        "was",
        "were",
        "which",
        "when",
        "where",
        "who",
        "why",
        "into",
        "across",
        "compare",
        "explain",
    }
    return [t.casefold() for t in _TOKEN.findall(text) if t.casefold() not in stop]


def is_validated_m8(record: EvidenceRecord) -> bool:
    if record.stale:
        return False
    return record.validation_status in (
        EvidenceValidationStatus.valid,
        EvidenceValidationStatus.valid_with_warnings,
    )
