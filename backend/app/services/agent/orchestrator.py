"""Centralized bounded agentic orchestrator (M10).

Owns all decisions and budgets. Components advise; they do not communicate
peer-to-peer without the orchestrator.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from app.config import Settings
from app.errors import AppError
from app.models.agent import (
    AgentExecutionTrace,
    AgentIterationRecord,
    AgenticFinalStatus,
    AgenticQARequest,
    AgenticQAResponse,
    ClaimVerificationRecord,
    RetrievalActionRecord,
    SubquestionStatus,
    SufficiencyLevel,
    VerificationOutcome,
)
from app.models.evidence import CitationRecord, EvidenceExtractRequest, EvidenceRecord
from app.models.qa import AnswerClaim, AnswerStatus
from app.services.agent.claim_verifier import ClaimVerifier
from app.services.agent.evidence_assessor import assess_overall, assess_subquestion_sufficiency
from app.services.agent.gap_analyzer import identify_gaps
from app.services.agent.ids import new_action_id, new_execution_id
from app.services.agent.query_decomposer import decompose_question, validate_decomposition
from app.services.agent.retrieval_planner import plan_next_action
from app.services.agent.trace_store import AgentTraceStore
from app.services.backend_status import info_from_llm, llm_status, run_tracked
from app.services.evidence_service import EvidenceService
from app.services.qa_service import GroundedQAService
from app.services.answer_compose import assess_claims, compose_answer
from app.services.answer_generation import Unit, run_units
from app.services.formula_check import LayoutReader
from app.services.qa_prompt import prompt_excerpts
from app.services.qa_validate import enforce_grounding, usable_evidence

logger = logging.getLogger(__name__)


def _is_backend_failure(exc: AppError) -> bool:
    """Backend unavailable / index not ready / inference failure (not budgets or timeouts)."""
    if exc.status_code in (429, 504):
        return False
    return exc.status_code in (403, 409) or exc.status_code >= 500


class AgenticOrchestrator:
    def __init__(
        self,
        settings: Settings,
        evidence_service: EvidenceService,
        qa_service: GroundedQAService,
        trace_store: AgentTraceStore | None = None,
        verifier: ClaimVerifier | None = None,
    ) -> None:
        self.settings = settings
        self.evidence_service = evidence_service
        self.qa_service = qa_service
        self.trace_store = trace_store or AgentTraceStore(settings)
        self.verifier = verifier or ClaimVerifier(settings)

    def run(self, request: AgenticQARequest) -> AgenticQAResponse:
        if not self.settings.agent_enabled:
            raise AppError("agent_disabled", "Agentic QA is disabled", status_code=403)
        if not self.settings.llm_enabled:
            raise AppError("llm_disabled", "Grounded QA is disabled", status_code=403)

        t0 = time.perf_counter()
        deadlines = t0 + self.settings.agent_timeout_seconds
        warnings: list[str] = []
        stage_timings: dict[str, float] = {}

        query = (request.query or "").strip()
        if not query:
            raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)
        if len(query) > self.settings.llm_max_question_chars:
            raise AppError(
                "query_too_long",
                f"Query exceeds llm_max_question_chars={self.settings.llm_max_question_chars}",
                status_code=400,
            )

        # The configured maximum is a hard ceiling for requests (GET /qa/agentic/config advertises it).
        # 422 + the standard validation envelope, raised before any side effect or trace.
        configured_max_iter = self.settings.agent_max_iterations
        if request.max_iterations is not None and request.max_iterations > configured_max_iter:
            raise AppError(
                "validation_error",
                f"Request validation failed: body.max_iterations: must be <= {configured_max_iter} "
                "(the configured maximum, see GET /api/qa/agentic/config)",
                status_code=422,
                details={
                    "errors": [
                        {
                            "loc": ["body", "max_iterations"],
                            "msg": f"Input should be less than or equal to {configured_max_iter}",
                            "type": "less_than_equal",
                        }
                    ],
                    "total_errors": 1,
                    "maximum": configured_max_iter,
                },
            )

        for doc_id in request.document_ids or []:
            self.evidence_service.store.get_metadata(doc_id)

        execution_id = new_execution_id()
        max_iter = request.max_iterations or configured_max_iter
        max_sq = request.max_subquestions or self.settings.agent_max_subquestions
        max_actions = self.settings.agent_max_retrieval_actions
        max_evidence = self.settings.agent_max_evidence_records
        max_gen = self.settings.agent_max_generation_calls

        # --- decompose ---
        t_dec = time.perf_counter()
        complexity, subquestions, dec_warn = decompose_question(
            query, execution_id=execution_id, max_subquestions=max_sq
        )
        warnings.extend(dec_warn)
        validate_decomposition(subquestions, max_subquestions=max_sq)
        stage_timings["decomposition_ms"] = round((time.perf_counter() - t_dec) * 1000, 3)

        evidence_by_id: dict[str, EvidenceRecord] = {}
        citations_by_id: dict[str, CitationRecord] = {}
        citations_by_eid: dict[str, CitationRecord] = {}
        evidence_ids_order: list[str] = []
        retrieval_actions: list[RetrievalActionRecord] = []
        iterations: list[AgentIterationRecord] = []
        all_assessments = []
        verifications: list[ClaimVerificationRecord] = []
        claims: list[AnswerClaim] = []
        generation_calls = 0
        sent_excerpts: dict = {}
        withheld_claims: list = []  # diagnostics only; never part of the answer
        seen_queries: set[str] = set()
        stopping_reason = "incomplete"
        final_status = AgenticFinalStatus.insufficient_evidence
        answer = ""
        final_citations: list[CitationRecord] = []

        action_seq = 0

        def timed_out() -> bool:
            return time.perf_counter() >= deadlines

        def remaining_actions() -> int:
            return max_actions - len(retrieval_actions)

        def merge_evidence(records: list[EvidenceRecord], cits: list[CitationRecord]) -> None:
            for rec in records:
                if rec.evidence_id in evidence_by_id:
                    continue
                if len(evidence_by_id) >= max_evidence:
                    warnings.append("Evidence budget exhausted; skipping additional records")
                    break
                evidence_by_id[rec.evidence_id] = rec
                evidence_ids_order.append(rec.evidence_id)
            for cit in cits:
                citations_by_id[cit.citation_id] = cit
                citations_by_eid[cit.evidence_id] = cit

        def run_retrieval(
            *,
            iteration: int,
            action_type: str,
            input_query: str,
            target_sq: str | None,
            candidate_top_k: int,
            evidence_top_k: int,
            reason: str,
        ) -> RetrievalActionRecord:
            nonlocal action_seq
            action_seq += 1
            action_id = new_action_id(execution_id, iteration, action_seq)
            t_a = time.perf_counter()
            outcome = "ok"
            acquired: list[str] = []
            act_warn: list[str] = []
            result_count = 0
            try:
                if timed_out():
                    raise AppError("agent_timeout", "Execution timeout before retrieval", status_code=504)
                if remaining_actions() <= 0:
                    raise AppError(
                        "retrieval_budget_exhausted",
                        "Maximum retrieval actions reached",
                        status_code=429,
                    )
                if len(evidence_by_id) >= max_evidence:
                    raise AppError(
                        "evidence_budget_exhausted",
                        "Maximum evidence records reached",
                        status_code=429,
                    )
                extract_req = EvidenceExtractRequest(
                    query=input_query,
                    document_ids=list(request.document_ids or []),
                    retrieval_mode=request.retrieval_mode,
                    candidate_top_k=candidate_top_k,
                    evidence_top_k=evidence_top_k,
                    bm25_top_k=request.bm25_top_k,
                    dense_top_k=request.dense_top_k,
                    rrf_k=request.rrf_k,
                    section_path_contains=request.section_path_contains,
                )
                resp = self.evidence_service.extract(extract_req)
                act_warn.extend(resp.warnings)
                before = set(evidence_by_id.keys())
                merge_evidence(resp.evidence, resp.citations)
                acquired = [eid for eid in evidence_ids_order if eid not in before or eid in before]
                # Only newly acquired
                acquired = [e.evidence_id for e in resp.evidence if e.evidence_id in evidence_by_id]
                # Dedup report: newly seen only
                new_ids = []
                for e in resp.evidence:
                    if e.evidence_id not in before and e.evidence_id in evidence_by_id:
                        new_ids.append(e.evidence_id)
                acquired = new_ids
                result_count = len(resp.evidence)
                seen_queries.add(input_query.strip().casefold())
            except AppError as exc:
                if _is_backend_failure(exc):
                    # A broken/unavailable backend or unready index is NOT "no evidence".
                    # Surface it (503/409/...) instead of reporting insufficient_evidence.
                    raise
                outcome = exc.code
                act_warn.append(exc.message)
                if exc.code not in (
                    "retrieval_budget_exhausted",
                    "evidence_budget_exhausted",
                    "agent_timeout",
                ):
                    warnings.append(exc.message)
            duration = (time.perf_counter() - t_a) * 1000
            rec = RetrievalActionRecord(
                action_id=action_id,
                iteration=iteration,
                action_type=action_type,
                input_query=input_query,
                target_subquestion_id=target_sq,
                retrieval_mode=request.retrieval_mode,
                candidate_top_k=candidate_top_k,
                evidence_top_k=evidence_top_k,
                result_count=result_count,
                evidence_ids=acquired,
                reason=reason,
                duration_ms=round(duration, 3),
                outcome=outcome,
                warnings=act_warn,
            )
            retrieval_actions.append(rec)
            return rec

        try:
            # Iteration loop
            for iteration in range(1, max_iter + 1):
                if timed_out():
                    stopping_reason = "execution_timeout"
                    final_status = AgenticFinalStatus.execution_limit_reached
                    break

                iter_rec = AgentIterationRecord(iteration=iteration)
                iter_assessments = []

                # Iteration 1: initial retrieval per subquestion (once each)
                if iteration == 1:
                    for sq in subquestions:
                        if timed_out():
                            break
                        if remaining_actions() <= 0:
                            break
                        if len(evidence_by_id) >= max_evidence:
                            break
                        sq.status = SubquestionStatus.in_progress
                        cand_k = min(
                            request.candidate_top_k,
                            self.settings.agent_max_candidates_per_retrieval,
                        )
                        act = run_retrieval(
                            iteration=iteration,
                            action_type="initial_retrieve",
                            input_query=sq.text,
                            target_sq=sq.subquestion_id,
                            candidate_top_k=cand_k,
                            evidence_top_k=request.evidence_top_k,
                            reason="Initial evidence gathering for subquestion",
                        )
                        iter_rec.actions.append(act)
                        if act.outcome in (
                            "retrieval_budget_exhausted",
                            "evidence_budget_exhausted",
                            "agent_timeout",
                        ):
                            break

                # Assess sufficiency per subquestion
                for sq in subquestions:
                    # Evidence attributed loosely: all current pool (validated)
                    pool = list(evidence_by_id.values())
                    # Prefer evidence whose query matched this subquestion when available
                    related = [
                        e
                        for e in pool
                        if (e.query or "").strip().casefold() == sq.text.strip().casefold()
                    ]
                    use_pool = related if related else pool
                    a = assess_subquestion_sufficiency(
                        subquestion_id=sq.subquestion_id,
                        subquestion_text=sq.text,
                        evidence=use_pool,
                        min_overlap=self.settings.agent_min_claim_overlap,
                    )
                    iter_assessments.append(a)
                    if a.level == SufficiencyLevel.sufficient:
                        sq.status = SubquestionStatus.complete
                all_assessments.extend(iter_assessments)
                iter_rec.sufficiency = iter_assessments

                overall = assess_overall(iter_assessments)

                # Early stop if sufficient before spending generation
                if overall == SufficiencyLevel.sufficient and iteration >= 1:
                    # Generate once
                    pass
                elif overall in (
                    SufficiencyLevel.insufficient,
                    SufficiencyLevel.partially_sufficient,
                    SufficiencyLevel.conflicting,
                ):
                    gaps = identify_gaps(subquestions, iter_assessments)
                    planned = plan_next_action(
                        gaps,
                        base_candidate_top_k=request.candidate_top_k,
                        base_evidence_top_k=request.evidence_top_k,
                        seen_queries=seen_queries,
                        remaining_actions=remaining_actions(),
                    )
                    # Only do targeted retrieval if not already retrieved all SQs this iter
                    # and we have budget; skip if sufficient would be reachable without
                    if planned and iteration < max_iter:
                        # Avoid identical re-retrieval without reason
                        if planned.query.strip().casefold() not in seen_queries or planned.action_type == "expand_candidates":
                            act = run_retrieval(
                                iteration=iteration,
                                action_type=planned.action_type,
                                input_query=planned.query,
                                target_sq=planned.target_subquestion_id,
                                candidate_top_k=planned.candidate_top_k,
                                evidence_top_k=planned.evidence_top_k,
                                reason=planned.reason,
                            )
                            iter_rec.actions.append(act)
                            # Re-assess after targeted retrieval
                            for sq in subquestions:
                                related = [
                                    e
                                    for e in evidence_by_id.values()
                                    if (e.query or "").strip().casefold()
                                    == sq.text.strip().casefold()
                                ]
                                use_pool = related if related else list(evidence_by_id.values())
                                a = assess_subquestion_sufficiency(
                                    subquestion_id=sq.subquestion_id,
                                    subquestion_text=sq.text,
                                    evidence=use_pool,
                                    min_overlap=self.settings.agent_min_claim_overlap,
                                )
                                # replace last assessment for this sq in iter
                                iter_rec.sufficiency = [
                                    x
                                    for x in iter_rec.sufficiency
                                    if x.subquestion_id != sq.subquestion_id
                                ] + [a]
                                if a.level == SufficiencyLevel.sufficient:
                                    sq.status = SubquestionStatus.complete
                            overall = assess_overall(iter_rec.sufficiency)
                    elif not planned and overall != SufficiencyLevel.sufficient:
                        iter_rec.notes.append("No additional useful retrieval action available")
                        stopping_reason = "no_useful_retrieval_action"
                        # still try generation with what we have
                        iterations.append(iter_rec)
                        break

                # Generate + verify if we have usable evidence
                usable = usable_evidence(list(evidence_by_id.values()))
                if not usable:
                    iter_rec.notes.append("No usable evidence after retrieval")
                    iterations.append(iter_rec)
                    if remaining_actions() <= 0:
                        stopping_reason = "retrieval_budget_exhausted"
                        final_status = AgenticFinalStatus.execution_limit_reached
                        break
                    if len(evidence_by_id) >= max_evidence:
                        stopping_reason = "evidence_budget_exhausted"
                        final_status = AgenticFinalStatus.execution_limit_reached
                        break
                    continue

                if generation_calls >= max_gen:
                    stopping_reason = "generation_budget_exhausted"
                    final_status = AgenticFinalStatus.execution_limit_reached
                    iterations.append(iter_rec)
                    break

                if timed_out():
                    stopping_reason = "execution_timeout"
                    final_status = AgenticFinalStatus.execution_limit_reached
                    iterations.append(iter_rec)
                    break

                t_gen = time.perf_counter()
                try:
                    # Reuse M9 LLM + enforce_grounding on collected M8 evidence
                    answer, final_status, claims, final_citations, gen_warn, excerpts = self._generate_from_evidence(
                        query=query,
                        usable=usable,
                        citations_by_eid=citations_by_eid,
                        withheld_out=withheld_claims,
                    )
                    generation_calls += 1
                    warnings.extend(gen_warn)
                    sent_excerpts = {x.evidence_id: x for x in excerpts}
                except AppError as exc:
                    warnings.append(exc.message)
                    final_status = AgenticFinalStatus.generation_error
                    answer = "Generation failed; no answer produced."
                    claims = []
                    final_citations = []
                    stopping_reason = f"model_failure:{exc.code}"
                    stage_timings["generation_ms"] = round((time.perf_counter() - t_gen) * 1000, 3)
                    iterations.append(iter_rec)
                    break
                stage_timings["generation_ms"] = round((time.perf_counter() - t_gen) * 1000, 3)

                # Claim verification
                t_ver = time.perf_counter()
                verifications = self.verifier.verify_claims(
                    claims,
                    # The overlap check reads only the text the model received.
                    {
                        eid: evidence_by_id[eid].model_copy(update={"source_text": x.text})
                        for eid, x in sent_excerpts.items()
                    },
                    citations_by_id,
                    max_attempts=self.settings.agent_max_verify_attempts,
                )
                iter_rec.verifications = verifications
                stage_timings["verification_ms"] = round((time.perf_counter() - t_ver) * 1000, 3)

                answer, claims, final_citations, final_status, pol_warn = self._apply_verification_policy(
                    question=query,
                    answer=answer,
                    claims=claims,
                    citations=final_citations,
                    verifications=verifications,
                    overall_sufficiency=overall,
                    subquestions=subquestions,
                )
                warnings.extend(pol_warn)

                # Stopping decisions
                if final_status == AgenticFinalStatus.answered:
                    stopping_reason = "all_claims_verified"
                    iterations.append(iter_rec)
                    break
                if final_status == AgenticFinalStatus.conflicting_evidence:
                    stopping_reason = "conflicting_evidence"
                    iterations.append(iter_rec)
                    break
                if final_status == AgenticFinalStatus.verification_failed:
                    # Regenerating cannot fix a verifier fault; stop and say so.
                    stopping_reason = "verification_failed"
                    iterations.append(iter_rec)
                    break
                if final_status == AgenticFinalStatus.insufficient_evidence:
                    # Try another iteration only if useful retrieval remains
                    gaps = identify_gaps(subquestions, iter_rec.sufficiency)
                    planned = plan_next_action(
                        gaps,
                        base_candidate_top_k=request.candidate_top_k,
                        base_evidence_top_k=request.evidence_top_k,
                        seen_queries=seen_queries,
                        remaining_actions=remaining_actions(),
                    )
                    iterations.append(iter_rec)
                    if not planned:
                        stopping_reason = "no_useful_retrieval_action"
                        break
                    if iteration >= max_iter:
                        stopping_reason = "max_iterations_reached"
                        final_status = AgenticFinalStatus.execution_limit_reached
                        break
                    continue

                iterations.append(iter_rec)
                if iteration >= max_iter:
                    stopping_reason = "max_iterations_reached"
                    if final_status == AgenticFinalStatus.answered:
                        pass
                    elif final_status not in (
                        AgenticFinalStatus.conflicting_evidence,
                        AgenticFinalStatus.generation_error,
                    ):
                        # keep partial/insufficient as-is unless we hit hard limit without answer
                        if final_status == AgenticFinalStatus.partially_answered:
                            pass
                        else:
                            final_status = AgenticFinalStatus.execution_limit_reached
                    break

            else:
                # for-else: completed without break
                if stopping_reason == "incomplete":
                    stopping_reason = "max_iterations_reached"
                    if final_status not in (
                        AgenticFinalStatus.answered,
                        AgenticFinalStatus.partially_answered,
                        AgenticFinalStatus.conflicting_evidence,
                        AgenticFinalStatus.generation_error,
                    ):
                        final_status = AgenticFinalStatus.execution_limit_reached

        except AppError as exc:
            if exc.code in (
                "invalid_query",
                "query_too_long",
                "agent_disabled",
                "llm_disabled",
            ) or _is_backend_failure(exc):
                raise
            warnings.append(exc.message)
            final_status = AgenticFinalStatus.generation_error
            stopping_reason = f"critical_failure:{exc.code}"
            answer = answer or "Critical failure during agent execution."

        total_ms = (time.perf_counter() - t0) * 1000
        stage_timings["total_ms"] = round(total_ms, 3)

        # Mark unresolved subquestions
        unresolved = [
            sq.text
            for sq in subquestions
            if sq.status != SubquestionStatus.complete
        ]
        if unresolved and final_status in (
            AgenticFinalStatus.partially_answered,
            AgenticFinalStatus.insufficient_evidence,
            AgenticFinalStatus.execution_limit_reached,
        ):
            note = "Unresolved parts: " + "; ".join(unresolved[:5])
            if note not in answer:
                answer = (answer + "\n\n" + note).strip() if answer else note

        backends = self.evidence_service.retrieval_backends(request.retrieval_mode)
        llm_inst = getattr(self.qa_service, "_llm", None)
        llm_attempted = generation_calls > 0 or stopping_reason.startswith("model_failure")
        llm_invoked = False
        llm_effective = None
        if llm_attempted:
            # Instance if one loaded; otherwise the (unavailable) status explains the failure.
            llm_effective = (
                info_from_llm(llm_inst, self.settings)
                if llm_inst is not None
                else llm_status(self.settings)
            )
            backends.append(llm_effective)
            llm_invoked = llm_inst is not None

        trace = AgentExecutionTrace(
            execution_id=execution_id,
            original_question=query,
            complexity=complexity,
            subquestions=subquestions,
            iterations=iterations,
            retrieval_actions=retrieval_actions,
            evidence_ids=list(evidence_ids_order),
            sufficiency_assessments=all_assessments,
            claims=claims,
            verifications=verifications,
            stopping_reason=stopping_reason,
            final_status=final_status,
            answer=answer,
            citation_ids=[c.citation_id for c in final_citations],
            document_ids_filter=list(request.document_ids or []),
            stage_timings_ms=stage_timings,
            model_metadata={
                "llm_backend": self.settings.llm_backend,
                "llm_model_id": self.settings.llm_model_id,
                "verifier": self.verifier.method_name,
                "generation_calls": generation_calls,
                # Effective (instance-derived) identity; llm_backend above is the configured value
                "llm_invoked": llm_invoked,
                "llm_effective_backend": llm_effective.backend if llm_effective else None,
                "llm_effective_kind": llm_effective.kind if llm_effective else None,
                "llm_effective_model_id": llm_effective.model_id if llm_effective else None,
                "backend_kinds": {b.component: b.kind for b in backends},
            },
            warnings=list(dict.fromkeys(warnings)),
            created_at=datetime.now(timezone.utc),
        )
        self.trace_store.save(trace)

        used_evidence = [
            evidence_by_id[eid] for eid in evidence_ids_order if eid in evidence_by_id
        ]

        return AgenticQAResponse(
            execution_id=execution_id,
            question=query,
            subquestions=subquestions,
            answer=answer,
            status=final_status,
            claims=claims,
            citations=final_citations,
            verification_summaries=verifications,
            evidence_ids=list(evidence_ids_order),
            evidence=used_evidence,
            iteration_count=len(iterations) or (1 if retrieval_actions else 0),
            stopping_reason=stopping_reason,
            retrieval_action_count=len(retrieval_actions),
            total_duration_ms=round(total_ms, 3),
            warnings=list(dict.fromkeys(warnings)),
            backends=backends,
            metadata={
                "complexity": complexity.value,
                "stage_timings_ms": stage_timings,
                "model_metadata": trace.model_metadata,
                "max_iterations": max_iter,
                "max_subquestions": max_sq,
                "prompt_evidence": [x.model_dump() for x in sent_excerpts.values()],
                "withheld_claims": [w.model_dump(mode="json") for w in withheld_claims],
                "display_policy": "supported_only_v1",
            },
        )

    def _generate_from_evidence(
        self,
        *,
        query: str,
        usable: list[EvidenceRecord],
        citations_by_eid: dict[str, CitationRecord],
        withheld_out: list | None = None,
    ) -> tuple[str, AgenticFinalStatus, list[AnswerClaim], list[CitationRecord], list[str], list]:
        """Reuse M9 LLM + enforce_grounding without a second retrieval pass."""
        from app.services.qa_prompt import truncate_evidence_for_prompt

        warnings: list[str] = []
        capped = usable[: self.settings.llm_max_evidence_count]
        prompt_evidence, trunc_warnings = truncate_evidence_for_prompt(
            capped, max_chars=self.settings.llm_max_evidence_chars
        )
        warnings.extend(trunc_warnings)

        # Generation failures (llm_empty_response / llm_malformed_response / llm_generation_failed,
        # llm_unavailable, ...) are NOT handled here: they propagate to the iteration loop, which records
        # `generation_error` with `stopping_reason=model_failure:<code>`. Returning a placeholder tuple
        # instead let the verification policy overwrite the status with `insufficient_evidence`.
        llm = self.qa_service.llm
        size = self.settings.llm_passages_per_call
        units = [Unit(None, query, prompt_evidence[i : i + size]) for i in range(0, len(prompt_evidence), size)]
        outcome = run_units(llm, units[: self.settings.llm_max_generation_calls], budget_seconds=self.settings.llm_generation_budget_seconds)
        warnings.extend(outcome.warnings)
        if outcome.all_failed:
            raise outcome.errors[-1]

        status = (
            AnswerStatus.conflicting_evidence if outcome.conflicting
            else AnswerStatus.answered if outcome.claims
            else AnswerStatus.insufficient_evidence
        )
        (
            final_status_m9,
            final_answer,
            claims,
            citations,
            _eids,
            enforce_warnings,
        ) = enforce_grounding(
            status=status,
            answer="",
            raw_claims=outcome.claims,
            evidence_ids_used=[],
            usable=prompt_evidence,
            citations_by_evidence=citations_by_eid,
        )
        layouts = LayoutReader(self.evidence_service.store).for_evidence(prompt_evidence)
        claims, withheld, _reversed = assess_claims(claims, {e.evidence_id: e for e in prompt_evidence}, citations, layouts)
        withheld = [*outcome.withheld, *withheld]
        warnings.extend(f"Withheld claim: {w.reason}" for w in withheld)
        if withheld_out is not None:
            withheld_out.extend(withheld)
        kept = {c for claim in claims for c in claim.citation_ids}
        citations = [c for c in citations if c.citation_id in kept]
        if not claims and final_status_m9 == AnswerStatus.answered:
            final_status_m9 = AnswerStatus.insufficient_evidence
        # Always rewrite: the earlier text may contain withheld claims.
        final_answer = compose_answer(query, claims, citations, final_status_m9, mark=True, withheld=withheld)
        warnings.extend(enforce_warnings)
        agent_status = _map_m9_status(final_status_m9)
        return final_answer, agent_status, claims, citations, warnings, prompt_excerpts(prompt_evidence, capped)

    def _apply_verification_policy(
        self,
        *,
        question: str,
        answer: str,
        claims: list[AnswerClaim],
        citations: list[CitationRecord],
        verifications: list[ClaimVerificationRecord],
        overall_sufficiency: SufficiencyLevel,
        subquestions: list,
    ) -> tuple[str, list[AnswerClaim], list[CitationRecord], AgenticFinalStatus, list[str]]:
        warnings: list[str] = []
        by_id = {v.claim_id: v for v in verifications}
        kept: list[AnswerClaim] = []
        contradicted = False
        partial = False

        for claim in claims:
            v = by_id.get(claim.claim_id)
            if v is None:
                warnings.append(f"Claim missing verification record: {claim.claim_id}")
                continue
            if v.outcome == VerificationOutcome.supported:
                # Word overlap keeps a claim; it does not raise its support status.
                kept.append(claim)
            elif v.outcome == VerificationOutcome.partially_supported:
                kept.append(claim)
                partial = True
            elif v.outcome == VerificationOutcome.contradicted:
                contradicted = True
                warnings.append(f"Contradicted claim disclosed: {claim.claim_text[:80]}")
            else:
                warnings.append(f"Removed unverified claim: {claim.claim_text[:80]}")

        # Citations only for kept claims
        keep_cids = {cid for c in kept for cid in c.citation_ids}
        final_cits = [c for c in citations if c.citation_id in keep_cids]
        # Rewrite from surviving claims so removed ones do not linger in the text.
        if kept:
            answer = compose_answer(question, kept, final_cits, AnswerStatus.answered, mark=True)

        if contradicted or overall_sufficiency == SufficiencyLevel.conflicting:
            status = AgenticFinalStatus.conflicting_evidence
            if "conflict" not in answer.casefold():
                answer = (
                    answer
                    + "\n\nWarning: conflicting evidence was detected; claims are not presented as established facts."
                ).strip()
            return answer, kept, final_cits, status, warnings

        if not kept:
            verifier_faults = [v for v in verifications if v.error]
            if verifier_faults:
                # Infrastructure failure is not a lack of evidence; say so honestly.
                warnings.append(
                    f"Verifier failed for {len(verifier_faults)} claim(s); "
                    "no claim could be verified"
                )
                return (
                    "Verification could not be completed; no claims are presented as verified.",
                    [],
                    [],
                    AgenticFinalStatus.verification_failed,
                    warnings,
                )
            return (
                "Insufficient verified evidence to answer the question.",
                [],
                [],
                AgenticFinalStatus.insufficient_evidence,
                warnings,
            )

        if partial or overall_sufficiency == SufficiencyLevel.partially_sufficient:
            return answer, kept, final_cits, AgenticFinalStatus.partially_answered, warnings

        # All supported
        unsupported_left = any(
            by_id.get(c.claim_id) and by_id[c.claim_id].outcome
            not in (VerificationOutcome.supported,)
            for c in kept
        )
        if unsupported_left:
            return answer, kept, final_cits, AgenticFinalStatus.verification_failed, warnings

        return answer, kept, final_cits, AgenticFinalStatus.answered, warnings


def _map_m9_status(status: AnswerStatus) -> AgenticFinalStatus:
    mapping = {
        AnswerStatus.answered: AgenticFinalStatus.answered,
        AnswerStatus.insufficient_evidence: AgenticFinalStatus.insufficient_evidence,
        AnswerStatus.conflicting_evidence: AgenticFinalStatus.conflicting_evidence,
        AnswerStatus.generation_error: AgenticFinalStatus.generation_error,
    }
    return mapping.get(status, AgenticFinalStatus.answered)
