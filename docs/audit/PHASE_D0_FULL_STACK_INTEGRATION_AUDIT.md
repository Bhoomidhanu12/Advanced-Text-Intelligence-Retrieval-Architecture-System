# Phase D0 — Full-stack integration audit

Date: 2026-12-20. Read-only audit: no application source, tests, dependencies, evaluation protocols or protected documents were changed; this report is the only new file. Nothing was staged, committed or pushed.
Scope is Track B/Track C (React → FastAPI → retrieval → QA → agent). Track A (STAIR/SearchTome) is kept separate and is not assessed beyond its test count.
Method: source inspection, the existing automated suites run in this checkout, and the browser checks done earlier in this session (Phase C2 and layout regression). Old audit statements were re-checked against current source where noted. The held-out test split was not opened; only split counts and file keys were read.

## 1. Executive verdict

**READY WITH GAPS, for one purpose only: a local, single-user, mock-backend functional demo on localhost.**

**NOT READY** for any of: real-model quality claims, a real-model React → FastAPI run, multi-user or networked use, or deployment. None of the evidence required for those exists in this repository.

The reasons, in order of weight:
1. No real model (MiniLM, CrossEncoder, Qwen) has ever executed through this application. The packages are not installed here, and no Kaggle or real-run results are in the repo (section 3).
2. There is no authentication, user isolation or hardening (section 5).
3. The recorded evaluation is mock-contaminated and was reported on the test split (section 7).

## 2. Workflow matrix

Legend: **Impl** implemented · **Cfg** configurable · **Auto** automated tests · **Browser** browser-tested (mock backends) · **Real** real-model-tested.
"Browser" means evidence I have from this session (agentic panel, source-path inspector, backend status panel, document table at 320/375/768 px). Anything else marked "not re-run" was built in earlier phases and **was not re-exercised in a browser during this audit**.

| # | Workflow | Impl | Cfg | Auto | Browser | Real | Notes / limitations |
|---|---|---|---|---|---|---|---|
| A | Upload PDF | yes (`api/documents.py`) | size/page limits | yes | not re-run | n/a | whole upload read into memory before the size check (H1) |
| B | Parse | yes (PyMuPDF `existing`) | `PDF_PARSER_BACKEND` | yes | not re-run | n/a | LiteParse/OCR path exists but native module is blocked here (skip) |
| C | Chunk | yes (`section_aware_v1`) | size/overlap | yes | not re-run | n/a | |
| D | BM25 index | yes (`rank-bm25`) | k1/b | yes | not re-run | **yes, genuinely real** | the only fully real retrieval component; M11 Track B pilot used it |
| E | Dense index | yes | embedding backend | yes (mock vectors) | not re-run | **no** | `sentence_transformers` not installed; test skipped |
| F | Search BM25 | yes | | yes | not re-run | yes | |
| G | Search dense | yes | | yes (mock) | not re-run | **no** | |
| H | Hybrid RRF | yes (k=60) | | yes | not re-run | **no** (dense half is mock in every recorded run) | |
| I | Hybrid + CrossEncoder | yes | `RERANKER_*` | yes (mock) | agent rerank fixture only | **no** | |
| J | Grounded QA | yes | `LLM_*` | yes (mock LLM) | not re-run | **no** | |
| K | Citation/evidence inspection | yes | | yes | **yes** (agent panel: citation → evidence → chunk) | n/a (no model) | stale/invalid states handled in UI |
| L | Agentic QA | yes (bounded, deterministic) | `AGENT_*` | yes | **yes** (C2 + regression) | **no** | one synchronous request; no progress, no cancel |
| M | Saved trace inspection | yes (`GET /qa/agentic/{id}`) | | yes | **yes** (timeline rendered from trace) | n/a | IDs only; no list endpoint; failed runs leave no trace |
| N | Error handling / recovery | yes (envelope, redaction, UI classes) | | yes (409/403/400/404/422/network fixtures) | partly (not every error rendered live) | n/a | 5xx path generic; no retry/backoff policy beyond UI Retry buttons |
| O | Responsive UI / backend status | yes | | static layout tests only | **yes** (320/375/768, status panel visible) | n/a | |

## 3. Real vs mock matrix

