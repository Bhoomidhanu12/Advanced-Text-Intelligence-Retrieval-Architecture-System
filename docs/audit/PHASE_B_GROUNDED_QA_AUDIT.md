# Phase B / B1 — Grounded QA API audit

Read-only audit. No backend or frontend source was changed. Traced from source
(`backend/app/api/qa.py`, `models/qa.py`, `models/evidence.py`, `services/qa_service.py`,
`qa_validate.py`, `qa_prompt.py`, `llm.py`, `evidence_service.py`, `citations.py`,
`evidence_validate.py`, `api/evidence.py`) and tests, then probed with a throwaway
**mock-backend** scenario (temp data dir, `LLM_BACKEND=mock`, mock embedding/reranker).
Probe output is mock behaviour, **not** model inference; it shows contract/flow only.

## 1. Endpoints (all under `/api`)

| Method + path | Purpose |
|---|---|
| `POST /api/qa/answer` | Grounded QA (this phase) |
| `GET /api/qa/model` | LLM status (config + `loaded`, `backend_kind`, `model_state`, `backend_error`); never loads the model |
| `GET /api/evidence/{evidence_id}` | Stored `EvidenceRecord` (404 `evidence_not_found`) |
| `GET /api/evidence/{evidence_id}/citation` | Stored `CitationRecord` (404 `citation_unavailable` / `citation_not_found`) |
| `GET /api/documents/{id}/chunks/{chunk_id}` | Stored chunk (used already by the Search UI) |
| `GET /api/system/backends` | Real/mock/unavailable report (already used by the UI) |
| `POST /api/qa/agentic`, `GET /api/qa/agentic/*` | Phase C, out of scope |

Endpoints are synchronous (`def`, run in the threadpool). There is no streaming, job id, or cancellation.

## 2. Request — `QAAnswerRequest`

`query` (required; trimmed; max `llm_max_question_chars`, default 2000), `document_ids: []`
(empty = all), `retrieval_mode: "hybrid" | "rerank"` (**default `rerank`**; `bm25`/`dense` → 422),
`candidate_top_k` 30 (1–200), `evidence_top_k` 5 (1–50, additionally clamped to `llm_max_evidence_count`=5),
`bm25_top_k`, `dense_top_k`, `rrf_k`, `section_path_contains`. No `min_score`, no per-request model choice.

## 3. Response — `QAAnswerResponse`

`question`, `answer` (string), `status` ∈ {`answered`, `insufficient_evidence`, `conflicting_evidence`, `generation_error`},
`claims[]` {`claim_id`, `claim_text`, `supporting_evidence_ids`, `citation_ids`, `support_status`},
`citations[]` (`CitationRecord`), `evidence_ids[]`, `evidence[]` (`EvidenceRecord`: `source_text`, `document_id`,
`chunk_id`, pages, offsets, `validation_status`, retrieval ranks/scores, `warnings`),
`retrieval_mode`, `generation_backend`, `generation_model`, five duration fields (retrieval/evidence/generation/validation/total, ms),
`warnings[]`, `metadata{}`, `backends[]` (BackendInfo).

**Fields that do NOT exist** (must not be shown): a numeric confidence, a "partial" answer status,
a per-claim verified/unverified flag that can be false, token counts, any model-reported certainty.

## 4. Implemented and verified (tests + probe)

