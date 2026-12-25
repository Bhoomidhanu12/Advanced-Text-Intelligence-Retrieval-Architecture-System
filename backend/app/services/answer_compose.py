"""Assess accepted claims, work out what each requested part got, and write the answer.

The model's free text is never shown. Statements come from generation calls whose
passages the server recorded; ``claim_support`` decides what may be called supported.
Only fully or partly supported statements reach the answer; the rest are withheld.
"""

from __future__ import annotations

from app.models.evidence import CitationRecord, EvidenceRecord
from app.models.qa import (
    AnswerClaim,
    AnswerStatus,
    ClaimSupportStatus,
    EvidenceRef,
    PartCoverage,
    WithheldClaim,
)
from app.services.claim_support import assess_claim, normalize, quotes
from app.services.formula_check import PageLayout
from app.services.question_parts import current_question, identify_subquestions

NO_GROUNDED_ANSWER = "Unable to produce a grounded answer: no statement cited evidence that was sent to the model."
NO_STATEMENT_FOR_PART = "No statement for this part could be verified against the source."
SHOWN = (ClaimSupportStatus.fully_supported, ClaimSupportStatus.partially_supported)
_LEAD = {
    AnswerStatus.insufficient_evidence: "The supplied evidence was judged insufficient for a full answer.",
    AnswerStatus.conflicting_evidence: "The sources conflict.",
}
_EMPTY = {
    AnswerStatus.insufficient_evidence: "Insufficient evidence to answer the question.",
    AnswerStatus.conflicting_evidence: "Conflicting evidence was reported but no cited statement was produced.",
}
_REASONS = {
    "support_not_established": "Statements were produced but none could be verified against the source.",
    "no_evidence": "No evidence was found for this part.",
}


def question_parts_of(question: str) -> list[str]:
    return identify_subquestions(current_question(question))


def parts_of_claim(claim: AnswerClaim) -> list[int]:
    return [n for n in [claim.part, *claim.also_parts] if n is not None]


def uncovered_parts(question: str, claims: list[AnswerClaim]) -> list[int] | None:
    """Part numbers with no claim; ``None`` when no claim is mapped to any part."""
    parts = question_parts_of(question)
    if len(parts) < 2:
        return []
    assigned = {n for c in claims for n in parts_of_claim(c) if 1 <= n <= len(parts)}
    if claims and not assigned:
        return None
    return [n for n in range(1, len(parts) + 1) if n not in assigned]


def assess_claims(
    claims: list[AnswerClaim],
    sent: dict[str, EvidenceRecord],
    citations: list[CitationRecord],
    layouts: dict[str, PageLayout | None] | None = None,
) -> tuple[list[AnswerClaim], list[WithheldClaim], bool]:
    """Set support status and source passages. ``sent`` holds the excerpts the model received.

    Returns (claims to show, claims withheld, whether two quoted statements reverse each other).
    Only fully and partly supported claims are returned to be shown. Repeats are merged.
    """
    shown: dict[str, AnswerClaim] = {}
    withheld: list[WithheldClaim] = []
    citation_of = {c.evidence_id: c.citation_id for c in citations}
    for claim in claims:
        supplied = [sent[e] for e in claim.supporting_evidence_ids if e in sent]
        result = assess_claim(claim.claim_text, supplied, layouts)
        ids = list(result.evidence_ids) or [e.evidence_id for e in supplied]
        if result.status not in SHOWN:
            withheld.append(WithheldClaim(claim_text=claim.claim_text, part=claim.part, reason=result.limitation or result.status.value, support_status=result.status, evidence_ids=ids))
            continue
        key = normalize(claim.claim_text).casefold().rstrip(".")
        known = shown.get(key)
        if known:
            known.supporting_evidence_ids = list(dict.fromkeys([*known.supporting_evidence_ids, *ids]))
            if claim.part is not None and claim.part not in parts_of_claim(known):
                known.also_parts.append(claim.part)
            continue
        claim.support_status, claim.limitation, claim.supporting_evidence_ids = result.status, result.limitation, ids
        claim.supported_text, claim.unsupported_text = result.supported_text, result.unsupported_text
        claim.verification = (
            "Word-for-word sentence of the cited passage"
            if result.status == ClaimSupportStatus.fully_supported
            else "Only the quoted part was found in the cited passage"
        )
        shown[key] = claim

    out = list(shown.values())
    for claim in out:
        claim.citation_ids = [citation_of[e] for e in claim.supporting_evidence_ids if e in citation_of]
        claim.evidence_refs = [
            EvidenceRef(
                evidence_id=r.evidence_id, document_id=r.document_id, chunk_id=r.chunk_id,
                physical_page_indices=list(r.physical_page_indices), page_labels=list(r.page_labels),
                text_hash=r.text_hash, text=r.source_text,
            )
            for r in (sent[e] for e in claim.supporting_evidence_ids)
        ]
    conflicting = any(
        a.support_status == b.support_status == ClaimSupportStatus.fully_supported
        and not quotes(a.claim_text, b.claim_text + ".")
        and assess_claim(a.claim_text, [_as_passage(b)]).status == ClaimSupportStatus.contradicted
        for a in out for b in out if a is not b
    )
    return out, withheld, conflicting


