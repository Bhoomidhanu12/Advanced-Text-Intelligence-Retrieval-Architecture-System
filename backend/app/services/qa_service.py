"""Grounded QA orchestration (M9)."""

from __future__ import annotations

import logging
import re
import time
from contextlib import nullcontext

from app.config import Settings
from app.errors import AppError
from app.models.evidence import CitationRecord, EvidenceExtractRequest, EvidenceRecord, EvidenceValidationStatus
from app.models.qa import AnswerStatus, QAAnswerRequest, QAAnswerResponse
from app.services.backend_status import info_from_llm
from app.services.document_scope import restrict_to_documents
from app.services.evidence_service import EvidenceService
from app.services.llm import LLMGenerator, get_llm_generator
from app.services.answer_compose import (
    assess_claims,
    compose_answer,
    SHOWN,
    part_coverage,
    question_parts_of,
)
from app.services.claim_support import assess_claim
from app.services.formula_check import LayoutReader
from app.services.answer_generation import Outcome, Unit, run_unit
from app.services.qa_prompt import prompt_excerpts, truncate_evidence_for_prompt
from app.services.pipeline_events import accumulate_stages, emit_stage, skip_stage, stage_span, utc_now
from app.services.qa_validate import enforce_grounding, usable_evidence
from app.services.question_parts import current_question

logger = logging.getLogger(__name__)

# Passages retrieved per part; the second is tried only if the first gives nothing.
PASSAGES_PER_PART = 2
_REFERS_BACK = re.compile(r"\b(it|its|they|them|their)\b", re.I)
# "how it differs from X" names what to look for; prepending the topic buries X.
_COMPARES = re.compile(r"\b(?:differs?\s+from|compares?\s+(?:to|with))\s+\w+", re.I)


