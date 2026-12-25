# Full Project Audit: Idea vs Implementation vs Completion

**Project:** Structure-Aware Agentic Document Intelligence System
**Audit date:** 2026-12-18 · **Repository HEAD:** `4272470` ("Stabilize backend verification and reranking")
**Mode:** read-only. The only file created is this report. No code, test, config, dependency, notebook or existing doc was modified. No package installed, no model or dataset downloaded, no model inference run. Runtime probes used a **temporary data directory outside the repo** and are labelled mock where they used mocks.
**Working tree at audit time:** uncommitted edits to `docs/IMPLEMENTATION_DECISIONS.md`, `docs/M10_AGENTIC_EVIDENCE_VERIFICATION.md`, `evaluation/protocols/track_a_stair_status.md`; untracked `track_a/`, `docs/track_a/`, `evaluation/track_a/`, and most of `docs/audit/`.

## Status vocabulary

| Code | Meaning |
|---|---|
| **VERIFIED** | Implemented; verified by tests and/or runtime probe, with no dependence on an unavailable model |
| **MOCK-ONLY** | Implemented and exercised only with mock/structural backends; real-model behaviour unknown |
| **NOT-RUNTIME** | Code exists; never executed in any environment available to this audit |
| **PARTIAL** | Part of the requirement is met |
| **CONFIG-ONLY** | Configured, but not integrated or exercised |
| **NONE** | Not implemented |
| **BLOCKED** | Cannot proceed for an external reason |
| **HONORED** | A "shall not" requirement that the implementation respects |

## Premises I could not confirm

- **There is no "M7 post-change verification report"** anywhere in the repository (searched all tracked and untracked files). The only M7 documents are `docs/M7_CROSS_ENCODER_RERANKING.md` and the M7 section of `docs/audit/BACKEND_STABILIZATION_REPORT.md`.
- **`reranked_count` does not exist** in any code, test, doc or API response (grep over `backend/`, `frontend/`, `docs/`). The rerank response reports `candidate_count` and `total_results` instead (probe 1 below). Anything described as "reranked_count behaviour" cannot be verified.

---

## 1. Executive summary

**What exists.** A local, single-operator FastAPI + React/Vite application. The backend implements a complete Track B/C pipeline in code: PDF upload and validation, PyMuPDF parsing, structure extraction, section-aware chunking with deterministic IDs, BM25, NumPy dense retrieval, RRF fusion, cross-encoder reranking, evidence/citation records, grounded QA and a bounded agentic orchestrator. Track A (STAIR) is an isolated scaffold that refuses to run without official data. The frontend only does upload, list, delete and parse.

**What has actually been proven.**

| Evidence | Result |
|---|---|
| Backend test suite (current, re-run) | **181 passed, 4 skipped, 0 failed** |
| Track A tests (re-run) | **11 passed** |
| Python syntax (107 files) | 0 errors |
| `tsc --noEmit` (frontend) | exit 0, no diagnostics |
| `vite build` | **could not run**: Windows Application Control blocks rollup's native binary |
| Real BM25 retrieval | Real, on a 5-document synthetic pilot (n=11 answerable test queries) |
| Any real neural model (MiniLM, cross-encoder, Qwen, OCRia) | **Never executed.** `torch`, `transformers`, `sentence-transformers` are not installed in the venv |

**Headline conclusions.**

1. The **pipeline is real as software**, and works end to end through the API on mock backends (probe 1). It is **not validated as a retrieval/QA system**, because no neural model has ever run in it.
2. **P0 honesty defect:** with the *default* configuration and `sentence-transformers` missing, the dense index builds with **mock random-hash embeddings, HTTP 200, empty `warnings`**. `/api/dense-index/stats` reports `embedding_backend='sentence_transformers'` beside `embedding_model_id='mock/…'` (probe 2). The evaluation runner's `backend_mode` label is also derived from configuration, not from the effective backend.
3. **STAIR is not reproduced.** Track A is BLOCKED: 0/18 official books, no model, no training. No parity claim is justified.
4. **The frontend does not expose search, evidence, QA or traces.** A user cannot complete "upload → grounded answer" in the UI; only through the API.
5. The "agentic" layer is a **bounded, rule-based adaptive pipeline**. Decomposition, planning, sufficiency and verification are regex or token-overlap heuristics. Conflict detection keys on the literal test strings `conflict_marker_a` / `conflict_marker_b`, so real contradictions are never detected.
6. **Rerank mode through QA/agentic/evidence has zero test coverage**, although `/api/qa/answer` defaults to `rerank`. It does work at runtime (probe 1), but it is unguarded.
7. There is no CI, Docker, LICENSE file, auth, or lint configuration.

---

## 2. Original idea and three-track separation

**Authoritative documents (latest versions, all still DRAFT / not stakeholder-approved):** `01_PROJECT_VISION.md` v1.2; `docs/02_REQUIREMENTS_SPECIFICATION.md` REQ-SPEC-002 v1.1 (108 IDs: 93 FR / 15 NFR); `02_PRD.md` v1.0 (stale against Req v1.1, CONF-03/04); `docs/00_DECISION_REGISTER.md` (OPEN-UQ-01…17, CONF-01…07). `docs/00_PROJECT_STATUS.md` still says "Documentation-only: no application implementation authorized" and "Stage 1": it is **stale** against a codebase through M11.2.

| Track | Task | Claims STAIR? | Code | Status |
|---|---|---|---|---|
| **A** | Generative ToC→leaf selection with constrained decoding; official SearchTome (18 books) | Only A, at a declared level | `track_a/` (isolated; verified by grep: no `app` imports in `track_a/`, no `track_a` imports in `backend/app`) | BLOCKED; scaffold only |
| **B** | PDF hierarchy + hybrid IR + rerank + evidence + grounded QA | No (FR-RET-008) | `backend/app` M1–M9 | Implemented; mock-validated |
| **C** | Decompose, retrieve iteratively, assess sufficiency, verify, abstain | No (FR-AGT-008) | `backend/app/services/agent/` | Implemented; mock-validated |

Separation is respected in code and results: M11 reports score tracks separately and no blended score exists (FR-EVL-008 HONORED). Minor leak: `frontend/src/App.tsx:80` prints "Track A STAIR research remains a separate pipeline." in product chrome (P3, FR-UI-006).

---

## 3. Requirements traceability matrix

Evidence key: **T:** automated test (file::test) · **P1/P2:** this audit's runtime probes · **S:** source inspection only.

### 3.1 Ingestion and parsing (Track: Shared / B)

| Req | Intended | Implementation | Evidence | Status | Gap |
|---|---|---|---|---|---|
| FR-ING-001 | PDF only | `services/validation.py::validate_pdf_bytes` | T: `test_documents::test_reject_non_pdf` | VERIFIED | None |
| FR-ING-002 | Configurable size/page limits | `config.py` `max_upload_bytes=50MB`, `max_pdf_pages=500`; checked in `validate_pdf_bytes` | S | PARTIAL | **No test** for oversize/too-many-pages. Whole body is read into memory (`await file.read()` in `api/documents.py`) *before* the size check |
| FR-ING-003 | MIME **and** magic bytes | Magic check only; accepts `%PDF-` anywhere in first 1 KB; `declared_content_type` is only echoed in an error | S | PARTIAL | MIME is not validated; lenient magic; no spoofing test |
| FR-ING-004 | Reject encrypted/corrupt | `encrypted_pdf`, `corrupt_pdf`, `empty_pdf` codes | S | NOT-RUNTIME | **No test** for encrypted/corrupt |
| FR-ING-005 | Outside web root, unguessable IDs | `data/` + `uuid.uuid4().hex`; `DocumentStore._doc_dir` rejects `..`/slashes | T: `test_reject_path_traversal_filename`; P1 | VERIFIED | Sanitiser is string-replace based, not `resolve()`-based (P3) |
| FR-ING-006 | Metadata per DR-008 incl. **source-name hash** | `DocumentMetadata`: id, sanitized filename, sha256, timestamps, profile, lifecycle statuses | S | PARTIAL | Stores the (sanitized) filename, not a name hash |
| FR-PAR-001 | Hierarchy extraction | Native bookmarks, else inferred headings (`existing_parser.py`) | T: `test_parse_native_bookmarks`, `test_structure_chunking` ×14 | VERIFIED | Only **1** parsing test; inferred-heading heuristics lightly tested |
| FR-PAR-002 | Degrade to flat/page units, `structure_confidence=low` | `_fallback_document_chunks`, `page_unit` orphans | T: `test_empty_and_no_headings` | VERIFIED | None |
| FR-PAR-003 | `physical_page_index` + printed labels | `page_labels` (None when unknown) | T: `test_page_provenance_and_labels` | VERIFIED | None |
| FR-PAR-004 | Warn on multi-column/complex layout | No column/layout handling in `existing_parser.py` (grep empty) | S | NONE | Should-priority; not implemented |
| FR-PAR-005 | Scanned PDFs: explicit unsupported/low status, no invented OCR | Warning "may be scanned/image-only"; `ocr_status="not_applicable"` | S | PARTIAL | Warning only; no distinct status field; OCR path blocked |
| FR-PAR-006 | Machine-readable partial-parse flags | `warnings: list[str]` | S | PARTIAL | Free-text, not flags |
| FR-PAR-007 | Track A gold not from re-parsing | Track A never parses PDFs | S | HONORED | None |

