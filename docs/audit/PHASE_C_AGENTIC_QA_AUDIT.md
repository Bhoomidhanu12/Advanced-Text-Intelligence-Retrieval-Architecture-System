# Phase C / C1 — Agentic QA API audit

Read-only audit. No source was changed. Traced from source and tests, then probed with throwaway
**mock-backend** scripts (temp data dir; `LLM_BACKEND=mock`, mock embedding/reranker; a 4-page PDF that
includes the literal strings `conflict_marker_a/_b`). Probe results show contract and control flow only.
They say nothing about answer correctness or real-model behaviour. A successful trace does not prove an
answer is correct.

Source paths (all under `backend/app/`): `api/qa.py`, `models/agent.py`, `services/agent/orchestrator.py`,
`query_analyzer.py`, `query_decomposer.py`, `evidence_assessor.py`, `gap_analyzer.py`, `retrieval_planner.py`,
`claim_verifier.py`, `trace_store.py`, `ids.py`; reused: `services/evidence_service.py`, `qa_validate.py`,
`qa_service.py`, `llm.py`, `config.py` (lines 135–150).
Tests: `backend/tests/test_agentic_verification.py`, `test_agentic_rerank_integration.py`,
`test_backend_stabilization.py` (lines 234–290).

## 1. What "agentic" actually is

A single, synchronous, **bounded, deterministic orchestrator** (`AgenticOrchestrator.run`). It is **not**
multi-agent and nothing in it is LLM-planned:

| Step | Implementation | LLM? |
|---|---|---|
| Complexity + decomposition | regex (`query_analyzer.py`, `query_decomposer.py`) | no |
| Sufficiency assessment | lexical token coverage of the subquestion in retrieved text (`evidence_assessor.py`) | no |
| Gap analysis / next action | rules (`gap_analyzer.py`, `retrieval_planner.py`) | no |
| Retrieval | `EvidenceService.extract` (same hybrid/rerank + M8 validation as grounded QA) | embeddings/reranker only |
| Answer generation | `qa_service.llm.generate_json` + `enforce_grounding` (same as grounded QA) | **yes: one call per generating iteration** |
| Claim verification | token-overlap verifier `structural_overlap_v1` (`claim_verifier.py`) | no |

"Verification" therefore means: lexical overlap between the claim text and the text of the evidence
it cites (≥ max(`agent_min_claim_overlap`, 0.4) of claim tokens appear). It is **not** semantic entailment,
and it does not check that the evidence answers the *question*.

## 2. Endpoints (all under `/api`, router prefix `/qa`)

| Method + path | Purpose | Response model |
|---|---|---|
| `POST /api/qa/agentic` | Run one execution (synchronous; returns when done) | `AgenticQAResponse` |
| `GET /api/qa/agentic/config` | Limits, verifier backend, capability flags | `AgenticConfigStatusResponse` |
| `GET /api/qa/agentic/{execution_id}` | Persisted trace | `AgentExecutionTrace` |
| `GET /api/qa/model` | LLM status (already used by the Grounded QA UI) | `QaModelStatus` |
| `GET /api/evidence/{id}`, `/citation`, `GET /api/documents/{id}/chunks/{chunk_id}` | Source path (already used) | — |

There is no list-executions endpoint, no streaming, no cancel, no job/poll model. Execution is synchronous
inside one HTTP request.

## 3. Request — `AgenticQARequest`