- **Answered**: 200, `status=answered`, ≥1 claim, citations rebuilt from stored M8 records (`test_qa_answer_api_grounded`, probe).
- **Fabricated citation rejected**: unknown evidence IDs are dropped with warnings; if no claim survives, status is downgraded to `insufficient_evidence` and the text is replaced (`test_qa_fake_evidence_rejected`, probe).
- **Empty usable evidence**: `insufficient_evidence`, `metadata.llm_invoked=false`, `backends` omits the LLM, `generation_duration_ms=0` (`test_empty_candidates_abstain_without_invoking_llm`).
- **Generation failure** (`llm_empty_response` / `llm_malformed_response` / `llm_generation_failed`): HTTP 200, `status=generation_error`, `claims=[]`, `metadata.error_code`, LLM listed in `backends`, evidence still returned.
- **Errors (standard envelope `{error:{code,message,details}}`)**: 400 `invalid_query`/`query_too_long`; 404 `document_not_found`; 409 `bm25_index_unavailable` / `dense_index_unavailable` / `hybrid_indexes_unavailable` (also stale); 403 `llm_disabled`, `reranker_disabled`, `mock_llm_forbidden`; 503 `llm_unavailable`, `llm_load_failed`, reranker unavailable (not silently mocked, `test_reranker_unavailable_is_503_not_mock`); 422 `validation_error`; 500 (e.g. invalid reranker scores). Probe confirmed 400/404/409/422.
- **Real/mock reporting**: `backends[]` lists the embedding backend (+ reranker in rerank mode) and the LLM when it ran, each with `kind` real|mock|unavailable.
- **Citation resolution**: citation → `evidence_id` (GET evidence → `source_text`) and → `document_id`+`chunk_id` (GET chunk). Probe: all 200; unknown evidence 404. `display_label` is built only from stored metadata (filename, section, pages).
- **Prompt injection**: evidence is delimited as untrusted; mock filters "ignore previous instructions" (`test_mock_conflict_and_injection`).

## 5. Implemented but not verified end-to-end

- **Real Qwen path through HTTP/frontend.** `HuggingFaceLLMGenerator` is only smoke-tested optionally (`test_optional_hf_llm_smoke`); Phase 2B validated real models separately. Real-model JSON-schema compliance, latency and `generation_error` rates via this endpoint are unobserved here.
- **`conflicting_evidence`**: reachable from the model output and kept as-is by `enforce_grounding`; exercised only by the mock's marker heuristic.
- **Stale evidence behaviour** in the QA response (`usable_evidence` drops stale/invalid; unit-tested, not exercised over HTTP).

## 6. Missing / unsupported / limits that shape the UI (important)

1. **No "partial answer" status.** `ClaimSupportStatus` has `partial`/`unsupported`, but `enforce_grounding` only ever emits `supported`; unsupported claims are **removed** and recorded only as free-text warnings (`"Removed unsupported claim: …"`, `"Rejected claim evidence_id: …"`). A partial presentation could only be inferred from those strings (fragile). Recommendation: do not invent a "partial" state; show a neutral "N claim(s) were removed by the backend" notice derived from warnings, labelled as inferred from warning text.
2. **Verification is structural only.** A claim is "supported" iff its cited evidence IDs are in the usable set and have stored citations. There is **no semantic entailment check** of claim vs evidence text in `/qa/answer` (token-overlap verification exists only in the agentic path). The UI must say "cites stored evidence", never "verified true".
3. **The `answer` string is raw model text.** Only `claims[]` are filtered; the answer prose is not checked against claims, so it may contain statements with no claim/citation. The UI should present the answer, and separately list the grounded claims, with an explicit note.
4. **Insufficient evidence is rarely retrieval-driven.** Dense retrieval returns nearest neighbours for any query, so a nonsense query still produced usable evidence and `status=answered` in the probe (mock LLM; a real LLM may abstain instead). Abstention in practice depends on the LLM, then on grounding enforcement. UI must not promise that unanswerable questions abstain.
5. **`evidence[]` is not only cited evidence.** It is the used evidence if any, else all usable evidence (e.g. after downgrade). Cited = `evidence_ids`/`citations`; the UI must mark the rest "retrieved, not cited".
6. **Index prerequisites are hard 409s.** The default mode `rerank` and `hybrid` need *both* BM25 and dense indexes for ≥1 target document. BM25-only documents cannot be asked about. No-index is an error, not `insufficient_evidence`.
7. **`display_label` uses 0-based physical indices** (probe: `"t.pdf — Page 1 — physical p. 0"`); printed `page_labels` are preferred when present. Page text shown beside it must be built from structured fields (as the Search UI does: 1-based, "physical page N") and the label should not be shown as the only page reference without a note. Not changing the backend is possible but the inconsistency should be recorded (Phase B finding, optional backend fix).
8. **Nearly all evidence is `valid_with_warnings`** in the probe (small PDF; the warning text on records was not examined here). The UI should expose per-evidence `validation_status` and `warnings` rather than hide them.
9. **Model loading blocks the request.** The LLM (and embedding/reranker) are constructed lazily inside the first `POST /qa/answer`; real Qwen load + generation can take tens of seconds on first call. There is no lock around `get_llm_generator`, so concurrent first requests can double-load (Phase F). Load failure → 503 (`llm_load_failed`/`llm_unavailable`). `GET /qa/model` reports `loaded` without loading and should be used for a pre-flight indicator.
10. **No request IDs per answer, no persistence of QA history, no cancellation.** Evidence/citation records are persisted (`EvidenceStore`) and resolvable later; answers are not.
11. **Rerank default is expensive** (cross-encoder on candidates); latency is in `*_duration_ms`.