### 3.2 Track A (STAIR)

| Req | Intended | Implementation | Evidence | Status | Gap |
|---|---|---|---|---|---|
| FR-STA-001/002 | Task contract; complete ToC in prompt | `track_a/preprocessing/{toc,prompts}.py` (Table-2 format) | T: `test_prompt_format_table2`, `test_toc_hierarchy_and_leaves` | PARTIAL (scaffold) | Fixture only; no model |
| FR-STA-003/005/014 | Generative leaf selection; SFT; Full pillars | None. `track_a/models/__init__.py` is an empty stub; `train_stair.py` has config load, fixture prep and a refusal path, **no training loop** | S | NONE / BLOCKED | Whole pillar absent |
| FR-STA-004 | Exactly one reproduction level persisted per run | Manifest/status say BLOCKED; run JSONs carry `reproduction_claim: none` | `track_a/results/*blocked*.json` | PARTIAL | No per-run level field |
| FR-STA-006, FR-EVL-001/002 | Official gold; block scores without it | `official_assets_present()` gate; `run_eval.py` writes `blocked` | T: `test_train_script_blocks_without_assets` | BLOCKED (gate VERIFIED) | Official data unavailable (404) |
| FR-STA-007 | No re-parsed labels as scores | Not used | S | HONORED | None |
| FR-STA-008/016 | Constrain to valid leaves | `LeafTitleTrie` + `constrained_beam_search_fixture`; whitespace tokenizer | T: `test_trie_construction_and_invalid_prefix`, `test_constrained_paths_and_duplicates` | PARTIAL (scaffold) | Never run with a model tokenizer |
| FR-STA-009/010/015 | Deviation disclosure; conceptual labelling | No partial/conceptual run exists | S | HONORED (vacuous) | n/a |
| FR-STA-011 | No parity claim without Full | Docs state BLOCKED | `docs/track_a/STAIR_REPRODUCTION_REPORT.md` | HONORED | None |
| FR-STA-012 | Mapping adapter | None | S | NONE | Should |
| FR-STA-013 | Separate pipeline | Isolated package | grep | VERIFIED | None |

### 3.3 Retrieval (Track B)

| Req | Intended | Implementation | Evidence | Status | Gap |
|---|---|---|---|---|---|
| FR-RET-001 | Section-aware units with hierarchy | `chunking.py`, `ChunkRecord` | T: `test_section_aware_chunking_and_provenance` | VERIFIED | None |
| FR-RET-002 | Sparse retrieval | `rank_bm25.BM25Okapi`, `tokenizer_v1` | T: bm25 ×16; M11 pilot (real) | VERIFIED | Pilot is tiny (n=11) |
| FR-RET-003 | Dense retrieval with local embedding model | `embeddings.py`, `dense_index.py`; NumPy `.npy` + JSON | T: dense ×18 (mock vectors); P2 | **MOCK-ONLY** + P0 defect | MiniLM never executed; silent mock fallback |
| FR-RET-004 | Documented rank fusion | `rrf.py` (k=60) | T: `test_rrf_calculation_both_lists`, `_tie_break`, `_configurable_k` | VERIFIED | Fused rank not preserved after rerank (F-9) |
| FR-RET-005 | Optional local cross-encoder | `reranker.py::CrossEncoderBackend`, `rerank_service.py` | T: reranking ×13 + stabilization ×12 (mock); P1 | MOCK-ONLY | Real CE never loaded |
| FR-RET-006 | Citation metadata on hits | `RetrievalHit` + `CitationRecord` | T: `test_provenance_and_contract`, `test_hybrid_api_and_provenance`; P1 | VERIFIED | None |
| FR-RET-007/008 | No STAIR selector; no "STAIR" naming | Honoured in backend; one UI string | grep | HONORED (P3 UI string) | None |
| FR-RET-009 | B-on-SearchTome probe | None | S | NONE | Could |

### 3.4 Agentic (Track C)

| Req | Intended | Implementation | Evidence | Status | Gap |
|---|---|---|---|---|---|
| FR-AGT-001 | Control-loop skeleton | `AgenticOrchestrator.run` | T: agentic ×37; P1 | MOCK-ONLY | Real LLM never in loop |
| FR-AGT-002 | Configurable decomposition | `query_decomposer.py` (regex) | T: `test_complex_comparative_decomposition` | PARTIAL | Rule-based; `compare X and Y` regex; English only |
| FR-AGT-003 | Hard-capped retries | `agent_max_*` budgets | T: `test_iteration_limit_enforcement`, `test_retrieval_action_budget`, `test_evidence_budget_enforcement` | VERIFIED | Defaults provisional (OPEN-UQ-13) |
| FR-AGT-004 | Sufficiency pass/fail before generation | `evidence_assessor.py` (token coverage, 4 levels) | T: sufficiency ×4 | PARTIAL | Lexical coverage only; **conflict = literal `conflict_marker_a/b`** |
| FR-AGT-005 | Abstain with `insufficient_evidence` | M9 + M10 policy | T: `test_abstention_insufficient`, `test_qa_abstain_no_match` | MOCK-ONLY | Behaviour with real Qwen unmeasured; pilot abstention P/R = 0.50/0.50 on mock |
| FR-AGT-006 | Deterministic citation provenance validation | `enforce_grounding`, `ClaimVerifier` ID checks | T: `test_fabricated_*`, `test_qa_fake_evidence_rejected` | VERIFIED | None |
| FR-AGT-007 | Agent on/off ablation | Separate endpoints M9 vs M10; `agent_enabled` setting | T: `test_m9_qa_regression` | PARTIAL | No per-request toggle |
| FR-AGT-008 | No STAIR labelling | Honoured | grep | HONORED | None |
| FR-AGT-009 | Per-stage wall-clock timeouts | One global `agent_timeout_seconds`, checked between stages | T: `test_timeout_handling` | PARTIAL | A blocking `generate()` call is not interruptible |

### 3.5 Answers and citations

| Req | Intended | Implementation | Evidence | Status | Gap |
|---|---|---|---|---|---|
| FR-ANS-001 | Local open-weight generation | `HuggingFaceLLMGenerator` (Qwen2.5-1.5B) | S | **NOT-RUNTIME** | Never loaded |
| FR-ANS-002 | Evidence-conditioned answers with `citations[]` | `qa_service.py` + `qa_validate.py` | T: `test_qa_answer_api_grounded`; P1 | MOCK-ONLY | Mock LLM emits well-formed JSON; real model output quality unknown |
| FR-ANS-003 | No silent ungrounded fallback | 503 / `insufficient_evidence` / `generation_error` | T: `test_model_failure_and_malformed`; P2 (503) | VERIFIED | None |
| FR-ANS-004 | Separated prompt channels | System rules vs one user message with labelled sections | T: `test_prompt_separates_evidence_and_ignores_injection_structure` | PARTIAL | Evidence and question share the user turn |
| FR-ANS-005 | Track A outputs are leaf predictions | n/a | n/a | n/a | n/a |
| FR-CIT-001/002 | Emit section and page locators | `EvidenceRecord`, `CitationRecord` | T: evidence ×11 | PARTIAL | Emitted; `section_identification_accuracy` / `page_localization_accuracy` are **not computed** by any runner |
| FR-CIT-003 | Semantic `evidence_support_accuracy` | Structural overlap only; human review "pending" | `docs/M10…`, `M11_FINAL_RESULTS.md` | NONE | No NLI, no judge, no review |
| FR-CIT-004 | Citation object schema | `CitationRecord` | S | PARTIAL | Field names differ from spec (`evidence_id` vs `evidence_unit_id`) |
| FR-CIT-005 | No collapsed citation headline | M11 reports separate dimensions | S | HONORED | None |
| FR-CIT-006 | Server-side enforcement | `enforce_grounding` | T: `test_enforce_rejects_unknown_ids` | VERIFIED | None |
| FR-CIT-007 | Provenance validation result separate from support | `validation_status` + warnings | S | PARTIAL | No pass/fail + violating-ID object |