| Component | Unit/fixture tests | Mock-backend browser | Phase 2B Kaggle harness | Real React→FastAPI→model |
|---|---|---|---|---|
| BM25 (rank-bm25) | real | real | n/a | **real** (CPU, no model) |
| Sentence-Transformers MiniLM | mock vectors | mock | **not run** | **not run** |
| CrossEncoder MS-MARCO | mock | mock | **not run** | **not run** |
| Qwen2.5-1.5B-Instruct | mock generator (deterministic quote) | mock | **not run** | **not run** |
| Agentic orchestrator | real code, deterministic rules, mock LLM | real code | not run | n/a (it does not use a model for planning) |
| Claim verifier | real code (lexical overlap) | real | n/a | n/a |
| OCR (LiteParse/OCRia-nano) | MagicMock; native test **skipped (Application Control blocks the DLL)** | not used | not run | **not run** |

- **Category 3 (Phase 2B) is an offline-validated harness, not a result.** `notebooks/PHASE2_INTEGRATION_AUDIT.md` (Phase 2B addendum) records the adapter tests and a mock dry run ("99 PASS, 0 FAIL, 4 BLOCKED compat checks") and marks the transformers/sentence-transformers compatibility, Qwen JSON behaviour and revision pinning as **BLOCKED until run on Kaggle**. No Kaggle output exists in the repository. So Phase 2B did not demonstrate real inference, and even a passing Kaggle run would not be category 4.
- **Category 4 has not started.** `torch`, `transformers` and `sentence_transformers` are not importable in this environment (verified), so the real backends here would return 503 or be skipped.
- The hardware probe records `model_load_time: not_measured_no_hf` and `qa_generation_latency: not_measured_no_hf`.
- Mock behaviour must not be read as quality: the mock LLM quotes its evidence, and the lexical verifier then passes it. The nonsense query "zzzqqq xylophone" returns `answered` / `all_claims_verified` in the captured C2 fixture (risk R1 from the C1 audit, re-confirmed).

## 4. Test and check results (run in this checkout)

| Suite | Result |
|---|---|
| Backend `pytest` (mock backends forced by `conftest.py`) | **303 passed, 4 skipped, 0 failed**, 2 warnings, ~26 s |
| Backend skips (all environmental) | `sentence_transformers` missing (dense, rerank real tests); `transformers` missing (Qwen test); LiteParse native DLL blocked by Application Control |
| Frontend `npm test` | **251 passed, 0 failed** |
| Frontend typecheck (`tsc --noEmit`, `tsc -p tsconfig.test.json`) | clean |
| Frontend `npm run build` | succeeds |
| Track A `pytest track_a/tests` | 11 passed (fixture/trie/metrics only; not a STAIR reproduction) |
| Browser (headless Chrome, real FastAPI + Vite, mock backends) | agentic run, claims/evidence split, timeline, source inspector, 320/375/768 px layout: passed (this session) |

Not measured: code coverage; any real-model latency or VRAM; concurrent load.
Stale documents: `README.md` still says "Current milestone: M0 + M1" and `docs/audit/PROJECT_TEST_AND_VALIDATION_STATUS.md` (161 tests, "no frontend suite") predates the current 303 + 251. Do not use them for status.

## 5. Defects and gaps (verified against current source)

### Critical
- **C-1. No real-model end-to-end validation exists** (section 3). Every claim about answer quality, latency, memory fit on a T4, `torch_dtype` / transformers-5 compatibility and Qwen JSON reliability is unverified.

### High
- **H-1. Upload memory/disk exposure.** `upload_document` does `data = await file.read()` with no cap, then `store.save_new(...)` writes it to disk, and only then `validate_pdf_bytes` checks `max_upload_bytes` (`api/documents.py`, `services/validation.py`). An oversize file is fully buffered and written before rejection.
- **H-2. No authentication, authorization or tenant isolation.** Any client that can reach the port can list, read, upload and delete every document and read every trace and evidence record. CORS is limited to the two localhost origins, but that does not protect against non-browser clients. Default bind is 127.0.0.1, which is the only control.
- **H-3. No concurrency control.** In the files inspected there are no locks around lazy model construction (`llm.py`, `embeddings.py`, `reranker.py` use module globals) and no atomic-write pattern for JSON/metadata stores (no `os.replace`/temp-file writes found). Endpoints are sync `def`, so FastAPI runs them in a thread pool and two agentic requests can race on model load or on shared stores. Not tested.
- **H-4. Timeouts are advisory.** `agent_timeout_seconds` (default 120) is checked only between steps; it cannot interrupt a model load or a generation. The request is one blocking HTTP call with no cancel, so a stuck real-model call holds a worker thread, and browser/proxy timeouts are undefined. In the UI "Stop waiting" abandons only the response.

