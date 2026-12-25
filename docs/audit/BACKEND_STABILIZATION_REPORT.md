# Backend Stabilization Report

**Date:** 2026-12-18
**Scope:** M10 verification retries · M7 reranking invariants · isolated test environment · M7/M9/M10 + full regression
**Out of scope (not touched):** Qdrant, new models, GPU/ML dependencies, frontend, Track A training, silent mock-embedding fallback.

## 1. Result

| Item | Status |
|---|---|
| Isolated project-local test environment | **Verified** (existing `backend/.venv`; no installs performed) |
| M10 verification retry behaviour | **Fixed** + 8 tests |
| M7 reranking invariants | **Validated** (12 tests); **1 defect fixed** (non-finite scores) |
| M7 + M9 + M10 combined | **84 passed, 2 skipped, 0 failed** |
| Full backend regression | **181 passed, 4 skipped, 0 failed** |
| Track A fixture tests | 11 passed |

All figures come from the runs in section 4. Everything runs on **mock / structural backends**: this report validates contracts and control flow, **not** MiniLM, CrossEncoder or Qwen quality.

## 2. Baseline (before any change)

Command (from `backend/`): `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`

```text
161 passed, 4 skipped, 2 warnings in 18.40s
```

This matches `docs/audit/PROJECT_TEST_AND_VALIDATION_STATUS.md`. The 4 skips are the same before and after:

| Skipped test | Reason |
|---|---|
| `test_dense_retrieval.py::test_optional_sentence_transformers_integration` | `sentence_transformers` not installed |
| `test_reranking.py::test_optional_cross_encoder_integration` | `sentence_transformers` not installed |
| `test_grounded_qa.py::test_optional_hf_llm_smoke` | `transformers` not installed |
| `test_liteparse_adapter.py` real-OCR integration | LiteParse native DLL blocked by Windows Application Control policy |

## 3. Changes

### 3.1 M10: verification retries (defect)

**Defect.** `ClaimVerifier.verify_claims` (`backend/app/services/agent/claim_verifier.py`) looped over `max_attempts` but executed `break` on the first pass, so `AGENT_MAX_VERIFY_ATTEMPTS` (default 2; documented as "max verify attempts / claim") had no effect. It also silently truncated the claim list to `max_attempts × 50`. A claim with no verification record is later dropped by `_apply_verification_policy` ("Claim missing verification record"), so truncation silently lost claims. A verifier exception would propagate out of the orchestrator unhandled.

**Design.** The structural verifier is deterministic, so re-running it cannot change an outcome. Retries are therefore meaningful only when the verifier *raises* (transient backend fault, relevant for any future model-based verifier):

- A returned outcome (`supported`, `unsupported`, `contradicted`, …) is final and **never retried**.
- An exception is retried, up to `max_attempts` per claim.
- If all attempts raise, the claim is `unverifiable` with `attempts` and `error` set, and `evidence_ids_examined` is empty. It is **never** promoted to `supported` (fail closed).
- No claim truncation.
- `orchestrator._apply_verification_policy`: if no claim survives **and** a verifier fault occurred, the final status is `verification_failed` (previously a fault would have been indistinguishable from `insufficient_evidence`). The loop stops with `stopping_reason="verification_failed"` rather than regenerating (a regeneration cannot repair a verifier fault).

**Contract changes (additive only).** `ClaimVerificationRecord.attempts: int = 1` and `.error: str | None = None` (`backend/app/models/agent.py`). `AgenticFinalStatus.verification_failed` already existed. No endpoint, request model or other response field changed. `/api/qa/answer` (M9) is untouched.

### 3.2 M7: reranking (defect)

`RerankService.rerank_candidates` (`backend/app/services/rerank_service.py`) accepted non-finite scores. With a NaN, `sorted()` yields an arbitrary, input-dependent order that would be reported as a valid ranking. It now raises `AppError("reranker_inference_failed", status 500)`, consistent with the existing score-count-mismatch error.

### 3.3 Tests added

`backend/tests/test_backend_stabilization.py` (new file, 20 tests):

| Group | Tests |
|---|---|
| Verify retries (8) | transient failure recovers; exhaustion fails closed with exactly `max_attempts` calls; `max_attempts=1` means no retry; deterministic outcomes are never retried; retries isolated per claim with order preserved; no truncation at 120 claims; API: verifier outage → `verification_failed`, no claims/citations, 1 iteration, `attempts==2`; API: transient fault recovers and claim survives |
| M7 invariants (12) | contiguous `rerank_rank`/`rank`, scores sorted descending, `score_type="cross_encoder"`, mock model labelled `mock/`; output ⊆ input without duplicates (reranking cannot recover unretrieved chunks); `top_k` > candidates; all prior provenance, component ranks/scores and `contributing_retrievers` preserved; inputs not mutated; output independent of input order; ties break by `chunk_id`; score-count mismatch error; empty input and `top_k=0`; **non-finite scores rejected** (was red before the fix); `search()` clamps `candidate_top_k` to `reranker_max_candidates`, reports `reranker_backend`, empty-query 400 and disabled 403 |