### 3.6 Evaluation, API, UI, security

| Req | Intended | Implementation | Evidence | Status | Gap |
|---|---|---|---|---|---|
| FR-EVL-003/004 | Baselines; invalid-title rate | Metric fn exists; baselines marked blocked | T: `test_metrics_and_validity` | BLOCKED | No invented numbers (good) |
| FR-EVL-005 | Local open-weight judge | None | S | NONE | No judge-based metrics |
| FR-EVL-006 | B eval on custom long-doc corpus | 5 synthetic PDFs, 25 questions | `M11_FINAL_RESULTS.md` | PARTIAL | n=11 answerable test; saturated at R@5=1.0; not "long documents" |
| FR-EVL-007 | C eval (faithfulness, relevancy, support) | Abstention P/R, latency, iterations | `track_c_latest.json` | PARTIAL | Mock LLM; no faithfulness/relevancy metric |
| FR-EVL-008/010 | No blended score; baselines stored | Honoured; timestamped configs | S | HONORED | None |
| FR-EVL-009 | Human evaluation support | Protocol only | `annotation_protocol.md` | PARTIAL | No tooling; review "pending" |
| FR-API-001/002 | REST + structured errors | `AppError` envelope; 34 endpoints | T; `docs/audit/PROJECT_API_INVENTORY.md` | VERIFIED | OOM not specially mapped |
| FR-API-003 | Track A research entrypoint | None | S | NONE | Must |
| FR-API-004 | Track label A/B/C in metric/claim payloads | None (`grep track` over `models/` is empty) | S | NONE | Must |
| FR-API-005 | No "STAIR" in B/C resources | Honoured | grep | HONORED | None |
| FR-API-006 | Document local trust model | Not documented (grep README/docs) | S | NONE | Must |
| FR-API-007 | Auth gate if exposed | None | S | NONE | Should; **High** if exposed |
| FR-UI-001 | UI for upload, query, answers/citations | Upload/list/delete/parse only (`api.ts` has 5 functions) | S | PARTIAL | No query, answer or citation UI |
| FR-UI-002 | Show structure confidence/warnings | "Last parse" panel | S | VERIFIED (by inspection; no UI test) | None |
| FR-UI-003/004 | Evidence inspection; distinct `insufficient_evidence` | None | S | NONE | Must |
| FR-UI-005 | Track A research UI | None | S | NONE | Should |
| FR-UI-006 | Approved name/subtitle; no STAIR branding | `<h1>Document Intelligence</h1>`; one STAIR sentence | S | PARTIAL | Name/subtitle not used |
| FR-SEC-001/002 | PDF-only; server-side limits | See FR-ING | S | PARTIAL | See FR-ING |
| FR-SEC-003/004 | Isolated parse workers; strip active content | PyMuPDF runs **in-process**; no isolation; PyMuPDF does not execute PDF JS (by design, untested) | S | PARTIAL | No isolation |
| FR-SEC-005/006 | Untrusted input; ignore embedded instructions | Prompt rule 2; mock-LLM filter | T: `test_prompt_injection_in_retrieved`, `test_mock_conflict_and_injection` | MOCK-ONLY | Real-model injection resistance unmeasured |
| FR-SEC-008 | Log redaction | Logs record `query_len`, not text | S | PARTIAL | No configurable redaction; malware scan unresolved (OPEN-UQ-14) |
| FR-SEC-009 | OOM fails loudly | Generic exception → `llm_generation_failed` 500 | S | PARTIAL | No OOM-specific handling or test |
| FR-SEC-010 | Operator delete | `DELETE /documents/{id}` removes bytes, indexes, evidence; annotates traces | T: `test_reprocess_and_delete_invalidate`, `test_document_deletion_marks_traces`; P1 | VERIFIED | Traces for queries run **without** a document filter are not annotated (`trace_store.delete_for_document`, P3) |

### 3.7 Non-functional

| Req | Status | Note |
|---|---|---|
| NFR-PERF-001/002 | NOT-RUNTIME | No real-model latency or memory measured (hardware probe: ~73 MB RSS, BM25 microbench only) |
| NFR-REL-001/002 | PARTIAL | Persistence/recovery tested for BM25, dense, traces; no crash-consistency (writes are not atomic: `Path.write_text`) |
| NFR-REPRO-001 | PARTIAL | Timestamped configs with seed, hashes, package versions; runners' `backend_mode` is config-derived (see §9); git hash was "unavailable" in the 2026-12-16 run |
| NFR-MAINT-001 | NONE | No CI, linter, type checker, or pre-commit |
| NFR-SEC-001 / NFR-PRIV-001 | PARTIAL | Local-only; no auth |
| NFR-OBS-001 | PARTIAL | Stdout logging and per-stage `*_duration_ms`; no metrics or request IDs |
| NFR-HW-001/002/003 | PARTIAL | Profiles `cpu/low_vram/t4_class` implemented in device resolution; T4 never measured |
| NFR-A11Y-001, NFR-LOC-001, NFR-SCALE-001 | NOT assessed | |

### 3.8 Requirements that were simplified, deferred, changed or never implemented

| Category | Items |
|---|---|
| **Changed (not equivalent)** | Vector store: Vision calls "Qdrant (local) or equivalent" a *candidate* and the PRD "Qdrant-or-equivalent… compatibility analysis still required"; the Requirements Spec contains **no vector-DB requirement**. Actual store is NumPy (OPEN-UQ-01 unresolved). LangGraph-style graphs (PRD) → custom orchestrator. Sufficiency pass/fail (FR-AGT-004) → 4-level lexical scale |
| **Simplified** | Decomposition and verification (heuristic, not model-based); sufficiency (token coverage); `evidence_support_accuracy` (structural overlap); security isolation (none) |
| **Deferred / blocked** | All Track A scoring; real OCR (LiteParse blocked on host); 100-question gold set (25 built); human review; free-T4 suite |
| **Never implemented** | FR-API-003/004/006/007, FR-UI-003/004/005, FR-PAR-004, FR-CIT-003, FR-EVL-005, FR-STA-003/005/012/014 |

---

## 4. Milestone verification M0–M11.2

Test counts are **current** (collected in this audit): agentic 37 · stabilization 20 · bm25 16 · dense 18 · documents 3 · evidence 11 · grounded_qa 16 · health 1 · hybrid 13 · liteparse 13 · m11_eval 9 · reranking 13 · structure_chunking 14 · parsing 1 = **185 collected → 181 passed, 4 skipped**.