### Medium
- **M-1. Launch-directory assumptions.** `data_dir` defaults to the relative path `data` and `.env` is read from the CWD (`config.py`). Starting the server from another directory silently creates a second, empty data store. (`backend/data/` exists from running inside `backend/`.)
- **M-2. Frontend has no deployment path.** The client uses relative `/api` URLs with no configurable base (no `VITE_*` use), relying on the Vite dev proxy. There is no production static serving, reverse-proxy config, Dockerfile or compose file in the repo.
- **M-3. Verification and conflict logic are lexical and marker-keyed.** The claim verifier is token overlap; `claim_verifier.py` and `evidence_assessor.py` detect conflict only through the literal strings `conflict_marker_a/b` (and `gap_analyzer.py` appends ` conflict_marker` to queries). Real-world contradictions are not detected by the assessor or verifier; `conflicting_evidence` arises mostly from model output. The UI states the lexical limitation but cannot fix it.
- **M-4. Failures leave no record.** Backend failures (409/403/503/5xx) abort before the trace is saved, so there is no execution id; `verification_summaries` and the stage timings are last-pass only; planned-but-skipped actions are not recorded.
- **M-5. Documents deleted or re-processed after a run.** Traces and evidence are marked stale rather than removed; the UI reports 404/stale in the source-path steps. Cleanup of orphaned traces/evidence files is not implemented in the paths I read.
- **M-6. Reproducibility.** Model revisions are unpinned by default; evaluation result files carry no git commit or corpus hash (`git_commit` and `corpus_hash` are absent from `track_b/track_c/m8_latest.json`).

### Low / informational
- Mock backends are clearly labelled in the UI and in `backends[]`; the Phase B/C views never show "verified" without the lexical qualifier.
- Redaction of paths in error messages exists (`redaction.py`, `errors.py`) and is applied at the response boundary; 500s are generic. Path-traversal checks exist on document, execution and evidence ids; trace and evidence ids are validated before use. Upload filename is sanitized and never used as a path.
- The agentic `max_iterations` ceiling defect found in C1 is fixed in commit `339304a` and has regression tests.

## 6. Security and deployment readiness

| Area | Status |
|---|---|
| Authentication / authorization | **absent** |
| Tenant / document isolation | **absent** (single shared namespace) |
| Transport security | none in repo; localhost HTTP only |
| Upload hardening | magic-byte, PyMuPDF open, encrypted/page-count/size checks exist, but size is enforced late (H-1); no rate limit; no antivirus/sandbox for the parser |
| Input validation | Pydantic bounds on request fields; query length caps; id sanitation |
| Secrets | none required (public models); `.env` is git-ignored; `.env.example` exists at repo root |
| Logging | configured; redaction at the error boundary; no audit log of who did what |
| Rate limiting / quotas | none |
| Dependency / supply chain | unaudited; models download from Hugging Face at first use, unpinned; MS-MARCO CrossEncoder weights have research-oriented terms; the repo has no LICENSE |
| Deployment artefacts | none (no container, process manager, health-based orchestration, static hosting) |
| Backups / retention | filesystem only under `data/`; no retention policy |

**Production readiness is not claimed.** The prerequisites (auth, isolation, security review, deployment evidence, real-model validation) are all absent.

## 7. Evaluation audit

