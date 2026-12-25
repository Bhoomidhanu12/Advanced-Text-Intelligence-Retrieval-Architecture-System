# Phase 2C — Full-Stack Integration Audit (read-only)

Date 2026-12-18 · Repo HEAD `2a64446` plus uncommitted Phase 1 / 2B work · Scope: React/Vite frontend ↔ FastAPI backend ↔ AI pipeline.
Reconciled 2026-12-18 (see §0). Method: code reading with line references, plus one read-only runtime probe (temp data dir, **default config, no mocks**, no installs, no model loading, no GPU, no test-split data). The only file created is this report.

Terms: **Implemented** = code exists. **Configured** = real-model default config + dependencies declared/installed. **Tested** = automated test exists and passes (mock unless stated). **Connected** = reachable from the React UI.

## 0. Reconciliation (2026-12-18)

This section supersedes any older sentence below that says real-model validation has not happened.

**Phase 2B real-model validation (reported by the project owner; the results JSON is not in this repository, so this audit has not independently verified it).** On 2026-12-18 the Phase 2B Kaggle T4 run completed through the notebook integration harness:

| Component | Result |
|---|---|
| BM25 | real |
| Dense embeddings | real |
| CrossEncoder | real |
| Qwen LLM | real |
| Automated checks | **108 PASS, 0 FAIL, 0 BLOCKED** |
| Held-out test split | untouched |
| Human review | skipped |

Two different things must not be conflated:

| | Scope | Status |
|---|---|---|
| **(1) Phase 2B harness validation** | The notebook drives project backend code (adapters, services) with real models on a T4, on the dev split (13 questions). | **Completed** (as reported above). Automated checks only; human review skipped, so answer quality is not assessed. |
| **(2) Full React → FastAPI → real-model application validation** | A user acting in the UI, HTTP requests through the running FastAPI app, real models behind it. | **Not done. Incomplete.** The UI calls 5 of 38 endpoints and none touch AI (§2), and the harness did not exercise the HTTP layer or the frontend. |

The full-stack application has **not** passed real-model validation. Nothing here claims STAIR reproduction or benchmark quality.

**The 67% below is implementation completeness (code built, configured, tested, connected), not production readiness.** The rubric is unchanged and not re-weighted.

**Verdicts unchanged:** full stack **NOT READY**; backend **READY WITH GAPS**.

**P0 error handling — done in this reconciliation pass.** Missing connection #4 is fixed in the backend: `backend/app/errors.py` now registers handlers for validation (422), framework HTTP errors (404/405) and unexpected exceptions (500), all in the `{error:{code,message,details}}` envelope; `main.py` calls `register_exception_handlers`. 422 keeps field and message but never echoes submitted input; 500 is generic with a `request_id` and the traceback is logged server-side only. Tests: `backend/tests/test_error_handling.py` (15). Successful response contracts are unchanged. Limitation: Starlette's outermost server-error layer sends the 500 body, and CORS headers may be absent on it (not verified). Where §3/§4/§6/§7 below still list the 422/500 envelope as open, it is now fixed.

## 1. Executive status

**Verdict: NOT READY (full-stack)** for end-to-end, user-facing AI workflows. The backend API is **READY WITH GAPS** on its own.

The frontend is the M0/M1 PDF library only. It calls **5 of 38** backend endpoints (13%) and none of them touch chunking, indexing, retrieval, reranking, QA, agents or backend status. No user action in the UI can invoke Qwen, MiniLM or the cross-encoder.

### Completion calculation (my rubric, stated so it can be challenged)
13 workflows × 4 dimensions (Implemented, Configured, Tested, Connected). Each dimension scores 1 (yes), 0.5 (partly) or 0. Maximum 52.