| M | Intended | Actual (files) | API | Tests | Real vs mock | Remaining defects / limits |
|---|---|---|---|---|---|---|
| **M0** | Backend/frontend foundation | `main.py`, `config.py`, `errors.py`, Vite app | `GET /api/health` | `test_health` (1) | Real | `/health` reports no backend information; README says "M0+M1" (stale) |
| **M1** | PDF ingestion | `api/documents.py`, `validation.py`, `storage.py` | `POST/GET/DELETE /documents` | `test_documents` (3) | Real | Full-body read before size check; lenient magic; **no tests for encrypted/corrupt/oversize/page-limit** |
| **M2** | Parsing | `parsing/existing_parser.py`, `parser_factory.py`; `api/parsing.py` | `POST/GET /documents/{id}/parse`, page text, parser status | `test_parsing` (1) | Real (PyMuPDF) | Thin tests; no multi-column handling; scanned PDFs → warning only |
| **M3** | Hierarchy, chunking, provenance, IDs | `chunking.py` (`section_aware_v1`), `ids.py` | structure/sections/chunks/provenance | `test_structure_chunking` (14) | Real | Provisional 1200/150 chars, untuned |
| **M4** | BM25 | `bm25_index.py`, `retrieval.py`, `tokenize.py` | `POST /search`, index CRUD, stats | `test_bm25_retrieval` (16) | **Real**; pilot runs real BM25 | No stopwords/stemming; small corpus can give negative IDF |
| **M5** | Dense embeddings and search | `embeddings.py`, `dense_index.py`, `dense_retrieval.py` | `POST /search/dense`, dense-index CRUD | `test_dense_retrieval` (18; 1 skipped) | **Mock** vectors in all runs | P0 silent fallback; ST integration test skipped |
| **M6** | Hybrid RRF | `hybrid_retrieval.py`, `rrf.py` | `POST /search/hybrid` | `test_hybrid_retrieval` (13) | Real fusion over mock dense | Response carries no embedding/backend info |
| **M7** | Cross-encoder rerank | `reranker.py`, `rerank_service.py` | `POST /search/rerank` | `test_reranking` (13; 1 skipped) + `test_backend_stabilization` (12 M7) | **Mock** CE | NaN guard added in `4272470`; RRF rank not stored after rerank; real CE never loaded; **rerank→QA/agentic untested** |
| **M8** | Evidence and citations | `evidence_*`, `citations.py` | `/evidence/extract`, `/evidence/{id}`, `/citation`, per-doc list | `test_evidence` (11) | Real (deterministic) | Validation is syntactic; stale handling verified (P1) |
| **M9** | Grounded QA | `qa_service.py`, `qa_prompt.py`, `qa_validate.py`, `llm.py` | `POST /qa/answer`, `GET /qa/model` | `test_grounded_qa` (16; 1 skipped) | **Mock LLM** | Qwen never loaded; `/qa/model` reports configured, not effective, model |
| **M10** | Agentic orchestration | `agent/*` | `POST /qa/agentic`, `GET …/{id}`, `/config` | `test_agentic_verification` (37) + stabilization (8) | **Mock LLM + structural verifier** | Retry bug fixed in `4272470`; conflict detection test-sentinel only; heuristics |
| **M11** | Evaluation | `evaluation/runners`, `metrics`, pilot corpus | n/a | `test_m11_evaluation` (9) | BM25 real; others mock | n=11/12; human review pending; `backend_mode` config-derived |
| **M11.2** | LiteParse/OCRia | `liteparse_adapter.py`, `page_normalizer.py` | `GET /documents/parser/status`, `?parser_backend=` | `test_liteparse_adapter` (13; 1 skipped) | **MagicMock** only | Native DLL blocked by Application Control; `scanned_pdfs_measured: 0`; no OCR ever executed |

---

## 5. End-to-end pipeline verification

**Runtime evidence (probe 1, mock backends, temp data dir):** upload 201 → parse 200 → chunks 200 → dense-index 200 → `/qa/answer` (hybrid) `answered`, 1 claim, 1 citation → `/qa/answer` (**default**, resolved to `rerank`) `answered` → `/qa/agentic` hybrid and rerank both `answered`, `stop=all_claims_verified` → `/evidence/extract` rerank carries `rerank_rank=1`, `bm25_rank=1`, `dense_rank=1`, `hybrid_score` → reparse marks evidence `stale=True` and hybrid returns **409** → delete 204 → get 404.

| # | Transition | Invoked by | Real? | IDs / provenance | Errors | Persisted | API | Integration test |
|---|---|---|---|---|---|---|---|---|
| 1 | Upload → validate/store | `upload_document` → `validate_pdf_bytes`, `store.save_new` | Real | `uuid4` doc ID, sha256 | `AppError`, bytes deleted on failure | `data/documents`, `metadata` | `POST /documents` | upload/list/delete only |
| 2 | Validate → parse | **Manual** `POST …/parse` (not automatic) | Real | `node_v1` IDs | 404 `pdf_missing` | `parse.json` | yes | `test_parse_native_bookmarks` |
| 3 | Parse → normalization | `existing_parser`; `page_normalizer` only on the LiteParse path | Real / blocked | page indices, labels | warnings | in `parse.json` | — | LiteParse mocked |
| 4 | Parse → hierarchy | same call | Real | `parent_node_id` | confidence=low fallback | yes | `GET /structure`, `/sections` | structure ×14 |
| 5 | Hierarchy → chunks | **Manual** `POST …/chunks` | Real | `chunk_v1`, offsets, pages | 409 if no parse | `chunks.json`; **BM25 auto-built** | yes | yes |
| 6 | Chunks → dense index | **Manual** `POST …/dense-index` (only auto-refreshed if one already exists) | Real code, **mock vectors unless ST installed** | text_hash, model id | warns on dim mismatch | `.npy` + JSON | yes | mock |
| 7 | → Hybrid | `HybridRetriever` | Real | `bm25_rank`, `dense_rank`, `contributing_retrievers` | 409 on missing/stale | none | `POST /search/hybrid` | yes |
| 8 | → Rerank | `RerankService.search` (hybrid candidates only) | Real code, **mock CE** | prior fields preserved; `rank` overwritten | 403/503/500 | none | `POST /search/rerank` | yes (unit/API) |
| 9 | → Evidence | `EvidenceService.extract` (`_retrieve`) | Real | `evidence_v1`, dedupe by chunk+offset+hash | `reranker_unavailable` 503 | `data/evidence` | yes | **hybrid only** |
| 10 | → Grounded QA | `GroundedQAService.answer` | Real code, **mock LLM** | evidence IDs | `generation_error`, 503 | via evidence | `POST /qa/answer` | **hybrid only** |
| 11 | → Citation validation | `enforce_grounding` | Real | citations rebuilt from M8 store | claims dropped + warnings | — | in response | yes |
| 12 | → Agentic | `AgenticOrchestrator.run` → `evidence_service.extract` per action; own `_generate_from_evidence` with the QA LLM | Real code, **mock LLM** | evidence IDs deduped across iterations in `merge_evidence` | budget codes; `verification_failed` | `data/agent_traces` | `POST /qa/agentic` | hybrid only |

**Findings.**
- The chain is **fully wired** (no dead hand-offs). Steps 2, 5 and 6 are separate manual calls; there is **no one-shot ingestion endpoint and no pipeline-status view**. Document `status` becomes `ready` after upload alone.
- **Default rerank path (steps 9, 10, 12) is untested** (`grep retrieval_mode` shows only `"hybrid"` in QA/agentic/evidence tests; the one `/search/rerank` call is in a regression test). Probe 1 shows it works.
- Agentic default is `hybrid` while M9 default is `rerank`: the agent does not rerank unless asked (`AgenticQARequest`).
- Deleting a document annotates traces only when `document_ids_filter` names it.

---

## 6. Retrieval / RAG architecture verification

| Component | Actual implementation | Verified? |
|---|---|---|
| Lexical | `rank_bm25.BM25Okapi`, k1=1.5, b=0.75, `tokenizer_v1`; per-doc `bm25_index.json` + registry | **Real**, runtime-verified (pilot + tests) |
| Embeddings | Configured: `sentence-transformers/all-MiniLM-L6-v2`, 384-d, L2-normalized. **Effective on this host: `MockEmbeddingBackend`** (SHA-256-seeded random vectors, no semantics) | Mock only |
| Vector store | NumPy `dense_vectors.npy` + JSON sidecar, in-memory cache | Verified (persistence, reload, stale, delete) |
| Search | **Exact** brute-force cosine (`cosine_similarity_matrix`), no ANN, no FAISS/Qdrant (`find_spec` for `faiss`, `qdrant_client`: MISSING) | Verified |
| Fusion | RRF `Σ 1/(k+rank)`, k=60, tie-break (−score, chunk_id); raw scores never added | Verified (hand-computed tests) |
| Rerank | Cross-encoder on hybrid candidates; deterministic sort; now rejects non-finite scores | Mock-verified |
| Evidence | Full-chunk records; exact text match against stored chunk; dedupe key doc+chunk+offsets+hash | Verified |