- **Dataset provenance.** `pilot_questions_v1` is project-authored: 5 PDFs and 25 questions marked `human_reviewed`, with `label_source` recorded. It is a pilot, not an independent benchmark.
- **Dev/test split.** The split index lists 13 dev / 12 test questions and states no near-duplicates across splits. The Phase 2B harness enforces dev-only (`assert_dev_only`) unless frozen. **However, the recorded M11 results (`track_b_latest`, `track_c_latest`) were produced on the `test` split (`split: test`, n = 11 answerable / 12 questions).** The test split was therefore already consumed for reporting before any frozen configuration; any further tuning must not use it, and this audit did not open it.
- **Retrieval metrics.** Recall@k, MRR@10 and nDCG@10 with bootstrap CIs exist. Recorded run mode: `bm25=real;dense=mock;rerank=mock`, so only the BM25 row is real; the hybrid and rerank rows are contaminated by mock dense/rerank and the report says so. n = 11, descriptive only.
- **Grounded answer evaluation.** Track C recorded `llm_backend: mock`, `hf_inference_status: not_run_mock_only`; human correctness review is "pending". Citation validity is measured syntactically (M8: extraction, citation construction, integrity all 1.0), and semantic support is explicitly not measured.
- **Abstention.** Only 1 unanswerable question on dev (and 1 unanswerable + 1 conflicting on test): abstention evidence is anecdotal.
- **Agentic behaviour.** Mean 1.17 iterations and 1.67 retrieval actions on mock runs; it says nothing about multi-step behaviour with a real model. Multi-iteration paths are covered by backend tests, not observed in this audit's browser runs.
- **Corpus hash discrepancy.** `evaluation/reports/M11_FINAL_RESULTS.md` quotes `61568c13…7fe7e`; the committed `corpus_manifest.json` has `1a823f14…4ad521`. Not resolved here; result JSONs carry no hash to adjudicate.
- **Track separation.** Track A is an unstarted/blocked scaffold (no SearchTome assets scored); nothing in Track B/C results should be described as STAIR. Phase 2B notes make the same point.

## 8. Remaining blockers

1. First real-model run (Kaggle or local GPU) with pinned revisions, recorded git commit and corpus hash.
2. A real-model React → FastAPI run, then browser validation against real backends.
3. Decision on authentication/isolation scope before any non-localhost use.
4. Resolution of the upload-size ordering (H-1) and of concurrency/atomicity (H-3).
5. Decision on how to treat the already-reported test split.

## 9. Recommended order for Phase D1 onward

1. **D1 — Safe hardening, no new features.** Streamed/size-capped upload before disk write; lock model construction; atomic JSON writes; absolute `DATA_DIR` handling or a startup check that prints the resolved data path; add tests. (Backend; needs approval.)
2. **D2 — Real-model validation on dev split only.** Run the Phase 2B harness on Kaggle/T4; record versions, revisions, git commit, corpus hash and the SHA-256 of the bundle; keep category 3 results labelled as such.
3. **D3 — Real-backend integration run.** Start the app with real backends (GPU host or tunnel), repeat the browser flows A–O, measure model load time, first-request latency and memory; decide timeout/cancel behaviour from those numbers.
4. **D4 — Timeouts and execution model.** If real latency demands it, move agentic QA to a job/poll model with progress and cancellation; otherwise document the limits.
5. **D5 — Deployment baseline.** Configurable API base, static hosting/reverse proxy, container recipe, and the minimal auth/isolation decision.
6. **D6 — Evaluation hygiene.** Freeze configuration, reconcile the corpus hash, add semantic-support review, enlarge the abstention set; keep the test split sealed until freeze.
7. **D7 — Documentation refresh.** Update `README.md` and the stale status docs.

## 10. What has NOT been validated

- Any output from MiniLM, the CrossEncoder, Qwen2.5-1.5B-Instruct or OCRia-nano through this application.
- The Phase 2B Kaggle notebook (never run in this repository's evidence).
- Qwen JSON-parse reliability, citation-ID discipline or abstention behaviour with a real model.
- Latency, memory, GPU fit or throughput of any real model.
- Multi-iteration agentic behaviour with a real LLM, and timeout behaviour with real latency.
- Concurrent users, concurrent agentic runs, or load.
- Upload/parse/chunk/index/search/QA actions through the browser in this audit (earlier phases tested them; I did not repeat them).
- Security beyond source reading: no penetration test, fuzzing or dependency audit.
- Answer correctness: the lexical verifier does not check it, and no human review of answers exists.
- Deployment of any kind, and any production readiness.
- Track A (STAIR) reproduction.

## 11. Evidence index

Backend: `backend/app/main.py`, `config.py`, `errors.py`, `api/documents.py`, `services/{validation,storage}.py`, `services/agent/{orchestrator,claim_verifier,evidence_assessor,gap_analyzer,trace_store}.py`, `services/{llm,embeddings,reranker}.py`. Frontend: `frontend/src/{api,agentView,agentRunner}.ts`, `components/*`. Docs: `docs/audit/PHASE_C_AGENTIC_QA_AUDIT.md`, `notebooks/PHASE2_INTEGRATION_AUDIT.md`, `evaluation/reports/M11_FINAL_RESULTS.md`, `evaluation/results/processed/*.json`, `evaluation/datasets/*` (index and manifest only). Runs: backend pytest 303/4; frontend 251; track_a 11; headless Chrome checks in this session.