def _as_passage(claim: AnswerClaim) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=claim.claim_id, document_id="", chunk_id="", source_text=claim.claim_text.rstrip(".") + ".",
        text_hash="", extraction_mode="chunk", validation_status="valid",
    )


def part_coverage(
    parts: list[str],
    claims: list[AnswerClaim],
    withheld: list[WithheldClaim],
    reasons: dict[int, str],
    evidence: dict[int, list[EvidenceRecord]] | None = None,
) -> list[PartCoverage]:
    """``reasons`` explains, per part number, why the service got nothing for it.

    ``answered`` means every statement produced for the part was quoted from the
    source. It does not establish that the part is answered completely.
    """
    out = []
    for number, text in enumerate(parts, start=1):
        states = {c.support_status for c in claims if number in parts_of_claim(c)}
        lost = sum(w.part == number for w in withheld)
        if not states:
            if lost:
                status, reason = "support_not_established", _REASONS["support_not_established"]
            else:
                status = "not_answered" if number in reasons else "no_evidence"
                reason = reasons.get(number, _REASONS["no_evidence"])
        elif states == {ClaimSupportStatus.fully_supported} and not lost:
            status, reason = "answered", None
        else:
            status = "partially_answered"
            reason = f"{lost} statement(s) for this part could not be verified." if lost else "Some statements are only partly supported."
        given = (evidence or {}).get(number, [])
        out.append(PartCoverage(
            part=number, text=text, status=status, reason=reason,
            evidence_ids=[e.evidence_id for e in given],
            physical_page_indices=sorted({p for e in given for p in e.physical_page_indices}),
        ))
    return out


def pages_note(page_indices: list[int]) -> str:
    """Physical PDF pages (1-based) a reader can check."""
    if not page_indices:
        return ""
    return "Passages to check: PDF page " + ", ".join(str(p + 1) for p in sorted(set(page_indices))) + "."


def compose_answer(
    question: str,
    claims: list[AnswerClaim],
    citations: list[CitationRecord],
    status: AnswerStatus,
    *,
    mark: bool = False,
    coverage: list[PartCoverage] | None = None,
    withheld: list[WithheldClaim] | None = None,
) -> str:
    """``mark`` qualifies statements that are only partly supported."""
    parts = question_parts_of(question)
    if not claims and not (coverage and len(parts) > 1):
        if not withheld:
            return _EMPTY.get(status, NO_GROUNDED_ANSWER)
        note = pages_note([p for w in withheld for p in w.physical_page_indices])
        return (
            f"{_EMPTY.get(status, _EMPTY[AnswerStatus.insufficient_evidence])} {len(withheld)} generated statement(s) "
            f"could not be verified against the source and are not shown. {note}"
        ).rstrip()
    numbers = {c.citation_id: i for i, c in enumerate(citations, start=1)}

    def line(claim: AnswerClaim) -> str:
        marks = "".join(f"[{numbers[c]}]" for c in claim.citation_ids if c in numbers)
        if mark and claim.support_status == ClaimSupportStatus.partially_supported and claim.supported_text:
            return f"- {claim.supported_text} {marks}".rstrip() + f"\n  Not confirmed by the source: {claim.unsupported_text}"
        return f"- {claim.claim_text} {marks}".rstrip()

    blocks = [_LEAD[status]] if status in _LEAD and claims else []
    missing = uncovered_parts(question, claims)
    if len(parts) < 2:
        blocks.append("\n".join(line(c) for c in claims))
    elif missing is None:
        blocks.append("\n".join(line(c) for c in claims))
        blocks.append(f"These statements are not mapped to the {len(parts)} requested parts, so some may be unanswered.")
    else:
        why = {c.part: c.reason for c in coverage or [] if c.reason}
        where = {c.part: pages_note(c.physical_page_indices) for c in coverage or []}
        for number, part in enumerate(parts, start=1):
            own = [line(c) for c in claims if c.part == number]
            repeated = [f"- See also: {c.claim_text}" for c in claims if number in c.also_parts and c.part != number]
            body = "\n".join([*own, *repeated])
            if not body:
                body = " ".join(filter(None, [NO_STATEMENT_FOR_PART, why.get(number), where.get(number)]))
            blocks.append(f"{number}. {part}\n{body}")
        other = [line(c) for c in claims if c.part is None or not 1 <= c.part <= len(parts)]
        if other:
            blocks.append("Other cited statements\n" + "\n".join(other))
    return "\n\n".join(blocks)