## 7. Contract changes needed?

**None required for B2.** Everything needed (answer, status, claims, citations, evidence, backends, durations, errors, source resolution) exists. Optional, non-blocking backend improvements to record for a later phase: an explicit `dropped_claims` list (replace warning-string parsing), 1-based/clear physical page in `display_label`, and a lock around model construction (Phase F).

## 8. Proposed frontend behaviour (B2)

- **Panel** in the existing app (no new state libs), same patterns as Search: pure `qaView.ts`, `QaStore` with in-flight guard (duplicate submit ignored, stale result dropped), `components/QaPanel.tsx`, normalizers in `api.ts`.
- **Inputs**: question (empty/over-length validation), optional document scope (only documents recorded as having both BM25 and dense), retrieval mode `rerank`/`hybrid` (default rerank), evidence count. Pre-flight banner from `GET /qa/model` + `/system/backends` (real / MOCK / unavailable), and "model loads on first question" note when `loaded=false`.
- **States**: loading ("first answer may take a long time while models load"), then exactly one of
  - `answered` — "Answered (grounded on N cited evidence records)" + structural-check caveat,
  - `insufficient_evidence` — abstention view; shows reason (`llm_invoked=false` → "no usable evidence retrieved"),
  - `conflicting_evidence` — disclosed-conflict view,
  - `generation_error` — failure view with retry, evidence still inspectable,
  - error envelope → classified: unreachable / index-not-ready (409, link to pipeline) / model unavailable or disabled (503/403) / invalid (4xx) / server (5xx, retry).
- **Answer card**: answer text; claims list each with its citation chips (`display_label` + structured page text), status shown as "cites stored evidence" (the only real value is `supported`); warnings; removed-claim notice (inferred, labelled).
- **Evidence panel**: cited evidence first, then "retrieved, not cited"; per record: document name, section, page, `source_text`, validation status/warnings, retrieval method/ranks/scores. Citation chip ↔ evidence anchor; button to load the stored chunk (`GET chunks/{id}`) and compare text with `source_text` (reuse Search's source view).
- **Honest labelling**: MOCK/UNAVAILABLE banners from `backends[]`; per-stage durations; never "verified" wording; no confidence number.
- **Tests (B3)**: fixtures captured from the real app with mock backends (answered, insufficient no-LLM, generation_error via forced failure, 409, 400, 404, 422, 403, 503 where reproducible), normalizer tolerance, state-machine (duplicate submit, retry, reset), citation→evidence mapping, answer/claim/evidence separation, partial-removal notice, backend-kind banners.

## 9. Recommended B2 scope

Frontend only: `api.ts` additions (`answerQuestion`, `getQaModel`, `getEvidence`, normalizers), `qaView.ts`, `qaRunner.ts`, `components/QaPanel.tsx`, `App.tsx` mount, styles, tests + fixtures. No backend change. Defer Phase C/D navigation work.

## 10. Probe caveats

Mock LLM only; a 1-page PDF; embedding and reranker mock. Nothing here validates answer correctness, Qwen behaviour, or real abstention quality.
