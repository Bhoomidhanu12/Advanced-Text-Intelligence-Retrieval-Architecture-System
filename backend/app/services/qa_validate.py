"""Post-generation validation: evidence/citation ID enforcement (M9).

Policy (documented):
- Drop claims whose evidence IDs are not all in the usable (valid*) set.
- Rebuild citation_ids from stored M8 CitationRecord objects only.
- Never accept LLM-invented citation display labels.
- ``usable`` must be exactly the records sent to the model.
- If status was answered but no cited claims remain → insufficient_evidence.
- The answer text is written from the accepted claims; model free text is discarded.
- Citation checks only: whether evidence supports a claim is NOT verified.
"""

from __future__ import annotations

from app.models.evidence import CitationRecord, EvidenceRecord, EvidenceValidationStatus
from app.models.qa import AnswerClaim, AnswerStatus, ClaimSupportStatus
from app.services.answer_compose import NO_GROUNDED_ANSWER, compose_answer, uncovered_parts
def usable_evidence(records: list[EvidenceRecord]) -> list[EvidenceRecord]:
    out: list[EvidenceRecord] = []
    for r in records:
        if r.stale or r.validation_status in (
            EvidenceValidationStatus.invalid,
            EvidenceValidationStatus.stale,
        ):
            continue
        if r.validation_status in (
            EvidenceValidationStatus.valid,
            EvidenceValidationStatus.valid_with_warnings,
        ):
            out.append(r)
    return out


def enforce_grounding(
    *,
    status: AnswerStatus,
    answer: str,
    raw_claims: list[dict],
    evidence_ids_used: list[str],
    usable: list[EvidenceRecord],
    citations_by_evidence: dict[str, CitationRecord],
    question: str = "",
) -> tuple[AnswerStatus, str, list[AnswerClaim], list[CitationRecord], list[str], list[str]]:
    """Return status, answer, claims, citations, evidence_ids, warnings.

    ``answer`` (the model's free text) is accepted for compatibility and never returned.
    """
    warnings: list[str] = []
    usable_ids = {e.evidence_id for e in usable}

    # Filter evidence_ids_used
    kept_eids: list[str] = []
    for eid in evidence_ids_used:
        if eid in usable_ids:
            if eid not in kept_eids:
                kept_eids.append(eid)
        else:
            warnings.append(f"Rejected unknown/invalid evidence_id: {eid}")

    claims: list[AnswerClaim] = []
    for i, raw in enumerate(raw_claims or []):
        claim_text = str(raw.get("claim_text") or "").strip()
        if not claim_text:
            warnings.append(f"Dropped empty claim at index {i}")
            continue
        support = [
            eid
            for eid in (raw.get("supporting_evidence_ids") or [])
            if isinstance(eid, str)
        ]
        valid_support = [eid for eid in support if eid in usable_ids]
        for eid in support:
            if eid not in usable_ids:
                warnings.append(f"Rejected claim evidence_id: {eid}")

        if not valid_support:
            warnings.append("Removed a claim that cited no supplied evidence")
            continue

        cit_ids: list[str] = []
        for eid in valid_support:
            cit = citations_by_evidence.get(eid)
            if cit is None or cit.stale:
                warnings.append(f"No M8 citation record for evidence {eid}")
                continue
            cit_ids.append(cit.citation_id)
            if eid not in kept_eids:
                kept_eids.append(eid)

        if not cit_ids:
            warnings.append("Removed a claim without verified citations")
            continue

        claims.append(
            AnswerClaim(
                claim_id=str(raw.get("claim_id") or f"c{len(claims)+1}"),
                claim_text=claim_text,
                supporting_evidence_ids=valid_support,
                citation_ids=list(dict.fromkeys(cit_ids)),
                support_status=ClaimSupportStatus.unverified,
                part=_part_number(raw.get("part")),
            )
        )

    # Assemble citations from M8 only
    final_citations: list[CitationRecord] = []
    for eid in kept_eids:
        cit = citations_by_evidence.get(eid)
        if cit and not cit.stale:
            final_citations.append(cit)
        else:
            warnings.append(f"Missing citation record for evidence {eid}")

    final_status = status
    if final_status == AnswerStatus.answered and not claims:
        final_status = AnswerStatus.insufficient_evidence
        warnings.append("No claim cited evidence sent to the model; abstaining")
        final_answer = NO_GROUNDED_ANSWER
    else:
        final_answer = compose_answer(question, claims, final_citations, final_status)

    if claims:
        missing = uncovered_parts(question, claims)
        if missing is None:
            warnings.append("The model did not say which requested parts its statements address")
        elif missing:
            warnings.append(
                "No cited statement for requested part(s): " + ", ".join(map(str, missing))
            )

    return final_status, final_answer, claims, final_citations, kept_eids, warnings


def _part_number(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None
