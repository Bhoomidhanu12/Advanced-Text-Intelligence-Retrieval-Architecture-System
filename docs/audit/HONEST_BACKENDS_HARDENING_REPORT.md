# Honest Backends & Integration Hardening — Report

Date: 2026-12-18 · Scope: Phase 1 (Tasks 1–6) · Status: **implemented, tested, not committed.**
No Qdrant migration, model download, GPU use, training or frontend change was made.

## 1. Root causes

| # | Root cause | Evidence (before) |
|---|---|---|
| 1 | `get_embedding_backend()` caught `embedding_backend_unavailable` and returned `MockEmbeddingBackend` with only a log line. The **default** config requests `sentence_transformers`, so any host without the package silently ran random-hash vectors. | Default config + ST missing: dense build returned HTTP 200, `warnings: []`, model `mock/sentence-transformers/all-MiniLM-L6-v2`. |
| 2 | Reporting used configured labels. `/dense-index/stats` returned `embedding_backend=settings.embedding_backend`; hybrid/rerank/evidence/QA/agentic responses carried no backend info; `/api/qa/model` and agent `model_metadata` echoed settings. | Stats said `sentence_transformers` beside a `mock/…` model id. |
| 3 | Track B runner built `backend_mode` from `os.environ`, so a label could disagree with what ran; Track C/M8 runners were env-derived or hard-coded (`"hybrid+mock_dense"`). | `run_track_b_retrieval.py` `os.environ.get('EMBEDDING_BACKEND')`. |
| 4 | Model load errors in `SentenceTransformerBackend` were not wrapped in `AppError`. | Raw exception. |
| 5 | Orchestrator `run_retrieval` swallowed every non-budget `AppError`, and the outer handler turned the rest into `generation_error`. A missing/broken reranker or index inside the agent therefore ended as a misleading `insufficient_evidence` (200). | Code path in `orchestrator.py`. |
| 6 | No production guard for mock embedding/reranker (LLM already had one). | `reranker.py`, `embeddings.py`. |

## 2. Files changed

New: `backend/app/models/backend.py`, `backend/app/services/backend_status.py`, `backend/app/api/system.py`, `evaluation/runners/backend_labels.py`, tests `test_honest_backends.py` (25), `test_qa_rerank_integration.py` (21), `test_agentic_rerank_integration.py` (14).

Modified (app): `embeddings.py` (core fix), `dense_index.py`, `dense_retrieval.py`, `hybrid_retrieval.py`, `reranker.py`, `rerank_service.py`, `llm.py`, `qa_service.py`, `evidence_service.py`, `storage.py`, `agent/orchestrator.py`, `config.py` (+2 settings), `main.py`, `api/{dense,health,qa}.py`, `models/{retrieval,evidence,qa,agent}.py`.
Modified (eval): `run_track_b_retrieval.py`, `run_track_c_qa.py`, `run_m8_evidence_eval.py`.
Docs: `docs/IMPLEMENTATION_DECISIONS.md` (+5 rows). Pre-existing user edits in other files were left untouched.

## 3. Old vs new behaviour

| Situation | Old | New |
|---|---|---|
| Real embeddings requested, ST missing | Silent mock; 200, no warning | `UnavailableEmbeddingBackend`; dense build/search → **503 `embedding_backend_unavailable`** |
| Real model fails to load | Raw exception | **503 `embedding_model_load_failed`** (wrapped) |
| Unavailable backend caching | n/a | Not cached; installing the package recovers without restart |
| Delete / invalidate / stale check while unavailable | (worked, via mock) | Still works (identity kept, no embedding needed) |
| Re-chunk with existing dense index while unavailable | Rebuilt with mock | Not rebuilt; index left stale; warning added to document metadata |
| Hybrid under real config with a mock-built index | Served mock results | 409 stale (model id mismatch) or 503; never 200 |
| `APP_ENV=production` + mock embedding/reranker | Allowed | 403 `mock_embedding_forbidden` / `mock_reranker_forbidden` unless explicit override |
| `/dense-index/stats.embedding_backend` | Configured label | Effective (`mock`/`sentence_transformers`/`unavailable`) plus `configured_embedding_backend`, `backend_kind`, `backend_error` |
| Agent + reranker unavailable / NaN / index missing | 200 `insufficient_evidence` | 503 / 500 / 409 surfaced |
| Agent + LLM unavailable | 200 `generation_error`, no backend info | Same status (contract kept), `backends` lists `llm: unavailable` with error |
| QA no-evidence path | Reported configured `llm_backend` | `metadata.llm_invoked=false`, no `llm` in `backends` |
| Track B `backend_mode` | env label | Derived from live instances, e.g. `bm25=real;dense=mock;rerank=mock` or `…dense=st:<model>@<rev>…` |

Mock mode is unchanged and remains available via `EMBEDDING_BACKEND=mock` (tests, offline dev); it is always labelled `kind: "mock"`, `model_id` prefixed `mock/`.

## 4. API examples (captured with this host's real, unmocked default config)