| # | Workflow | I | C | T | U | Score | Why |
|---|---|---|---|---|---|---|---|
| 1 | Upload PDF | 1 | 1 | 1 | 1 | 4 | `api.ts:43`, `App.tsx:32-45`; backend tests |
| 2 | List / delete documents | 1 | 1 | 1 | 1 | 4 | `api.ts:34,49` |
| 3 | Parse + hierarchy | 1 | 1 | 1 | 1 | 4 | `api.ts:70`; response keys verified by probe |
| 4 | Chunking | 1 | 1 | 1 | 0 | 3 | `structure.py:136`; no UI call |
| 5 | BM25 index + search | 1 | 1 | 1 | 0 | 3 | `retrieval.py:44,52`; no UI call |
| 6 | Dense index + search | 1 | 0.5 | 0.5 | 0 | 2 | real deps optional (`requirements.txt:9-11`); tested with mocks; real models exercised in the Phase 2B notebook harness only (reported); not through the HTTP app or UI |
| 7 | Hybrid / RRF | 1 | 0.5 | 0.5 | 0 | 2 | same |
| 8 | Cross-encoder rerank | 1 | 0.5 | 0.5 | 0 | 2 | same |
| 9 | Evidence + citations | 1 | 1 | 1 | 0 | 3 | deterministic code; no UI |
| 10 | Qwen grounded QA + abstention | 1 | 0.5 | 0.5 | 0 | 2 | mock-tested; Qwen exercised in the Phase 2B harness only (reported), not via the HTTP app |
| 11 | Agentic QA | 1 | 0.5 | 0.5 | 0 | 2 | same |
| 12 | Backend-status visibility | 1 | 1 | 1 | 0 | 3 | endpoint + `/health.backend_kinds` exist; UI ignores them |
| 13 | Deployment / ops / reproducibility | 0.5 | 0.5 | 0 | 0 | 1 | no Docker/CI, unpinned deps, basic logging |
| | **Total** | | | | | **35 / 52 = 67%** | |