### 3.4 Docs

- `docs/M10_AGENTIC_EVIDENCE_VERIFICATION.md`: clarified verify-attempt semantics.
- `docs/IMPLEMENTATION_DECISIONS.md`: 3 rows appended (existing uncommitted edits by the user preserved).

## 4. Test environment and commands

**Environment.** `backend/.venv` (gitignored): Python 3.12.10, `include-system-site-packages = false`. System Python lacks `rank_bm25`, so the venv is required. Key packages: fastapi 0.168.1, pydantic 2.14.4, pydantic-settings 2.16.4, numpy 2.5.5, rank-bm25 0.2.2, pymupdf 2.2, pytest 9.2.0, httpx 0.29.0. **Not installed:** torch, transformers, sentence-transformers. Also present beyond `requirements.txt`: `liteparse 2.25.0`, `pymupdf_layout`, `pymupdf4llm` (LiteParse native layer is blocked on this host). `conftest.py` forces `EMBEDDING_BACKEND/RERANKER_BACKEND/LLM_BACKEND=mock` and `AGENT_VERIFIER_BACKEND=structural`.

All commands run from `backend/` unless noted (`-p no:cacheprovider` avoids writing `.pytest_cache`):

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_reranking.py` | 12 passed, 1 skipped |
| `... tests/test_grounded_qa.py` | 15 passed, 1 skipped |
| `... tests/test_agentic_verification.py` | 37 passed |
| `... tests/test_backend_stabilization.py` | 20 passed |
| `... tests/test_reranking.py tests/test_grounded_qa.py tests/test_agentic_verification.py tests/test_backend_stabilization.py` | **84 passed, 2 skipped** |
| `... -m pytest -q -p no:cacheprovider` (full) | **181 passed, 4 skipped, 2 warnings** |
| from repo root: `backend\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider track_a/tests` | 11 passed |

Delta vs baseline: **+20 passed, 0 failed, same 4 skips.** The test-first check for the NaN guard failed as expected before the fix (`DID NOT RAISE AppError`) and passes after.

Warnings (pre-existing, unchanged): Starlette `httpx` TestClient deprecation; `fitz` import deprecation.

## 5. Unresolved blockers and findings (not fixed, by scope)

| # | Finding | Severity | Notes |
|---|---|---|---|
| 1 | **Silent mock-embedding fallback** in `get_embedding_backend()` (`embeddings.py`) when sentence-transformers is missing | **High** (honesty) | Explicitly deferred to the next milestone. Until fixed, dense/hybrid/rerank numbers from a host without the package are mock-contaminated. Check `model_id` prefix `mock/`. |
| 2 | **RRF rank is not preserved after rerank.** `rerank_candidates` overwrites `rank`/`score`/`score_type`; `hybrid_score` and component ranks survive but the fused *rank* does not (no `hybrid_rank` field exists) | Medium | Violates the "preserve original ranks" rule only partially (derivable from `hybrid_score`). Proposed fix: additive optional `RetrievalHit.hybrid_rank`, set in `rrf.py`, carried by rerank and M8 evidence. Needs approval since it touches the frozen-ish contract. |
| 3 | **No real-model validation exists.** Reranker, embeddings and Qwen paths are exercised only by mocks; 3 integration tests skip | **High** (validation gap) | Next milestone (Kaggle T4). Nothing here validates model quality. |
| 4 | LiteParse native DLL blocked on this Windows host | Low | OCR claims remain unsupported. |
| 5 | The structural verifier is token overlap, not NLI. The retry logic is exercised via injected faults only; no current verifier raises in practice | Info | Retry matters once a model-based verifier is added. |
| 6 | `docs/00_PROJECT_STATUS.md` still says implementation is "PROHIBITED" | Medium (docs) | Separate documentation-only task, not done here. |
| 7 | Frontend build status unknown; no frontend tests | Medium | Out of scope. |

## 6. Acceptance checklist

- [x] M10 retry behaviour fixed and covered by unit + API tests
- [x] M7 invariants validated by tests; defect found, fixed, test-first
- [x] Isolated project-local environment confirmed (no system site-packages, no ML packages)
- [x] M7, M9, M10 and combined runs executed; counts recorded above
- [x] Full backend suite green (181 passed / 4 skipped / 0 failed); Track A 11 passed
- [x] Only additive contract changes; `/api/search` and `/api/qa/answer` unchanged
- [x] No Qdrant, no new models, no GPU dependency, no installs, no frontend or training work
- [ ] Real-model validation: **not done** (next milestone)
- [ ] Silent mock-embedding fallback: **not fixed** (next milestone)