`query` (required, trimmed, ≤ `llm_max_question_chars` 2000), `document_ids: []`,
`retrieval_mode: "hybrid" | "rerank"` (**default `hybrid`**, unlike grounded QA's `rerank`),
`candidate_top_k` 30, `evidence_top_k` 5, `bm25_top_k`, `dense_top_k`, `rrf_k`,
`max_iterations` (1–10, optional), `max_subquestions` (1–20, optional), `section_path_contains`.

**Server defaults** (`config.py`): `agent_max_iterations=3`, `agent_max_subquestions=5`,
`agent_max_retrieval_actions=6`, `agent_max_evidence_records=20`, `agent_max_generation_calls=3`,
`agent_max_verify_attempts=2`, `agent_timeout_seconds=120`, `agent_max_candidates_per_retrieval=50`.

## 4. Response — `AgenticQAResponse`

`execution_id`, `question`, `subquestions[]` {`subquestion_id`, `text`, `purpose`, `dependency_ids`, `status`},
`answer`, `status`, `claims[]`, `citations[]`, `verification_summaries[]`, `evidence_ids[]`, `evidence[]`,
`iteration_count`, `stopping_reason`, `retrieval_action_count`, `total_duration_ms`, `warnings[]`,
`metadata{complexity, stage_timings_ms, model_metadata, max_iterations, max_subquestions}`, `backends[]`.

**Final `status`** (`AgenticFinalStatus`): `answered`, `partially_answered`, `insufficient_evidence`,
`conflicting_evidence`, `verification_failed`, `execution_limit_reached`, `generation_error`.
Unlike grounded QA, `partially_answered` **does exist** here (set when a claim is `partially_supported`
or overall sufficiency is `partially_sufficient`; claim `support_status` then becomes `partial`).

**`stopping_reason`** is a free string. Values found in the code: `all_claims_verified`,
`conflicting_evidence`, `verification_failed`, `no_useful_retrieval_action`, `max_iterations_reached`,
`execution_timeout`, `retrieval_budget_exhausted`, `evidence_budget_exhausted`,
`generation_budget_exhausted`, `model_failure:<code>`, `critical_failure:<code>`, and the initial
`incomplete` (replaced before return). Treat as an open set; show unknown values verbatim.

**Trace** (`AgentExecutionTrace`, persisted JSON in `data/agent_traces/{execution_id}.json`): `complexity`
(`simple|multi_part|comparative|multi_hop`), `subquestions`, `iterations[]` {`iteration`, `actions[]`,
`sufficiency[]`, `verifications[]`, `notes[]`}, flat `retrieval_actions[]`, `evidence_ids`,
`sufficiency_assessments`, `claims`, `verifications`, `stopping_reason`, `final_status`, `answer`,
`citation_ids`, `document_ids_filter`, `stage_timings_ms`, `model_metadata`, `warnings`, timestamps.
**IDs only**: no evidence text; resolve through the evidence endpoints. Ordering is chronological
(iteration order, action order); there are no per-event timestamps and no per-iteration duration.
Timing available: per retrieval action `duration_ms`; `stage_timings_ms` = `decomposition_ms`,
`generation_ms`, `verification_ms`, `total_ms` (the generation/verification values are the **last**
iteration's, overwritten each pass).

## 5. Actions: proposed vs executed vs failed

Only **retrieval** actions exist as action records (`RetrievalActionRecord`): `action_type` ∈
`initial_retrieve` (iteration 1, once per subquestion), `retrieve_subquestion`, `expand_candidates`,
`seek_contradiction`. Fields: `action_id`, `iteration`, `input_query`, `target_subquestion_id`,
`retrieval_mode`, `candidate_top_k`, `evidence_top_k`, `result_count`, `evidence_ids` (**newly acquired
only**, de-duplicated), `reason`, `duration_ms`, `outcome`, `warnings`.

- **Executed:** every record in `retrieval_actions`. `outcome == "ok"` means the retrieval call returned
  (possibly with 0 results).
- **Refused/failed (recorded):** `outcome` is `retrieval_budget_exhausted`, `evidence_budget_exhausted`
  or `agent_timeout` (the record exists, no retrieval ran).
- **Proposed but not executed (NOT recorded):** the planner's `PlannedAction` is never stored. If it is
  skipped (already-seen query, or `iteration >= max_iterations`) there is no record. The only trace of a
  failed plan is an iteration note (`"No additional useful retrieval action available"`).
- **Backend failures (index missing 409, reranker/LLM unavailable 503/403, 5xx) are not recorded as
  failed actions**: they abort the run with an HTTP error before the trace is saved, so there is **no
  `execution_id` and no trace** for them (verified: probe 409).
- **Generation and verification are not actions.** They appear only as: `metadata.model_metadata.generation_calls`,
  `iterations[].verifications[]`, `stage_timings_ms`, and `backends[]`. The UI must not present them as
  agent "actions" with their own records.
- `seek_contradiction` appends the literal token ` conflict_marker` to the query (see risk R3).

## 6. Loop, limits, stopping (from `orchestrator.py`)

Per iteration: (1, iteration 1 only) initial retrieval per subquestion → assess sufficiency →
if not sufficient, plan **at most one** targeted retrieval (only when `iteration < max_iter`) and re-assess →
generate once → verify claims → apply verification policy → decide stop / continue.
Stops: all claims verified (`answered`); conflict; verification fault; no useful action; budgets
(retrieval actions 6, evidence 20, generations 3); timeout (checked **between** steps only); iteration cap.
`execution_limit_reached` is used when a budget/timeout/iteration cap stops the run without an answer.

## 7. Evidence vs citations vs verification

- `evidence[]` = **all** evidence gathered across actions (dedup by id), in acquisition order.
  `citations[]` = only citations of claims that survived verification. `claims[]` = surviving claims.
  So, as in Phase B: cited = referenced by `claims`/`citations`; the rest is "retrieved, not cited".
- `verification_summaries[]` = verification records of the **last** verification pass, for **every** claim
  the model produced, including ones then removed (`unsupported`/`unverifiable`/`contradicted`).
  Comparing `claim_id`s against `claims[]` therefore gives a **structured** list of removed claims with
  outcome and explanation (unlike grounded QA, where only warning strings exist). Earlier passes are in
  `trace.iterations[].verifications`.
- `VerificationOutcome`: `supported`, `partially_supported`, `unsupported`, `contradicted`, `unverifiable`;
  each record has `verifier_method` (e.g. `structural_overlap_v1`), `explanation`, `evidence_ids_examined`,
  `attempts`, `error`.
- `SufficiencyAssessment.level`: `sufficient|partially_sufficient|insufficient|conflicting` with
  `explanation` and `missing_aspects`. It is lexical coverage; "retrieval scores ignored" by design.

## 8. Backend / model indicators and loading

`backends[]` = retrieval backends (embedding, + reranker in rerank mode) and the LLM **only if a generation
was attempted**. `metadata.model_metadata`: `llm_invoked`, `llm_effective_kind/backend/model_id`,
`generation_calls`, `verifier` (method name), `backend_kinds`. The verifier is not a model backend and does
not appear in `backends[]`. Models load lazily inside the request (first call can be very slow; no lock
around model construction, see Phase F). The 120 s timeout cannot interrupt a model load or generation,
so wall time can exceed it.

## 9. Errors (envelope `{error:{code,message,details}}`)

| HTTP | Codes | Notes |
|---|---|---|
| 400 | `invalid_query`, `query_too_long`, `invalid_decomposition` | |
| 404 | `document_not_found`; `execution_not_found` (trace GET) | |
| 422 | `validation_error` (e.g. `max_iterations=11`, bad mode) | |
| 403 | `agent_disabled`, `llm_disabled`, `reranker_disabled` | |
| 409 | `bm25_index_unavailable`, `dense_index_unavailable`, `hybrid_indexes_unavailable` | no trace saved |
| 503 / 5xx | reranker/LLM/backends unavailable, inference failures | no trace saved |
| 200 | `status=generation_error` / `verification_failed` / `execution_limit_reached` | structured failures, trace saved |

## 10. Classification

### 10.1 Implemented and verified (probe + tests)
- Simple, comparative (3 subquestions), conflicting, no-evidence, and rerank-mode executions return the
  documented shapes (probe). Tests: `test_agentic_api_simple_and_trace`, `test_targeted_retrieval_and_action_trace`,
  `test_iteration_limit_enforcement`, `test_evidence_budget_enforcement`, `test_retrieval_action_budget`,
  `test_timeout_handling`, `test_early_stop_when_sufficient`, `test_abstention_insufficient`,
  `test_document_filter_enforcement`, `test_prompt_injection_in_retrieved`, `test_partial_and_conflict_disclosure`,
  `test_trace_persistence_and_restart`, `test_trace_matches_response_and_stores_ids_only`, `test_unknown_trace_404`,
  `test_agent_request_errors`, `test_agentic_config_endpoint`; rerank-specific: `test_agent_retrieves_and_reranks`,
  `test_reranker_unavailable_surfaces_503_not_insufficient_evidence`, `test_missing_dense_index_surfaces_409`,
  `test_reranker_disabled_surfaces_403`; verifier faults: `test_agentic_verifier_outage_reports_verification_failed`,
  `test_agentic_transient_verifier_failure_recovers`; verifier unit tests (supported/unsupported/contradicted/fabricated ids).
- Fail-closed verifier: verifier outage → `verification_failed`, claims removed (probe).
- LLM unavailable (503) → `generation_error`, `model_failure:llm_unavailable`, llm backend `unavailable`
  (`test_missing_llm_is_explicit_generation_error_with_unavailable_backend`).
- Trace GET 404 for unknown id; `..%2F` style ids rejected/404.
- Config endpoint exposes limits and `capabilities` (`web_search=false`, `unbounded_agents=false`, …).

### 10.2 Implemented but not verified end-to-end
- **Real Qwen / real embedding / real reranker through `/qa/agentic`**: not exercised here (Phase E).
- **Iterations ≥ 2.** Every probe finished in iteration 1; multi-iteration paths are covered only by
  backend unit/integration tests, not observed in this audit.
- **Timeout behaviour with real model latency** (check is between steps only).
- **Concurrent executions / shared LLM singleton** (no lock; not tested for races).
- **Trace behaviour for documents deleted afterwards** (`test_document_deletion_marks_traces` exists; UI path untested).

### 10.3 Missing, unsupported, or defective
- **D1 — LLM generation failures are masked as `insufficient_evidence` (confirmed by probe).** For
  `llm_generation_failed` / `llm_malformed_response` / `llm_empty_response`, `_generate_from_evidence` returns a
  `generation_error` status, but the orchestrator then runs verification/policy, which overwrites it:
  probe result `status=insufficient_evidence`, `stopping_reason=no_useful_retrieval_action`, answer
  "Insufficient verified evidence…", with the error text only in `warnings` (`["boom"]`) and `llm_invoked=true`.
  The existing test (`test_model_failure_and_malformed`) accepts several statuses and ends with `or True`, so it
  does not catch this. Only `llm_unavailable`/`llm_load_failed` (503) correctly yield `generation_error`.
  A UI cannot distinguish "model failed" from "evidence insufficient" in this case except by weak heuristics.
  **Recommend a backend fix (separate, approved change); do not paper over it in the UI.**
- **D2 — `no_useful_retrieval_action` with no evidence returns a non-answer in `answer`** (`"Unresolved parts: …"`,
  status `insufficient_evidence`, `llm_invoked=false`). An empty or note-only `answer` must be handled.
- **No record of proposed-but-skipped actions** and **no per-iteration timing**; backend failures leave no
  trace/execution_id.
- **No async/progress/cancel:** one blocking HTTP request, up to minutes with real models. The UI cannot show
  live iteration progress; the timeline is **retrospective** (after the response).
- **No server-side duplicate-execution guard** and no history/list endpoint (the UI must remember `execution_id`s itself).
- **`max_iterations` from the request can exceed the server default** (probe: request `10` ran with
  `metadata.max_iterations=10` while config says 3). Other budgets remain server-side. The UI should not
  offer values above `GET …/agentic/config` `max_iterations` unless that is a deliberate decision.

### 10.4 Risks (R)
- **R1 Verification ≠ correctness.** Overlap against the cited evidence only. Probe: a nonsense query
  ("zzzqqq xylophone") returned `answered` / `all_claims_verified` with an unrelated passage, because the claim
  is a quote of the evidence it cites. A "supported" badge must never be read as "the question was answered".
- **R2 Sufficiency is lexical** and ignores retrieval scores; "sufficient" does not mean relevant.
- **R3 Conflict detection is keyed to the literal markers `conflict_marker_a` / `conflict_marker_b`** (assessor and
  verifier) and `seek_contradiction` appends ` conflict_marker` to queries. Outside test corpora, real conflicts
  are not detected by the assessor/verifier; `conflicting_evidence` mostly arises from the LLM's own status.
- **R4 Mock LLM quotes evidence**, which makes mock runs look cleaner than real runs will.
- **R5 Long blocking requests**: browser/proxy timeouts, model-load latency, no cancel.
- **R6 `verification_summaries` is last-pass only**; `stage_timings_ms` generation/verification are last-pass only.

## 11. Recommended frontend behaviour (C2)

Frontend only, same pattern as Search/QA: `agentApi` in `api.ts` (+ normalizers), pure `agentView.ts`,
`agentRunner.ts` (in-flight guard, abort, stale protection), `components/AgentPanel.tsx`, tests + fixtures
captured from the real app with mock backends. No new dependencies.

1. **Pre-flight:** `GET /qa/agentic/config` (limits, verifier method, capability flags: show
   `web_search=false`, `unbounded_agents=false`) and `GET /qa/model` (reuse the Phase B status logic: failed
   status request = "unknown"; first-request latency notice kept separate).
2. **Request:** question, retrieval mode (default **hybrid**, rerank optional), document scope (docs with BM25+dense),
   `max_iterations` limited to 1..config max. State clearly: single blocking request, no live progress, no cancel
   on the server (Cancel only abandons the response).
3. **Result states** (all seven final statuses + unknown): `answered`, `partially_answered`, `insufficient_evidence`,
   `conflicting_evidence`, `verification_failed`, `execution_limit_reached` (shown with its `stopping_reason`),
   `generation_error`; HTTP errors separate (409/403/503/404/422/400/network). Show `stopping_reason` verbatim with
   a plain-language gloss only for known values.
4. **Timeline (retrospective, from `GET trace` or response):** per iteration: retrieval actions (type, query, mode,
   result_count, newly acquired ids, outcome, duration, reason), sufficiency assessments (level, explanation,
   missing aspects, labelled "lexical coverage"), verification records (outcome, method, explanation), notes.
   Label what is *recorded*: "executed retrieval actions". Do **not** invent entries for generation/verification
   as actions, planned actions, or per-step timestamps. Backend failures: no trace exists, say so.
5. **Answer and claims:** answer text, claims with support status (`supported|partial`), citations, and a
   **structured** "claims removed by verification" list (verification records whose `claim_id` is not in `claims[]`,
   with outcome + explanation). Same caveat style as Phase B: verification here is lexical overlap with cited
   evidence, not proof of correctness. Never the word "verified" without that qualifier.
6. **Evidence:** reuse Phase B cited / retrieved-not-cited split and the citation → evidence → chunk inspector
   (1-based page display). Handle empty `answer`/note-only answers (D2).
7. **Backend indicators:** reuse Phase B badges from `backends[]`; show "LLM: not invoked" when
   `model_metadata.llm_invoked=false` and `generation_calls=0`; do not treat the verifier as a model.
8. **Honest D1 handling:** a 200 `insufficient_evidence` with `llm_invoked=true` and an error-like warning cannot be
   told apart from true insufficiency; show warnings, do not guess. Prefer fixing D1 in the backend first.
9. **Tests/fixtures (C3):** capture from the real app (mock backends): simple answered, comparative multi-subquestion,
   conflicting, no-evidence (`no_useful_retrieval_action`), verifier-failure, generation-unavailable (`model_failure:*`),
   masked-generation-failure (document D1 as a known-backend-behaviour fixture), iteration-limit, 409/403/400/404/422,
   config, trace, trace 404.

## 12. Open questions for approval
1. Fix D1 in the backend (separate, small, tested change) before C2, or ship C2 with the caveat documented?
2. Cap `max_iterations` in the UI at the config value (recommended) — acceptable?
3. Add a server cap so request `max_iterations` cannot exceed the configured default (backend change, optional)?