- **Index lifecycle:** stale detection compares chunk-ID set, source sha256 and (dense) model ID/dimension; a model change makes the index stale. Reparse invalidates chunks, BM25, dense and evidence (probe 1: evidence `stale=True`, hybrid 409). Delete removes all derived data. Dense indexes whose dimension differs from the active backend are skipped with a log message.
- **`SentenceTransformerBackend`** silently adopts the model's real dimension if it differs from `EMBEDDING_DIMENSION` (logs a warning only).
- **Original-rank preservation:** `bm25_rank`, `dense_rank`, `hybrid_score`, `contributing_retrievers` survive rerank and flow into evidence (probe 1). The **fused RRF rank is not preserved**: rerank overwrites `rank`, `score`, `score_type`, and no `hybrid_rank` field exists.
- **Vector DB assessment (no recommendation to add one).** The Requirements Spec has no vector-DB requirement; Vision/PRD list Qdrant only as a candidate. Exact NumPy search is adequate for the stated scope: documents ≤500 pages, ~1200-char chunks, so a few thousand 384-d vectors per document (a 100k-chunk corpus would be ~154 MB of float32). Cross-document search loads all registered vectors in-process, so memory grows linearly but is small. A vector DB is justified only if corpus size, concurrent users, or filtered ANN needs exceed this; none are evidenced. The accurate public description is "exact NumPy cosine search", never "vector database".

---

## 7. Agentic behaviour verification

**Verdict: a bounded, rule-based adaptive pipeline, not an LLM-driven agent.** It is genuinely adaptive (it reacts to sufficiency feedback) but every decision is a deterministic heuristic.

| Decision | Made by | Mechanism |
|---|---|---|
| Complexity class | `query_analyzer.py` | Regexes (`compare\|versus…`, `based on…`, `and/then/;`) |
| Decomposition | `query_decomposer.py` | Regex split; `compare A and B` → "What is A?/What is B?/How do A and B relate?"; max `agent_max_subquestions` |
| Sufficiency | `evidence_assessor.py` | Token coverage of the sub-question in validated evidence (`min_overlap`), **not** scores |
| What to retrieve next | `gap_analyzer.py` + `retrieval_planner.py` | Append missing-aspect tokens; double `candidate_top_k` when partial; append `" conflict_marker"` on conflict |
| Whether to continue/stop | **Orchestrator** | Budgets (iterations 3, retrieval actions 6, evidence 20, generation 3, verify attempts 2), one global timeout, early stop on `all_claims_verified` |
| Generation | Single grounded LLM call per iteration (the only LLM use) | Reuses M9 prompt + `enforce_grounding` |
| Claim verification | `claim_verifier.py` | Token overlap ≥ max(0.25, 0.4) supported; ≥ 0.25 partial; conflict sentinels → contradicted |
| Final status | Orchestrator `_apply_verification_policy` | Keep supported/partial, drop unsupported/unverifiable, disclose contradiction |

**Capabilities (all on mocks):**

| Capability | Answer |
|---|---|
| Recognize insufficient evidence | Yes, lexically (`test_insufficient_evidence`, `test_abstention_insufficient`) |
| Retrieve more evidence | Yes: targeted/expanded retrieval (`test_targeted_retrieval_and_action_trace`) |
| Stop when sufficient | Yes (`test_early_stop_when_sufficient`; probe: 1 iteration, 1 action) |
| Avoid unsupported claims | Yes within the structural definition; citation presence alone is never accepted |
| Preserve citations across iterations | Yes: `evidence_by_id` / `citations_by_id` accumulate; dedupe by `evidence_id` |
| Abstain | Yes: `insufficient_evidence`, `verification_failed`, `execution_limit_reached` |
| **Detect real contradictions** | **No.** Only the literal strings `conflict_marker_a`/`conflict_marker_b` (`evidence_assessor.py:16-17`, `claim_verifier.py:23-24`, mock LLM `llm.py:81`) |
| NLI / entailment / hallucination elimination | **Not implemented and not claimed.** Verifier is `structural_overlap_v1` |

Additional notes: the pool used for per-sub-question sufficiency falls back to **all** evidence when none matches the sub-question's query string, so sufficiency can be satisfied by evidence retrieved for a *different* sub-question (`orchestrator.py` "Evidence attributed loosely"). Retry behaviour (fixed in `4272470`): only verifier exceptions are retried; outcomes never are. Under a failing verifier the status is `verification_failed` and the loop stops (verified by `test_agentic_verifier_outage_reports_verification_failed`).

**Value of the agent is unmeasured:** pilot Track C (mock LLM) shows M10 latency 226 ms vs M9 150 ms with identical abstention P/R of 0.50/0.50; no quality gain has been demonstrated.

---

## 8. Track A / STAIR research validity

| Question | Evidence |
|---|---|
| Official SearchTome available? | **No.** Paper-cited `anonymous.4open.science/r/s_331` returns 404 (`searchtome_manifest.json`). 0 of 18 books |
| Related dataset | `meghanadh/SearchTome` @ `48d3b3545950b3857dc3657fb22e4b79b8ed8df5`, CC BY-SA 4.0: **6 books**, flat `{title, content}`, **no ToC**, corpus 413 / train 4405 / dev 1056 / test 6005. Classification **C: related revised dataset** (`evaluation/track_a/source_audit/`). Internal integrity passes; not Table-1 equivalent. Cached locally under `~/.cache/huggingface` |
| ToC / leaf constraints | Fixture-only (`track_a/data/fixtures/mini_book_v1.json`); trie and resolver unit-tested |
| Constrained decoding | Token-prefix trie with a whitespace tokenizer; never run with the Mistral tokenizer |
| Section retrieval/eval protocol | `recall_at_k`, `ndcg_at_k`, validity rates exist; `run_eval.py` writes `blocked` |
| Training | None. `paper_defaults.yaml` records r=16 α=32, 200 epochs, patience 20; LR/batch/target modules unspecified by the paper |
| Reproducibility | Config, manifest, blocked-run JSONs; ✓ `pytest track_a/tests` 11 passed |

| Category | Contents |
|---|---|
| **Reproduces original STAIR** | **Nothing** |
| **Uses a related/revised dataset** | Only the audit of `meghanadh/SearchTome`; no training or scoring on it |
| **Scaffold only** | ToC model, Table-2 prompt, trie, resolver, metrics, train/eval gates |
| **Blocked** | Official data, Mistral-7B LoRA training, constrained decoding with a real tokenizer, all baselines, all scores |

**No parity or reproduction claim is justified**, and none is made in the documents (classification BLOCKED; paper numbers labelled reference-only). Practical note: the paper's ~14k-token input on a free T4 (15–16 GB) with a 7B model is likely to need 4-bit QLoRA and gradient checkpointing; this is an expectation to test, not a measured fact. Any such run would be at best **Partial** with logged deviations, and training on the flat 6-book set would be a *separately named* experiment (e.g. Track A2). Track A files are **untracked** in git, and `evaluation/track_a/source_audit/raw/` (6.6 MB of CC BY-SA data) is neither tracked nor ignored, so it risks an accidental commit without attribution handling.

---

## 9. Model and compute readiness

Host: Windows 11, Python 3.12.10, venv `backend/.venv`, NVIDIA GeForce **MX570 A (2 GB)**, Node 24.16.

| Model | Config? | Dependency installed? | Weights present? | Loads? | Real inference tested? | Device tested? | Output validated? | Mock fallback possible? | Effective backend reported honestly? |
|---|---|---|---|---|---|---|---|---|---|
| `all-MiniLM-L6-v2` | Yes (default) | **No** (`sentence_transformers`, `torch` MISSING) | **Yes**, two snapshots in `~/.cache/huggingface/hub` (origin unknown; likely other projects) | No | No | No | No | **Yes, silently** | **No**: stats `embedding_backend` shows config; hybrid/evidence/QA responses carry no embedding info |
| `ms-marco-MiniLM-L-6-v2` | Yes | No | No (not cached) | No | No | No | No | Only if configured `mock` (no production guard unlike LLM) | Yes: rerank response has `reranker_backend`/`reranker_model`; missing package → loud 503 |
| `Qwen2.5-1.5B-Instruct` | Yes | No (`transformers`, `torch`) | No | No | No | No | JSON parse path untested on real output | Only if `LLM_BACKEND=mock`; blocked in production unless overridden | Partly: answer responses name `generation_backend`; `/qa/model` reports **configured** model; missing package → loud 503 |
| LiteParse / OCRia-nano | Yes (opt-in) | Package present, **native DLL blocked** (Application Control) | No (no `~/.cache/liteparse`) | No | No (`scanned_pdfs_measured: 0`) | n/a | No | No silent fallback unless `PDF_PARSER_ALLOW_FALLBACK=true` | Yes (explicit errors, `parser/status`) |
| STAIR (Mistral-7B-Instruct-v0.2) | YAML only | `peft`, `bitsandbytes`, `accelerate` MISSING | No | No | No | No | No | n/a | Gate refuses |