Read the 67% as **implementation completeness, not production readiness** (backend code is mostly built). The rubric is unchanged by the Phase 2B result. Other cuts of the same data:
- **Connected to the UI: 3 of 13 workflows (23%)** (only #1-3).
- **Real-model validation:** (1) through the Phase 2B notebook harness, #6-11 were exercised on a T4 (reported: 108 PASS / 0 FAIL / 0 BLOCKED, dev split, no human review); (2) **through the full React → FastAPI → real-model application: 0 of 6 AI workflows.** The score above was not raised for (1).

## 2. Frontend-to-backend integration matrix

All backend routes are mounted under `/api` (`main.py:51-60`). Frontend calls use relative `/api/...` paths (`api.ts`).

| Endpoint group (backend file:line) | Count | Used by frontend? | Evidence |
|---|---|---|---|
| `GET /health` (`health.py:14`) | 1 | **Yes** (status, version, profile only) | `api.ts:28`, `App.tsx:86-88` |
| `POST/GET /documents`, `GET /{id}`, `DELETE /{id}` (`documents.py:30,71,89,94`) | 4 | **3 of 4** (not `GET /{id}`) | `api.ts:34,43,49` |
| `POST/GET /{id}/parse`, `GET /{id}/pages/{n}/text`, `GET /parser/status` (`parsing.py:27,60,66,84`) | 4 | **1 of 4** (`POST parse`) | `api.ts:70` |
| structure/sections/chunks (`structure.py:94,102,125,136,193,209,219`) | 7 | **No** | no calls in `frontend/src` |
| BM25 index + `POST /search` (`retrieval.py:44,52,102,147,161`) | 5 | **No** | |
| Dense (`dense.py:45,53,103,151,165`) | 5 | **No** | |
| `POST /search/hybrid` (`hybrid.py:44`) | 1 | **No** | |
| `POST /search/rerank` (`rerank.py:44`) | 1 | **No** | |
| Evidence/citations (`evidence.py:59,73,86,103`) | 4 | **No** | |
| QA / agentic (`qa.py:85,99,113,142,150`) | 5 | **No** | |
| `GET /system/backends` (`system.py:14`) | 1 | **No** | no reference in `frontend/src` |
| **Total** | **38** | **5 (13%)** | `grep` of `frontend/src` shows only `api.ts:28,34,43,49,70` |

Contract checks (probe, default config):
- `GET /documents` returns `{documents, count}` and item keys exactly match `DocumentSummary` in `api.ts:1-9` (`models/documents.py:45-52`). PASS.
- `POST /documents` returns `DocumentMetadata` (superset of the frontend type). PASS.
- `POST /parse` returns every field the `ParseResult` type uses (`api.ts:53-67`). PASS.
- The `Health` type (`api.ts:11-16`) omits `env` and `backend_kinds`, so the UI cannot show them even though `/health` returns them.

## 3. Workflow-by-workflow findings

| Workflow | Status | Findings |
|---|---|---|
| **Upload → store** | Implemented, Tested, **Connected** | `documents.py:30-68`: whole body read into memory (`:39`) before the size check (`validation.py:31`); bytes are saved first, then validated, then deleted on failure. A 51 MB upload returned 413 `file_too_large` and left no document (probe). Non-PDF → 400 `invalid_pdf_magic`. |
| **Parse → hierarchy** | Implemented, Tested, **Connected** | Real PyMuPDF path, works from the UI. Parse button exists; there is no follow-up step. |
| **Chunk → BM25 → dense index** | Implemented, Tested | **No UI trigger and no automatic chaining.** After upload+parse the UI offers nothing further, so a user can never reach a searchable state. `DocumentSummary` omits `chunk_status`, `index_status`, `dense_index_status` (`models/documents.py:45-52` vs `:36-39`), so even a pipeline-status column is impossible without a contract change. |
| **Search (BM25 / dense / hybrid / rerank)** | Implemented, Tested (mock) | No search UI. Under default config the dense step would return 503 `embedding_backend_unavailable` here (deps absent); the probe hit 404 `chunks_not_found` first because chunks were not built. |
| **Evidence + citations** | Implemented, Tested | Backend-built citations; no UI display. |
| **Qwen QA / abstention** | Implemented, Tested (mock) | No UI. `QAAnswerRequest.retrieval_mode` defaults to `rerank` (`models/qa.py`), so the first real call needs all three models. |
| **Agentic QA** | Implemented, Tested (mock) | No UI; traces readable only by raw API (`qa.py:142`). |
| **Backend status** | Implemented, Tested | Probe: `/api/health` → `backend_kinds` all `unavailable`; `/api/system/backends` agrees. Correct and honest, but invisible to the UI (`App.tsx:86-88` prints status/version/profile only). A future UI would show no mock/real label unless wired. |
| **Errors** | Partly | Backend `AppError` envelope matches `readError` (`api.ts:18-25`). At audit time FastAPI 422s used `{"detail": [...]}` so `readError` fell back to `statusText`. **Fixed (§0):** 422/404/405/500 now use the envelope (`errors.py`, `main.py:50`), and `readError` receives a useful message with no frontend change. |
| **CORS** | OK for dev | `config.py:167-172` allows only `localhost/127.0.0.1:5173`; probe: `localhost:5173` → 200 with ACAO, unknown origin → 400. `allow_credentials=True` with an explicit list is acceptable (`main.py:44-48`). In dev the UI uses the Vite proxy (`vite.config.ts:8`), so CORS is not exercised. |

## 4. Broken or missing connections

1. **No UI path beyond parse** (chunk, index, search, QA, agentic, evidence, citations) — `App.tsx` has Upload/Refresh/Parse/Delete only.
2. **Backend status never shown** (`/system/backends`, `/health.backend_kinds`) — a future AI UI could not label mock vs real.
3. **List summary lacks pipeline status fields** (`models/documents.py:45-52`).
4. ~~422/500 responses are not in the envelope~~ **Fixed in §0** (backend). The frontend `Health` type and message display are still untouched.
5. **API base is hard-wired**: relative `/api` (`api.ts`), proxy target `http://127.0.0.1:8000` (`vite.config.ts:8`), no `VITE_*` variable; the production build has no server for `dist/` (FastAPI does not serve it).
6. `README.md:5` still says "Current milestone: M0 + M1"; `docs/00_PROJECT_STATUS.md` still says "no application implementation authorized" — documentation contradicts the code.
7. Real-model validation has run only through the Phase 2B notebook harness (reported, dev split, no human review). **Full-stack validation (React → FastAPI → real models) has not happened.**

## 5. Security and deployment risks

| # | Risk | Evidence | Severity |
|---|---|---|---|
| S1 | **No authentication/authorization** on any endpoint (including `DELETE /documents/{id}`, evidence, agent traces). Safe only on localhost. | `main.py` (no dependency); `README.md` quick start binds `127.0.0.1`; `config.py:28` | P0 before any non-local deployment |
| S2 | Uploads fully buffered in memory before size check; many concurrent 50 MB uploads exhaust RAM. | `documents.py:39`, `validation.py:31` | P1 |
| S3 | Metadata/JSON writes are not atomic and unlocked; concurrent requests or a crash can leave partial JSON. | `storage.py:79-82` | P1 |
| S4 | Model singletons have no lock; concurrent first requests can double-load a model (GPU OOM risk). | `embeddings.py:319,349`, `llm.py:231`, `reranker.py:120`; no `Lock` anywhere in `backend/app` | P1 |
| S5 | `data_dir` and `.env` resolve relative to the current working directory, so behaviour changes by launch directory. | `config.py:21,166` | P1 |
| S6 | No Dockerfile, compose, CI or deployment config in the repo (only `track_a/configs/paper_defaults.yaml`). | file search | P1 |
| S7 | Python deps unpinned (`>=`) with no lockfile; ML packages commented out, so default (real) config cannot run after `pip install -r requirements.txt`. | `requirements.txt:1-11` | P1 |
| S8 | `.env.example` documents 8 of ~61 settings (models, backends, agent, rerank missing). | `.env.example` | P2 |
| S9 | Logging: stdout formatter only; no request IDs, no access log config, no redaction policy. User queries are logged only as lengths (hybrid) but QA content is stored in traces. | `logging_config.py`, `hybrid.py:46-53` | P2 |
| S10 | No frontend tests or lint; `npm run build` = `tsc --noEmit && vite build` (`package.json:8`); `vite build` could not run on this host (Application Control blocked rollup's native binary), so the production bundle is unverified here. `tsc --noEmit` passed earlier. | `package.json`, Phase 0 notes | P2 |
| S11 | Uploaded document text and evidence persist unencrypted under `data/`; deletion invalidates indexes but traces are retained as stale. | `storage.py`, traces | P2 (privacy, document in policy) |

## 6. Prioritized fixes

**P0**
1. Add a user path from "uploaded" to "answerable": either chain parse → chunk → BM25 → dense in one backend job endpoint with status, or add explicit UI steps. (Missing connection #1, #3)
2. Surface effective backends in the UI (banner from `/api/system/backends`; per-answer `backends` list; red state when mock/unavailable). Never present mock output as AI. (#2)
3. Full-stack real-model validation (running FastAPI with real backends on a T4, driven over HTTP and then the UI). Harness validation is done (§0); this remains open and depends on #1-2.
4. ~~Add `RequestValidationError` and generic exception handlers~~ **DONE** (§0).
5. Decide the deployment boundary: keep localhost-only (documented), or add auth before any exposure (S1).

**P1**
6. Extend `DocumentSummary` with `parse_status`, `chunk_status`, `index_status`, `dense_index_status`, counts (additive).
7. Search UI (mode selector: BM25/dense/hybrid/rerank, showing original ranks, section path, page labels).
8. QA UI with citations, abstention states, warnings, model/backends; agentic UI with trace view.
9. Configurable API base / reverse-proxy recipe; serve `dist/` or document the proxy.
10. Dockerfile(s) + compose, pinned `requirements.lock`, optional-ML extras file, CI running backend + Track A tests and `tsc`.
11. Atomic writes + file locks; singleton load locks; cwd-independent `DATA_DIR` default (S3-S5).
12. Streamed upload size enforcement (S2).

**P2**
13. Refresh README/status docs; complete `.env.example`; request-ID logging; frontend tests; verify `vite build` on a permitted host; privacy note for `data/`.

## 7. Recommended implementation order (Phase 2C)

1. ~~Error-envelope handlers~~ done (backend); `readError` needs no change.
2. `DocumentSummary` pipeline-status fields + `Health` type with `backend_kinds` (contract first, additive).
3. Backend-status banner (`/api/system/backends`) — honesty before features.
4. Process-document flow (job endpoint or sequential UI steps) with visible states.
5. Search UI.
6. Grounded QA UI (citations, abstention, backends).
7. Agentic UI + trace viewer.
8. Ops: configurable base URL, Docker/compose, pinned deps, CI, atomic/locked storage.
9. Save the Phase 2B results JSON into the repo (not yet present), then update README/status claims, keeping harness vs full-stack validation distinct.

## 8. Not assessed
This audit ran no real-model inference, GPU, installs, `vite build`, held-out test split, or load/security testing, and did not verify the reported Phase 2B results file. Browser rendering was not exercised; the 500 shape is now covered by tests (§0). The probe used the default (real) configuration, which correctly reported all three AI backends as `unavailable` on this host.

## Verdict
**NOT READY** (full-stack). Backend: **READY WITH GAPS**. The UI is wired to 13% of the API and to none of the AI pipeline. Real models passed the Phase 2B notebook harness (reported), but the full-stack application has not been validated with real models. The 67% is implementation completeness, not production readiness.