`GET /api/system/backends` (no model loaded or downloaded by the probe):
```json
{"mode": "bm25=real;dense=unavailable;rerank=unavailable;llm=unavailable",
 "backends": [
  {"component":"embedding","kind":"unavailable","state":"unavailable","model_id":"sentence-transformers/all-MiniLM-L6-v2","error_code":"embedding_backend_unavailable","model_loaded":false,"identity_source":"configuration"},
  {"component":"reranker","kind":"unavailable","error_code":"reranker_backend_unavailable"},
  {"component":"llm","kind":"unavailable","error_code":"llm_backend_unavailable"}]}
```
`GET /api/health` → `"backend_kinds": {"embedding":"unavailable","reranker":"unavailable","llm":"unavailable"}`.
`POST /documents/{id}/dense-index` → `503 {"error":{"code":"embedding_backend_unavailable", …}}`.
`GET /dense-index/stats` → `embedding_backend:"unavailable"`, `configured_embedding_backend:"sentence_transformers"`.

Under test config (mock) a QA rerank response carries:
```json
"backends": [{"component":"embedding","kind":"mock","model_id":"mock/sentence-transformers/all-MiniLM-L6-v2","inference_succeeded":true},
             {"component":"reranker","kind":"mock","inference_succeeded":true},
             {"component":"llm","kind":"mock","model_id":"mock/Qwen/Qwen2.5-1.5B-Instruct","inference_succeeded":true}]
```
`inference_succeeded` is `null` until a call happens, `true`/`false` from recorded runtime outcomes (including post-hoc NaN / wrong-count rerank scores).

## 5. Evaluation runners

- `backend_labels.py`: `backend_mode()`, `classify_arm()`, `split_summary()`.
- Track B output now has `summary` (arms whose required backends are all real; BM25 is lexical and always eligible), `diagnostic_summary` (mock-backed, "non-production: not evidence of model quality"), `blocked_arms` (unavailable or errored; dense-build 503 is recorded, not asserted), `arm_backends`, `backends`, `real_benchmark_eligible`.
- Track C: `backend_mode`, `llm_backend`, `hf_inference_status` come from live LLM status (`completed` only if a real LLM actually inferred). M8: `backend_mode` derived.
- **Runners were not executed.** Existing `*_latest.json` and timestamped results are untouched (still `bm25=real;dense=mock;rerank=mock`).
- Caveat: a pre-existing Track B `summary` shape change: mock arms no longer appear under `summary`. Old result files keep the old shape.

## 6. Tests and results (`PYTHONDONTWRITEBYTECODE=1`, venv `backend/.venv`)

| Step | Command (from `backend/`) | Result |
|---|---|---|
| 1 Embedding/honest-backend | `pytest -q -p no:cacheprovider tests/test_honest_backends.py` | 25 passed |
| 2 Dense | `… tests/test_dense_retrieval.py` | 17 passed, 1 skipped |
| 3 Hybrid | `… tests/test_hybrid_retrieval.py` | 13 passed |
| 4 Rerank | `… tests/test_reranking.py tests/test_backend_stabilization.py` | 32 passed, 1 skipped |
| 5 QA | `… tests/test_grounded_qa.py tests/test_qa_rerank_integration.py` | 36 passed, 1 skipped |
| 6 Agentic | `… tests/test_agentic_verification.py tests/test_agentic_rerank_integration.py` | 51 passed |
| 7 Full backend | `pytest -q -p no:cacheprovider -rs` | **241 passed, 4 skipped** (baseline 181/4; +60 new, none removed or weakened) |
| 8 Track A | `backend\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider track_a/tests` (repo root) | 11 passed |

Skips (unchanged, environmental): ST ×2, transformers ×1, LiteParse native DLL ×1. The full backend and Track A runs were repeated after the final code edit (241/4 and 11).

## 7. Mock vs real verification

- Real **code path** exercised only with a fake `sentence_transformers` module (kind/identity/load-error handling); its vectors are test doubles, not model inference, and no test claims otherwise.
- No real embedding, reranker or LLM inference was run: `sentence-transformers`, `transformers`, `torch` are not installed here. `@pytest.mark.integration` tests still skip.
- Probe with default config proved: no 200 with mock vectors; stats/health/system endpoints report `unavailable`.

## 8. Remaining blockers / notes

1. Real inference unvalidated: needs Kaggle/Colab T4 (next phase, awaiting approval).
2. Windows Application Control still blocks LiteParse and rollup (`vite build`).
3. Frontend `api.ts` types not updated (fields are additive; UI does not yet display backend kinds).
4. `EvidenceRecord.reranker_model` is not populated in evidence (pre-existing; rerank ranks/scores are).
5. Missing LLM in the agent remains HTTP 200 `generation_error` (existing M10 contract) while `/api/qa/answer` returns 503; consider unifying later.
6. `docs/audit/PROJECT_API_INVENTORY.md` (user's untracked file) not edited; it lacks `GET /api/system/backends`.
7. Nothing was committed.