**Silent-fallback proof (probe 2, default config, no `.env`):** configured `embedding_backend=sentence_transformers`; `POST /dense-index` → **200**, model `mock/sentence-transformers/all-MiniLM-L6-v2`, `warnings: []`; `/dense-index/stats` → `embedding_backend='sentence_transformers'`; `/search/dense` → 200. The only trace is a server-log warning and the `mock/` prefix. The same run shows the rerank and QA calls fail **loudly** (503 `reranker_unavailable`), so embeddings are the lone silent path. Also: `evaluation/runners/run_track_b_retrieval.py` builds `backend_mode` from `os.environ` (configured values, defaulting to `mock` via `setdefault`), and so can mislabel an effective-mock run as real if the package is absent but the env says `sentence_transformers`.

**Kaggle T4 readiness (not executed).** Likely feasible on a free T4 by parameter count (estimates, to be measured): MiniLM ≈ 22M and the cross-encoder ≈ 22M params (negligible), Qwen2.5-1.5B fp16 ≈ 3 GB of weights. Blockers/prerequisites: (1) fix the silent fallback and add an effective-backend report; (2) pin `*_model_revision` (all default to `None`); (3) a notebook that sets `HARDWARE_PROFILE=t4_class` and asserts the effective backends before running; (4) install pins for `torch`/`transformers`/`sentence-transformers` and a check of the `from_pretrained(..., torch_dtype=...)` call against the installed `transformers` version (`llm.py`; possible deprecation, TO_VERIFY); (5) runner changes so `backend_mode` records the effective backend; (6) measurement hooks for cold load, p95 latency and peak VRAM (not present today). Kaggle internet access must be enabled to download weights.

---

## 10. Frontend capability audit

Stack: React 18.3, Vite 5.4, TS 5.6; `App.tsx` 191 lines; `api.ts` 73 lines; **5 API functions** (health, list, upload, delete, parse). **No frontend tests.**

| User capability | Available in UI? | Via API only? |
|---|---|---|
| Upload PDF | Yes | |
| See parse status / structure confidence / warnings / first 12 nodes | Yes ("Last parse") | |
| Inspect sections and chunks | **No** | `GET /structure`, `/sections`, `/chunks`, `/provenance` |
| Build BM25 / dense indexes | **No** | `POST …/index`, `…/dense-index` |
| Submit a search; view BM25/dense/hybrid results | **No** | `/search`, `/search/dense`, `/search/hybrid` |
| Inspect reranked results | **No** | `/search/rerank` |
| Ask a question; view evidence and citations | **No** | `/qa/answer`, `/evidence/*` |
| Agentic traces | **No** | `/qa/agentic`, `/qa/agentic/{id}` |
| Understand abstention / insufficient evidence | **No** | status in JSON |
| Backend/mock indicator | **No** | (none exposed except per-response fields) |

API connectivity: Vite proxies `/api` → `127.0.0.1:8000`; errors use `body.error.message` (matches the backend envelope). Loading/error states exist for the five calls. **Build status:** `tsc --noEmit` passes; `vite build` could **not** be run (`ERR_DLOPEN_FAILED`: Application Control blocks `@rollup/rollup-win32-x64-msvc` `.node`); an older ignored `frontend/dist/` exists but was not re-verified. Requirements FR-UI-001/003/004/005 are unmet.

---

## 11. Security and production readiness