class GroundedQAService:
    def __init__(
        self,
        settings: Settings,
        evidence_service: EvidenceService,
        llm: LLMGenerator | None = None,
    ) -> None:
        self.settings = settings
        self.evidence_service = evidence_service
        self._llm = llm

    @property
    def llm(self) -> LLMGenerator:
        if self._llm is None:
            self._llm = get_llm_generator(self.settings)
        return self._llm

    def answer(self, request: QAAnswerRequest) -> QAAnswerResponse:
        t0 = time.perf_counter()
        warnings: list[str] = []

        if not self.settings.llm_enabled:
            raise AppError("llm_disabled", "Grounded QA is disabled", status_code=403)

        query = (request.query or "").strip()
        if not query:
            raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)
        if len(query) > self.settings.llm_max_question_chars:
            raise AppError(
                "query_too_long",
                f"Query exceeds llm_max_question_chars={self.settings.llm_max_question_chars}",
                status_code=400,
            )

        settings = self.settings
        parts = question_parts_of(query)
        multi = len(parts) > 1
        asked = current_question(query)
        calls = settings.llm_max_generation_calls
        reasons: dict[int, str] = {}

        # Evidence pipeline (retrieval + validation + citations), once per requested part.
        t_ev = time.perf_counter()
        searches = [(None, query, min(request.evidence_top_k, settings.llm_max_evidence_count))]
        if multi:
            searches = []
            for number, part in enumerate(parts, start=1):
                if number > calls:
                    reasons[number] = f"Not attempted: the limit of {calls} model calls was reached."
                    continue
                borrow = number > 1 and _REFERS_BACK.search(part) and not _COMPARES.search(part)
                text = f"{parts[0]} {part}" if borrow else part
                top_k = min(PASSAGES_PER_PART, settings.llm_max_evidence_count, request.evidence_top_k)
                searches.append((number, text, top_k))

        responses, groups = [], []
        with accumulate_stages() if multi else nullcontext():
            for number, text, top_k in searches:
                response = self.evidence_service.extract(
                    EvidenceExtractRequest(
                        query=text,
                        document_ids=list(request.document_ids or []),
                        retrieval_mode=request.retrieval_mode,
                        candidate_top_k=request.candidate_top_k,
                        evidence_top_k=top_k,
                        bm25_top_k=request.bm25_top_k,
                        dense_top_k=request.dense_top_k,
                        rrf_k=request.rrf_k,
                        section_path_contains=request.section_path_contains,
                    )
                )
                responses.append(response)
                warnings.extend(response.warnings)
                usable = restrict_to_documents(
                    usable_evidence(response.evidence),
                    request.document_ids,
                    stage="answer_generation",
                    warnings=warnings,
                )[: settings.llm_max_evidence_count]
                groups.append((number, usable))
        evidence_ms = (time.perf_counter() - t_ev) * 1000
        evidence_resp = responses[0]
        retrieval_ms = round(sum(r.retrieval_duration_ms for r in responses), 3)

        stored = {e.evidence_id: e for _n, group in groups for e in group}
        scoped_citations = restrict_to_documents(
            [c for r in responses for c in r.citations],
            request.document_ids,
            stage="citation_verification",
            warnings=warnings,
        )
        citations_by_eid = {c.evidence_id: c for c in scoped_citations if not c.stale}

        # Cut each call's passages to the prompt budget. What is left is all a call can cite.
        sent: dict[str, EvidenceRecord] = {}
        given: dict[int, list[EvidenceRecord]] = {}
        layout_reader = LayoutReader(self.evidence_service.store)
        chunked: list[tuple[int | None, list[list[EvidenceRecord]]]] = []
        size = settings.llm_passages_per_call
        for number, group in groups:
            batches = []
            for start in range(0, len(group), size):
                batch, cut = truncate_evidence_for_prompt(group[start : start + size], max_chars=settings.llm_max_evidence_chars)
                warnings.extend(cut)
                if batch:
                    batches.append(batch)
            if batches:
                chunked.append((number, batches))

        if not chunked:
            skip_stage("answer_generation", "no usable evidence", {"llm_invoked": False})
            skip_stage("citation_verification", "no usable evidence")
            return QAAnswerResponse(
                question=query,
                answer="Insufficient evidence to answer the question.",
                status=AnswerStatus.insufficient_evidence,
                claims=[],
                citations=[],
                evidence_ids=[],
                evidence=[],
                coverage=part_coverage(parts, [], [], reasons) if multi else [],
                retrieval_mode=request.retrieval_mode,
                generation_backend=settings.llm_backend,
                generation_model=settings.llm_model_id,
                retrieval_duration_ms=retrieval_ms,
                evidence_duration_ms=round(evidence_ms, 3),
                generation_duration_ms=0.0,
                validation_duration_ms=0.0,
                total_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
                warnings=list(dict.fromkeys(warnings)),
                metadata={"reason": "no_usable_evidence", "llm_invoked": False},
                # LLM was not invoked on this path; do not report one as having run.
                backends=list(evidence_resp.backends),
            )

        def question_for(number: int | None) -> str:
            text = parts[number - 1] if number else asked
            if not _REFERS_BACK.search(text):
                return text
            if number and number > 1:
                return f"{text} (Context: {parts[0]})"
            earlier = query.rpartition("\nCurrent question: ")[0].removeprefix("Prior questions: ")
            return f"{text} (Context, an earlier question: {earlier.split(' | ')[-1]})" if earlier else text

        # Generation: first one call for every part, then second passages for parts still empty.
        t_gen = time.perf_counter()
        outcome = Outcome()
        planned = min(calls, len(chunked) if multi else len(chunked[0][1]))
        try:
            with stage_span("answer_generation", {"usable_evidence_count": len(stored), "llm_invoked": True}) as gen_meta:
                began = utc_now()

                def call(number: int | None, batch: list[EvidenceRecord]) -> int:
                    if len(outcome.records) >= calls:
                        return 0
                    if time.perf_counter() - t_gen > settings.llm_generation_budget_seconds:
                        reasons.setdefault(number or 1, "Not attempted: the generation time budget was reached.")
                        warnings.append("Generation time budget reached; some calls were not made")
                        return 0
                    for record in batch:
                        sent[record.evidence_id] = record
                        if number is not None and record not in given.setdefault(number, []):
                            given[number].append(record)
                    emit_stage("answer_generation", "running", started_at=began, metadata={"llm_invoked": True, "calls_done": len(outcome.records), "calls_planned": max(planned, len(outcome.records) + 1)})
                    added = run_unit(self.llm, Unit(number, question_for(number), batch), outcome)
                    layouts = layout_reader.for_evidence(batch)
                    # Only statements that will be shown count; otherwise the next passage is tried.
                    return sum(
                        assess_claim(c["claim_text"], batch, layouts).status in SHOWN
                        for c in (outcome.claims[-added:] if added else [])
                    )

                if multi:
                    got = {number: call(number, batches[0]) for number, batches in chunked}
                    # Parts the model found nothing for go first, in case the call limit runs out.
                    silent = {r.part for r in outcome.records if r.outcome == "no_answer"}
                    for number, batches in sorted(chunked, key=lambda item: item[0] not in silent):
                        if not got[number] and len(batches) > 1:
                            got[number] = call(number, batches[1])
                else:
                    for batch in chunked[0][1]:
                        call(None, batch)
                gen_meta["model_id"] = self.llm.model_id
                gen_meta["backend"] = self.llm.backend_name
                gen_meta["backend_kind"] = self.llm.kind
                gen_meta["generation_calls"] = len(outcome.records)
                if outcome.all_failed:  # raised inside the span so the stage is reported as failed
                    raise outcome.errors[-1]
        except AppError as exc:
            if not (outcome.all_failed and exc is outcome.errors[-1]):
                raise
        generation_ms = (time.perf_counter() - t_gen) * 1000
        warnings.extend(outcome.warnings)

        excerpts = prompt_excerpts(list(sent.values()), list(stored.values()))
        sent_stored = [stored[e] for e in sent]
        shared = dict(
            question=query,
            prompt_evidence=excerpts,
            generation_records=outcome.records,
            retrieval_mode=request.retrieval_mode,
            generation_backend=self.llm.backend_name,
            generation_model=self.llm.model_id,
            retrieval_duration_ms=retrieval_ms,
            evidence_duration_ms=round(evidence_ms, 3),
            generation_duration_ms=round(generation_ms, 3),
            backends=[*evidence_resp.backends, info_from_llm(self.llm, settings)],
        )
        if outcome.all_failed:
            skip_stage("citation_verification", "generation failed")
            return QAAnswerResponse(
                answer="Generation failed; no answer produced.",
                status=AnswerStatus.generation_error,
                claims=[],
                citations=[],
                evidence_ids=[e.evidence_id for e in sent_stored],
                evidence=sent_stored,
                validation_duration_ms=0.0,
                total_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
                warnings=list(dict.fromkeys(warnings)),
                metadata={"error_code": outcome.errors[-1].code},
                **shared,
            )

        if any(e.validation_status == EvidenceValidationStatus.valid_with_warnings for e in stored.values()):
            warnings.append("One or more evidence records have validation warnings")

        for number in got if multi else []:
            if not got[number]:
                failed = any(r.part == number and r.outcome == "failed" for r in outcome.records)
                reasons.setdefault(number, "Generation failed for this part." if failed else "Passages were retrieved but the model produced no usable statement from them.")

        t_val = time.perf_counter()
        with stage_span("citation_verification") as verify_meta:
            status = (
                AnswerStatus.conflicting_evidence if outcome.conflicting
                else AnswerStatus.answered if outcome.claims
                else AnswerStatus.insufficient_evidence
            )
            status, _unchecked_text, claims, citations, _ids, enforce_warnings = enforce_grounding(
                status=status,
                answer="",
                raw_claims=outcome.claims,
                evidence_ids_used=[],
                usable=list(sent.values()),
                citations_by_evidence=citations_by_eid,
            )
            warnings.extend(enforce_warnings)
            claims, withheld, reversed_pair = assess_claims(claims, sent, citations, layout_reader.for_evidence(sent.values()))
            withheld = [*outcome.withheld, *withheld]
            for item in withheld:
                records = [sent[e] for e in item.evidence_ids if e in sent]
                item.document_ids = sorted({r.document_id for r in records})
                item.physical_page_indices = sorted({p for r in records for p in r.physical_page_indices})
            used_citations = {c for claim in claims for c in claim.citation_ids}
            citations = [c for c in citations if c.citation_id in used_citations]
            evidence_ids = list(dict.fromkeys(e for claim in claims for e in claim.supporting_evidence_ids))
            if reversed_pair:
                status = AnswerStatus.conflicting_evidence
            elif status == AnswerStatus.answered and not claims:
                status = AnswerStatus.insufficient_evidence
                warnings.append("No statement could be kept; abstaining")
            coverage = part_coverage(parts, claims, withheld, reasons, given) if multi else []
            final_answer = compose_answer(query, claims, citations, status, mark=True, coverage=coverage, withheld=withheld)
            quoted = sum(c.support_status.value == "fully_supported" for c in claims)
            partial = len(claims) - quoted
            unverified = sum(w.support_status.value == "unverified" for w in withheld)
            verify_meta.update(
                citation_count=len(citations), evidence_count=len(evidence_ids), answer_status=status.value,
                quoted_claims=quoted, partial_claims=partial, unverified_claims=unverified, withheld_claims=len(withheld),
            )
        validation_ms = (time.perf_counter() - t_val) * 1000

        if partial:
            warnings.append(f"{partial} statement(s) are only partly supported by their source")
        if withheld:
            warnings.append(f"{len(withheld)} statement(s) were withheld from the answer")
        missing = [c.part for c in coverage if c.status in ("no_evidence", "not_answered", "support_not_established") and not any(c.part in [x.part, *x.also_parts] for x in claims)]
        if missing:
            warnings.append("No cited statement for requested part(s): " + ", ".join(map(str, missing)))

        used = [stored[e] for e in evidence_ids]
        return QAAnswerResponse(
            answer=final_answer,
            status=status,
            claims=claims,
            citations=citations,
            evidence_ids=evidence_ids,
            evidence=used if used else sent_stored,
            coverage=coverage,
            withheld_claims=withheld,
            validation_duration_ms=round(validation_ms, 3),
            total_duration_ms=round((time.perf_counter() - t0) * 1000, 3),
            warnings=list(dict.fromkeys(warnings)),
            metadata={
                "evidence_valid_count": sum(r.valid_count for r in responses),
                "evidence_valid_with_warnings_count": sum(r.valid_with_warnings_count for r in responses),
                "evidence_invalid_count": sum(r.invalid_count for r in responses),
                "llm_invoked": True,
                "generation_calls": len(outcome.records),
                "question_parts": parts if multi else [],
                "claim_support_verification": "exact_quotation_only",
                "display_policy": "supported_only_v1",
                "complete": bool(claims) and not withheld and all(c.status == "answered" for c in coverage),
            },
            **shared,
        )