| ID | Sev | Finding | Evidence |
|---|---|---|---|
| S-1 | **P1** (if exposed) | **No authentication or authorization**; CORS open to dev origins only | `main.py`; FR-API-007 |
| S-2 | P2 | Upload buffers the whole file in memory before the size check; no streaming/Content-Length guard; no rate limit | `api/documents.py` |
| S-3 | P2 | Magic-byte check is lenient (`%PDF-` anywhere in first 1 KB); declared MIME ignored | `validation.py` |
| S-4 | P2 | **No tests** for encrypted/corrupt/oversize/too-many-pages uploads | `test_documents.py` has 3 tests |
| S-5 | P2 | PDF parsing is in-process in the API worker; no isolation or timeout | FR-SEC-003 |
| S-6 | P3 | ID sanitizer uses string replacement rather than `resolve()` + prefix check; IDs are UUID-validated by shape only in practice | `storage.py`, `trace_store.py`, `evidence_store.py` |
| S-7 | P2 | JSON artifacts are written non-atomically (`write_text`); crash during write can corrupt an index/trace | `trace_store.py`, `storage.py` |
| S-8 | P2 | **No CI, Dockerfile, compose, linter/type-checker config, or `CLAUDE.md`** | repo root |
| S-9 | **P1** (distribution) | **No `LICENSE` file.** Dependencies include PyMuPDF (AGPL-3.0 / commercial; TO_VERIFY against the pinned 2.2 release) and CC BY-SA 4.0 data in `evaluation/track_a/` | repo root; `requirements.txt` |
| S-10 | P3 | Reranker mock backend is not blocked in `app_env=production` (LLM's is) | `reranker.py` vs `llm.py::_assert_mock_policy` |
| S-11 | P3 | Logging is plain stdout with no request IDs/redaction config | `logging_config.py` |
| S-12 | P3 | OOM not specially handled (generic 500) | FR-SEC-009 |
| S-13 | P3 | `requirements.txt` uses `>=` ranges with no lockfile; the venv also has unlisted `liteparse`, `pymupdf_layout`, `pymupdf4llm` | `requirements.txt` |
| S-14 | P2 | Docs drift: `README.md` "M0+M1", `docs/00_PROJECT_STATUS.md` "documentation-only" | files |
| S-15 | P2 | Test coverage not measured (no coverage tool) | `PROJECT_TEST_AND_VALIDATION_STATUS.md` |

Positives: secrets are not required; uploads stored outside the web root with random IDs; PDF-only; encrypted PDFs rejected; evidence treated as untrusted in prompts; mock LLM blocked in production; no model download at startup.

---

## 12. Tests executed in this audit

All from the repo with bytecode and cache writes disabled (`PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`); nothing installed or downloaded.

| Command (from `backend/` unless noted) | Result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -rs` | **181 passed, 4 skipped, 2 warnings** in ~21 s |
| `… --collect-only -q` | 185 tests across 14 files (counts in §4) |
| from repo root: `backend\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider track_a/tests` | **11 passed** |
| `python -I` + `ast.parse` over `backend/app`, `backend/tests`, `track_a`, `evaluation` | 107 files, **0 syntax errors** |
| `importlib.util.find_spec` probe (no imports) | present: fastapi, numpy, rank_bm25, pymupdf/fitz, psutil, liteparse; **MISSING:** torch, transformers, sentence_transformers, bitsandbytes, peft, accelerate, faiss, qdrant_client |
| from `frontend/`: `node_modules\.bin\tsc --noEmit -p tsconfig.json` | **exit 0**, no output |
| from `frontend/`: `node_modules\.bin\vite build --outDir <scratch>` | **FAILED**: `Error: An Application Control policy has blocked this file … rollup.win32-x64-msvc.node` (`ERR_DLOPEN_FAILED`). Not a code defect; build is **unverified** |
| Probe 1 (scratchpad script, temp data dir, **mock** embedding/reranker/LLM) | Full API chain incl. `rerank`, reparse-stale, delete: see §5 |
| Probe 2 (scratchpad script, temp data dir, **default config**) | Silent mock embeddings; loud 503 for rerank/QA: see §9 |

Skipped tests (4): `test_dense_retrieval.py:331` and `test_reranking.py:306` (no `sentence_transformers`); `test_grounded_qa.py:324` (no `transformers`); `test_liteparse_adapter.py:253` (LiteParse native DLL blocked). **A skip means "not validated", not "passed".**
Post-audit `git status` showed no new tracked or untracked files in the repo from validation or probes (probe data lived in the OS temp directory).

---

## 13. Confirmed defects and risks

| # | Sev | Defect / risk | File / evidence |
|---|---|---|---|
| F-1 | **P0** | Silent mock-embedding fallback; HTTP 200, no warning; `embedding_backend` field shows config | `services/embeddings.py::get_embedding_backend`; `api/dense.py:191`; probe 2 |
| F-2 | **P0** | Evaluation `backend_mode` is derived from env config, not effective backends (Track B); Track C checks torch presence only for the LLM | `run_track_b_retrieval.py:173-176`, `run_track_c_qa.py:67-73` |
| F-3 | P1 | No neural model has ever executed; every quality claim beyond BM25 is unvalidated | §9; `M11_FINAL_RESULTS.md` |
| F-4 | P1 | **Rerank mode untested through evidence/QA/agentic**, yet it is M9's default | `grep retrieval_mode tests/` (hybrid only); probe 1 shows it works |
| F-5 | P1 | Conflict detection uses test sentinels; real contradictions undetected, so `conflicting_evidence` is unreachable on real documents | `evidence_assessor.py:16`, `claim_verifier.py:23`, `gap_analyzer.py:52`, `llm.py:81` |
| F-6 | P1 | UI exposes none of search/evidence/QA/agent; FR-UI-001/003/004 unmet | `frontend/src/api.ts` |
| F-7 | P1 | Responses and `/qa/model` report configured, not effective, backends; `/health` lists none; hybrid/evidence/QA carry no embedding model | `api/qa.py:150-153`, `models/retrieval.py::HybridSearchResponse` |
| F-8 | P2 | Agentic sufficiency can be satisfied by evidence from other sub-questions (pool fallback) | `orchestrator.py` (`use_pool = related if related else pool`) |
| F-9 | P2 | Fused RRF rank lost after rerank (`rank`/`score` overwritten; no `hybrid_rank`) | `rerank_service.py::rerank_candidates` |
| F-10 | P2 | Manual 3-step ingestion; no status/pipeline orchestration | §5 |
| F-11 | P2 | Benchmark validity: 5 synthetic docs, 11 answerable test queries, R@5 saturated at 1.0, "human_reviewed" labels cannot be independently verified, no long documents | `pilot_questions_v1.json`, `M11_FINAL_RESULTS.md` |
| F-12 | P2 | Only a global agent timeout; blocking LLM call not interruptible | `orchestrator.py` |
| F-13 | P2 | Track A, `docs/track_a`, `evaluation/track_a`, most `docs/audit` untracked; 6.6 MB CC BY-SA data unignored | `git status` |
| F-14 | P2 | Frontend production build cannot run on this host (Application Control) | §12 |
| F-15 | P2 | Thin M1/M2 tests (3 + 1); upload-rejection paths untested | §11 |
| F-16 | P3 | Trace annotation on delete skips unfiltered queries | `trace_store.py::delete_for_document` |
| F-17 | P3 | Rerank clamps `candidate_top_k` to `reranker_max_candidates` without a warning (reported only in `candidate_top_k` field) | `rerank_service.py` |
| F-18 | P3 | UI mentions "STAIR"; header lacks approved name/subtitle | `App.tsx:80`, `:18` |

Resolved earlier and re-verified in this audit: M10 verification retry defect and M7 NaN-score handling (`4272470`); the 20 stabilization tests pass.

---

## 14. Missing features and incomplete integrations

- **Not implemented:** Track A model/training/decoding with a real tokenizer; Track A API and UI; track labels in API payloads; local-judge evaluation; semantic evidence-support scoring; auth; trust-model documentation; multi-column warnings; ingestion orchestration endpoint; frontend for M4–M10; CI/Docker/lint; LICENSE.
- **Configured but not integrated/exercised:** `sentence-transformers`, `torch`, `transformers` paths; LiteParse/OCRia; `embedding_model_revision`/`llm_model_revision`/`reranker_model_revision` (all `None`).
- **Dead or vacuous:** `AgenticFinalStatus.verification_failed` was previously reachable only via an effectively unreachable branch; it is now reachable via verifier faults. `track_a/models/` is an empty stub.
- **Mock-only paths:** dense, rerank, LLM, agentic verification, LiteParse.
- **Documentation drift:** README, `00_PROJECT_STATUS.md`, PRD ID scheme (CONF-03/04).

---

## 15. Overall completion assessment

| Dimension | Assessment |
|---|---|
| Software engineering of backend (Track B/C) | **High.** Coherent, versioned contracts, deterministic IDs, strict 409/503 behaviour, large mock-based test suite |
| Functional completeness (as a product) | **~Partial.** Complete in API on mocks; UI covers 1 of ~10 workflow steps |
| Research validity | **Low.** Track A blocked; B/C unvalidated with real models; pilot is small and synthetic |
| Production readiness | **Low.** No auth, CI, Docker, LICENSE, isolation |
| Honesty of documentation vs code | **Good in intent** (extensive labelling), **undermined** by the silent embedding fallback and config-derived backend labels |

### FINAL COMPLETION TABLE

| Area | Intended scope | Verified implementation | Remaining work | Status |
|---|---|---|---|---|
| Track A — STAIR | Faithful reproduction on official SearchTome (Full/Partial/Conceptual) | Isolated scaffold: ToC, prompt, trie, resolver, metrics, refusal gates; 11 tests | Official data; Mistral LoRA training; tokenizer-based constrained decoding; scoring | **BLOCKED** (scaffold only) |
| Track B — Retrieval | Hybrid structure-aware retrieval with provenance and rerank | All stages implemented; BM25 real; rest mock-validated; 181 tests | Real-model validation; fix silent fallback; rank preservation | **PARTIAL: implemented, mock-validated** |
| Track C — Agentic verification | Decompose, iterate, assess, verify, abstain | Rule-based bounded orchestrator; budgets, traces, abstention; retry fix | Real LLM runs; real conflict detection; model-based verification; value measurement | **PARTIAL: mock-validated** |
| PDF ingestion/parsing | Validated PDF upload; hierarchy; page labels | Working and tested on generated PDFs | Upload-rejection tests; streaming limits; multi-column warnings; real scanned PDFs | **VERIFIED (core) / PARTIAL (hardening)** |
| Chunking/provenance | Section-aware chunks, stable IDs, offsets | `section_aware_v1`, 14 tests, runtime probe | Tuning on real corpora | **VERIFIED** |
| BM25 | Lexical retrieval with lifecycle | Real, persisted, stale-aware; real pilot metrics | Larger/benchmark evaluation | **VERIFIED** |
| Dense retrieval | Local embedding model + vector search | NumPy exact search, persistence, staleness; mock vectors only | Install/run MiniLM; remove silent fallback; revision pins | **MOCK-ONLY + P0 defect** |
| Hybrid RRF | Rank fusion with provenance | RRF verified by hand-computed tests; strict readiness | Preserve fused rank; evaluate with real dense | **VERIFIED (logic) / MOCK-contaminated (metrics)** |
| Cross-Encoder | Candidate reranking | Invariants tested (12 + 13); NaN guard | Real CE run; QA/agentic rerank tests | **MOCK-ONLY** |
| Evidence/citations | Provenance-validated evidence and citations | Deterministic IDs, validation, stale/delete handling; probe | Semantic support scoring; human review | **VERIFIED (syntactic)** |
| Grounded QA | Evidence-only answers with citation enforcement | Server-side enforcement, abstention paths; mock LLM | Run Qwen; measure JSON-parse rate and answer quality | **MOCK-ONLY** |
| Evaluation | Measurable, reproducible, separated by track | Metrics, bootstrap CIs, timestamped configs; 9 tests | Effective-backend labelling; larger gold set; human review; real-model runs | **PARTIAL** |
| OCR | OCR for scanned PDFs | Adapter + mocked tests; no OCR executed | Resolve native block (Linux/Kaggle); run OCRia; measure | **BLOCKED / NOT-RUNTIME** |
| Frontend | Upload, search, evidence, QA, traces | Upload/list/delete/parse; `tsc` passes | Build search/QA/citation/trace UI; tests; verify `vite build` | **PARTIAL (≈10%)** |
| Production readiness | Secure, deployable, observable | Localhost dev app with sane validation | Auth, isolation, CI, Docker, LICENSE, atomic writes, observability | **NOT READY** |

---

## Final questions

**1. What exactly does the application do today?** It runs locally as a FastAPI service with a minimal React page. Through the API you can upload a PDF, parse it, build section-aware chunks (BM25 is built automatically), build a dense index (manual), run BM25/dense/hybrid/rerank search, extract validated evidence with citations, ask grounded questions and run a bounded agentic QA loop. On this machine every neural component is mocked or unavailable. The UI only uploads, lists, deletes and parses.

**2. Can a user complete the full PDF-to-grounded-answer workflow?** Via the API, on mock backends: yes (probe 1; the tests). With real models: unknown, never run. In the UI: no. With default config on this host: upload→dense-index succeeds (with silent mock vectors), then `/qa/answer` fails with 503.

**3. Real vs mock vs configured.** *Real:* validation, PyMuPDF parsing, structure, chunking, IDs, BM25, RRF, evidence/citation logic, grounding enforcement, budgets, traces. *Mock/structural:* embeddings (hash vectors), cross-encoder (token overlap), LLM (canned JSON), claim verifier (token overlap, a deterministic heuristic, not a model). *Configured but unexercised:* MiniLM, MS-MARCO cross-encoder, Qwen2.5-1.5B, OCRia-nano, Mistral/LoRA.

**4. Unimplemented original requirements.** FR-API-003/004/006/007; FR-UI-003/004/005 (and most of 001); FR-PAR-004; FR-CIT-003; FR-EVL-005; FR-STA-003/005/012/014 (and the scored parts of 001/002/006/008); FR-RET-009; real conflict handling within FR-AGT-004.

**5. Is the STAIR reproduction achieved?** **No.** Status is BLOCKED; no official data, no model, no training, no scores. The related 6-book HF set was audited, not used.

**6. Is the agentic system genuinely functional?** It functions as designed on mocks and is correctly bounded, traceable and abstaining. It is a **rule-based adaptive pipeline**, not an LLM-driven agent, its conflict detection is test-only, and its benefit over single-pass M9 is unmeasured.

**7. Is the Cross-Encoder integration correct after the recent fixes?** The *logic* is correct on the evidence available: candidate subset, contiguous ranks, descending scores, deterministic ties, provenance and component ranks preserved, non-finite scores rejected, candidate clamp and error paths tested (25 tests, plus probe 1 through evidence/QA/agentic). It is **not** validated with the real cross-encoder, the QA/agentic rerank path has no test, and the fused RRF rank is not preserved. The referenced "M7 post-change verification report" and `reranked_count` do not exist in this repository, so claims relying on them cannot be confirmed.

**8. What remains before real GPU validation?** Fix the silent fallback and effective-backend reporting; make runners record effective backends; add rerank-mode QA/agentic tests; pin model revisions; add timing/VRAM hooks; write the notebook with assertions on effective backends (roadmap below).

**9. Before the project is functionally complete?** Real-model validation; a UI for search, evidence, QA and traces; an ingestion pipeline/status; real conflict detection (or removing the claim); the missing API/UI requirements; a decision on OPEN-UQ-01 (accept NumPy formally).

**10. Before research-ready?** Either obtain official SearchTome or formally approve a differently-named revised experiment; a larger, independently labelled long-document benchmark with a declared review process; real-model Track B/C runs with CIs; human citation/answer review; an ablation demonstrating whether Track C adds value; reproducibility records with git hash and pinned revisions.

**11. Before production?** Authentication, upload hardening and parse isolation, atomic persistence, CI, containerization, LICENSE and dependency-license review (PyMuPDF), observability, dependency lockfile, load/limit testing, and the stale documents reconciled.

**12. Recommended next milestone: "M12: Honest backends and integration hardening," then the Kaggle T4 validation.** Reason: the T4 run is only meaningful if the system can *prove which backend served each result*; today it can silently report mock embeddings as MiniLM, and the rerank-through-QA default path is untested. M12 is small and cheap, and it makes every later measurement trustworthy.

---

## Prioritized roadmap

### A. Must fix before GPU validation

| Item | Depends on | Deliverable | Acceptance criteria |
|---|---|---|---|
| A1. Remove silent embedding fallback (fail loud 503, or explicit `EMBEDDING_ALLOW_MOCK_FALLBACK`) | Approval | Change in `embeddings.py` + tests | Default config without ST → build/search returns error; explicit mock still works; `test_*` updated |
| A2. Effective-backend reporting (`/health` or `/api/system/backends` + fields on hybrid/evidence/QA/agentic responses) | A1 | Additive response fields | Every answer names effective embedding, reranker, LLM, device; mock shown as `mock` |
| A3. Runner labelling from effective backends | A2 | `backend_mode` derived from live backends | Mislabel scenario test fails before, passes after |
| A4. Rerank-mode tests through evidence/QA/agentic | none | ≥4 tests | Cover `/qa/answer` default, `/qa/agentic` rerank, provenance and stale handling |
| A5. Preserve fused rank (`hybrid_rank`) | approval (contract) | Optional field, set in RRF, kept by rerank and evidence | Test shows rank survives through evidence |
| A6. Pin revisions and add timing/VRAM hooks | none | Config + measurement helper | Notebook output records revisions, device, dtype, cold/warm latency, peak memory |

### B. Must validate on GPU (free Kaggle/Colab T4)

| Item | Depends on | Deliverable | Acceptance criteria |
|---|---|---|---|
| B1. Real MiniLM + cross-encoder + Qwen smoke and integration tests | A1–A3, A6 | Executed `-m integration` results | 4 skipped tests run and pass; dimension 384; non-mock IDs |
| B2. Track B/C pilot re-run with real models | B1 | New timestamped results, `backend_mode` all real | Metrics with CIs; mock results preserved |
| B3. Latency/VRAM/p95 profile | B1 | Report | p50/p95 per stage; peak VRAM < 15 GB |
| B4. Qwen JSON-contract and injection checks | B1 | Report | Parse-failure rate, invented-ID rate, injection pass rate recorded |
| B5. LiteParse/OCRia on Linux | none | OCR comparison with scanned PDFs | `scanned_pdfs_measured` > 0; CER or text-recall reported |

### C. Must finish after GPU validation

| Item | Depends on | Deliverable | Acceptance criteria |
|---|---|---|---|
| C1. Frontend: search, results with ranks, evidence/citations, QA, agent trace, status badges, backend badge | A2 | UI + build + tests | Full workflow in browser; abstention distinct; `vite build` green on a permitted host |
| C2. Ingestion pipeline endpoint + status | none | `POST /documents/{id}/ingest` + status | One call yields indexed document or a clear error |
| C3. Real conflict/contradiction detection (or remove the claim) | B2 | Model-based verifier option with its own method name | Evaluated vs structural on labelled conflicts |
| C4. Close OPEN-UQ-01 (NumPy accepted) and reconcile docs | none | Decision entry; README/`00_PROJECT_STATUS.md` updated | No doc says "documentation-only" or "Qdrant-backed" |

### D. Research and evaluation

| Item | Depends on | Deliverable | Acceptance criteria |
|---|---|---|---|
| D1. Track A: obtain official SearchTome or approve a named revised experiment | stakeholder | Manifest + decision | Level declared; no parity claim without Full |
| D2. Larger gold set (≥100 Qs; real long documents; second annotator) | none | Dataset v2 + agreement stats | Documented protocol; kappa reported |
| D3. M9 vs M10 value study with human panel | B2, D2 | Report | Faithfulness/relevancy/support with CIs; honest "no gain" if so |
| D4. Section/page localization and evidence-support metrics | D2 | Runners | FR-CIT-001/002/003 metrics computed separately |

### E. Production

| Item | Depends on | Deliverable | Acceptance criteria |
|---|---|---|---|
| E1. Auth gate; trust-model doc | none | Configurable API key/JWT; docs | Non-localhost run requires credential |
| E2. Upload hardening and tests (stream limits, MIME, magic strictness, encrypted/corrupt/oversize) | none | Code + tests | Memory bounded by limit; all rejection codes tested |
| E3. Parse isolation/timeouts | none | Worker process or subprocess | Hostile PDF cannot hang the API |
| E4. Atomic writes and recovery tests | none | Temp-file + replace | Crash-injection test passes |
| E5. CI + Docker + LICENSE + dependency lock + license review (PyMuPDF AGPL) | none | Workflow, image, files | CI runs backend + Track A + `tsc`; license decision recorded |
| E6. Observability | none | Request IDs, structured logs, metrics | Per-request trace IDs across stages |
