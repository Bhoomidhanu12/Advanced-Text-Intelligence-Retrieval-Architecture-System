# Phase 2 — Integration audit

Date 2026-12-18. Read-only on the project except new files under `notebooks/`. No commit, no install, no model download, no GPU.

## 0. Important framing corrections
1. **"Actual STAIR chunks/backend" does not exist.** Track A (STAIR) is blocked scaffold (`track_a/`, not included). The bundle contains the **Track B** pipeline (structure-aware chunking + BM25/dense/RRF/CE) and **Track C** QA/agentic code over the project-authored 5-PDF pilot corpus. Nothing in it should be described as STAIR or STAIR-like.
2. **The bundle contains uncommitted code.** Source HEAD is `2a64446`, but `backend/app` and `evaluation` include the uncommitted Phase 1 "honest backends" changes (`system_report`, `UnavailableEmbeddingBackend`, `backends` response fields, `evaluation/runners/backend_labels.py`). Commit (your decision) before treating Kaggle results as tied to a commit. `MANIFEST.json` records this (`source_tree_has_uncommitted_changes... = true`). Kaggle results should cite the bundle zip SHA-256.
3. Phase 1 deliberately made default config *real*; on Kaggle that is what we want, but missing packages now give 503, not mock.

## 1. Component map (where the real implementations live)
| Need | Implementation |
|---|---|
| PDF parsing / hierarchy | `services/parsing/{existing_parser,parser_factory,page_normalizer}.py` (PyMuPDF, native bookmarks); LiteParse adapter included but unused (`PDF_PARSER_BACKEND=existing`) |
| Structure-aware chunking | `services/chunking.py` (`section_aware_v1`), `ids.py`, `models/structure.py` |
| BM25 | `services/{bm25_index,retrieval,tokenize}.py` (`rank-bm25`) |
| Dense embedding/retrieval | `services/{embeddings,dense_index,dense_retrieval}.py` (NumPy `.npy`, exact cosine; not Qdrant/FAISS) |
| Hybrid / RRF | `services/{hybrid_retrieval,rrf}.py` (k=60) |
| Cross-Encoder | `services/{reranker,rerank_service}.py` |
| Evidence + citations | `services/{evidence_extract,evidence_validate,evidence_service,evidence_store,citations}.py` |
| Qwen grounded QA | `services/{llm,qa_prompt,qa_service,qa_validate}.py` |
| Agentic verification | `services/agent/*` (structural overlap verifier, not NLI) |
| Status / honesty | `services/backend_status.py`, `GET /api/system/backends` |
| Eval | `evaluation/metrics/{ir,qa}.py`, `runners/*`, datasets below |

## 2. Included files (108 in `MANIFEST.json`, each with origin path + SHA-256)
- `backend/app/**` 66 `.py` (api, models, services incl. `parsing/`, `agent/`), `backend/requirements.txt`, `backend/pytest.ini`.
- `backend/tests/` 7: `conftest.py`, `test_dense_retrieval.py`, `test_reranking.py`, `test_grounded_qa.py` (hold the `@pytest.mark.integration` real-model tests), `test_honest_backends.py`, `test_qa_rerank_integration.py`, `test_agentic_rerank_integration.py` (mock contract tests; `conftest` forces mocks, so they say nothing about models).
- `evaluation/metrics/` 3; `evaluation/runners/` 8: `backend_labels, build_pilot_corpus, experiment_config, run_track_b_retrieval, run_track_c_qa, run_m8_evidence_eval, run_hardware_probe, __init__`; `evaluation/__init__.py`.
- **Dataset/eval files:** `evaluation/datasets/corpus/corpus_manifest.json` + 5 PDFs (`doc01_learning_systems`, `doc02_climate_policy`, `doc03_trade_routes`, `doc04_treatment_brief`, `doc05_system_architecture`); `questions/pilot_questions_v1.json` (25 questions: dev 13 / test 12); `gold_labels/{README.md,pilot_split_index.json}`; `fixtures/{agentic_qa_eval.json,ranking_ci_fixture.json}`; `protocols/annotation_protocol.md`.
- Bundle-authored (8): `README.md`, `requirements-kaggle.txt`, `.env.kaggle.template`, `DATA_AND_LICENSE_NOTES.md`, `phase2/{__init__,kaggle_adapter,verify_bundle,integration_cells}.py`, generated `phase2/phase2_integration_section.ipynb`.
- **Excluded:** `.env*`, venvs, caches, `backend/data`, `evaluation/results/**` (existing results untouched and not copied), `track_a/**`, `evaluation/track_a/**` (SearchTome CC BY-SA), `frontend/**`, `docs/**`, reports, LiteParse comparison runner.
- Original-corpus facts: committed `corpus_hash` is `1a823f14e70f01030c0813205324b363cb7eef6bddf0534370552fdf0b4ad521`. The project skills/docs quote `61568c13…7fe7e`; the manifest in the repo does not match that older figure. Not resolved here; the bundle uses the manifest as committed and `verify_corpus()` checks it.
- Rebuild/verify: `python notebooks/build_phase2_bundle.py`; `phase2/verify_bundle.py`.

## 3. Imports, configuration, environment, paths, model init
- Imports: `app.*` needs `backend/` on `sys.path`; `evaluation.*` needs the bundle root. Runners insert both from `__file__`; the adapter does the same. Verified by extracting the zip to a scratch dir and running everything there.
- Settings: pydantic-settings, env vars (`.env` read from CWD; none shipped). Defaults already request `sentence_transformers`/`cross_encoder`/`huggingface`; `HARDWARE_PROFILE=t4_class` makes `resolve_device` choose CUDA. Template lists every variable; there are no secrets (models are public).
- Paths: all data lives under `DATA_DIR` (absolute path set by adapter); results under `<root>/evaluation/results` (runners) or `PHASE2_OUT`.
- Model init is lazy: embeddings on first dense build/search (real model -> `embedding_model_load_failed` 503 if download/load fails), CE on first rerank, Qwen on first `get_llm_generator` (fp16 on CUDA, `.to(device)`; no `device_map`, so no `accelerate`). Weights download from Hugging Face at first use (Internet On).
- Dependencies missing locally (so nothing real was run): `torch`, `transformers`, `sentence-transformers`. Kaggle supplies torch/transformers; pip adds `sentence-transformers`, `pymupdf`, `rank-bm25`, `pydantic-settings`, `httpx`.

## 4. Can the existing runners run in Kaggle? — **Not directly. Blockers and smallest adapter**
| # | Blocker | Adapter (`phase2/kaggle_adapter.py`, no project file edited) |
|---|---|---|
| 1 | Every runner calls `build_corpus()`, which **regenerates the PDFs with the local PyMuPDF** and rewrites the manifest (`created_at`). Bytes/sha256/`corpus_hash` can change; it also silently writes into `evaluation/datasets`. | `patch_corpus_builder()` swaps `build` for `verify_corpus()` (hash check, no writes) before the runner is imported. |
| 2 | Runners use `os.environ.setdefault`, defaulting to **mock** backends and `EMBEDDING_DIMENSION=32`. Unset env = mock run. | `configure_env()` force-sets real backends and dim 384. |
| 3 | Track C: if torch/transformers are missing it silently sets `LLM_BACKEND=mock`. (Output is labelled honestly after Phase 1, but the run would still be mock.) | `require_effective(client)` aborts first when any component is not real. |
| 4 | Track C runner uses `retrieval_mode="hybrid"` only; it does **not** exercise rerank. Track B covers rerank through `/api/search/rerank`. | Notebook cells exercise QA/agentic with `rerank`; runner unchanged. |
| 5 | `git_commit()` is `None` (no `.git` in the bundle); `package_versions()` fine. | Record bundle zip SHA-256 + printed versions. |
| 6 | Runners overwrite `evaluation/results/processed/*_latest.json` pointers. | Safe in the bundle (separate tree; stamped files kept); original results not copied. |
| 7 | Track B `_ensure_env`/Track C assert `dense-index == 200`; a failing real backend aborts the run with an assertion (loud, correct). Track B records dense-build errors and marks arms blocked. | none needed |
So: **Track B runner reusable via the adapter; Track C runner reusable via the adapter with caveats 3-4; M8 runner reusable.** Dry run: Track B runner executed in the scratch copy under explicit mocks and produced `bm25` in `summary` and dense/hybrid/rerank only in `diagnostic_summary` (correct separation). Real runs were not attempted.

## 5. Notebook integration section (what it does, requirement by requirement)
| Requirement | Cell / mechanism |
|---|---|
| Real MiniLM embeddings for actual chunks | §2: project `/dense-index?force=true`; asserts `kind=real`, non-`mock/` id, dim 384 |
| Actual BM25 + dense retrieval | §3: `/api/search`, `/api/search/dense`; recall@5 / MRR@10 vs gold-token relevance (same rule as the runner) |
| Hybrid/RRF | §3: `/api/search/hybrid`; checks `hybrid_score` and effective backend |
| Hybrid candidates -> real CE | §4: `/api/search/rerank`; asserts `bm25_rank`/`dense_rank` unchanged, CE `kind=real`, inference succeeded |
| Real evidence + citation IDs -> Qwen | §5: `/api/evidence/extract` (rerank) then project `get_llm_generator().generate_json` on the same prompt-truncated evidence, then full `/api/qa/answer` |
| Validate citation IDs against supplied evidence | §5: raw Qwen JSON parse rate and count of invented evidence IDs *before* grounding; asserts final claims ⊆ supplied evidence IDs and citations ⊆ M8 citations |
| Insufficient-evidence abstention | §6: gold-labelled `unanswerable` questions (human-authored, not synthetic) plus an empty-retrieval case (asserts no LLM call) |
| Latency/throughput/GPU memory | helpers `timed` (CUDA-synced), `stats` (mean/p50/p95), `gpu_snapshot`; embeddings chunks/s, rerank pairs/s; Qwen tokens/s is **not** measured (project exposes no token counts) |
| Real vs mock vs unavailable | §8: `components_by_kind`, `backend_mode`, `benchmark_eligible` from `/api/system/backends`; real mode aborts on any non-real |
Also §7: agentic (M10) in rerank mode. Dev split by default; the unanswerable set on dev has 1 question (test has 1 unanswerable + 1 conflicting), so abstention evidence is anecdotal.

## 6. What was validated here (all offline)
- Bundle builds deterministically; zip extracted to scratch; `verify_bundle.py`: 108 files, 0 problems.
- Cells executed end to end in the scratch copy under `PHASE2_MODE=mock_dryrun`: all assertions passed, results labelled MOCK, `benchmark_eligible=false`. This proves wiring and imports, not model behaviour. (The mock LLM "answered" an unanswerable question; ignore, it is a mock.)
- Original project: `git status` shows no change to datasets, fixtures or results; only `notebooks/` is new.
- Real-mode branches (`require_effective`, `kind == "real"` asserts, GPU helpers) are **untested** until run on a T4.

## 7. Remaining risks / blockers
1. Real-model behaviour unvalidated; Kaggle run is the first real test (HF download, `torch_dtype` deprecation warning, memory ~ small: MiniLM+CE+Qwen-1.5B fp16 should fit 15 GB, unmeasured).
2. Model revisions unpinned by default (non-reproducible); pin after first run.
3. Pilot scale: dev 12 answerable / test 10; CIs would be descriptive; no benchmark claims from smoke.
4. Gold relevance uses token containment heuristic from human-authored gold tokens; semantic review pending.
5. Bundle contains uncommitted code (see §0.2); repo has no LICENSE (bundle is private-only).
6. Cross-encoder MS MARCO weights carry research-oriented terms; check before any commercial use.
7. Offline mock dry-run output directory `_dryrun_results_MOCK` is excluded from the zip but may exist locally in scratch only.

## 8. Licence / redistribution
Pilot corpus and questions: project-authored, CC0-1.0, redistributable. Track A / SearchTome (CC BY-SA) excluded. Code: no LICENSE, keep bundle private. Model weights are not bundled; see `phase2_bundle/DATA_AND_LICENSE_NOTES.md`.

---
# Phase 2B addendum (supersedes the 108-file bundle and the runner/cell findings above)

Bundle: 114 files, zip SHA-256 `c46ffcdae9d1f7770d9257fb68be6c94dccb8052ec38a6d361058ab3cbac8732` (see `phase2_bundle/MANIFEST.json`/`MANIFEST.sha256`). No file under `backend/app`, `backend/tests` or `evaluation/` in the repo was changed in Phase 2B; only `notebooks/` content.

| Defect | Resolution | Status |
|---|---|---|
| D1 runner imported before patch regenerates corpus | `patch_corpus_builder()` also patches already-imported runner modules; regression test `test_d1_...` | **PASS (offline)** |
| D2 IndexError on abstaining last response | LLM evidence/raw output captured by a spy on `generate_json`; no dependence on the last response | **PASS (offline, mock)** |
| D3 CE input not proven | `rerank_with_spy` + `ce_input_matches_hybrid`: pairs scored must equal the hybrid candidate list (text, order, query) | **PASS (offline, mock)**; real run pending |
| D4 supplied evidence mismatch | the evidence is captured from the actual `/api/qa/answer` call, not recomputed | **PASS (offline, mock)** |
| D5 labelling | JSON sections `automated_checks`, `gold_token_proxy_metrics`, `human_review` (pending packets); `benchmark_eligible` always false | **PASS** |
| D6 Transformers 5.20.2 / ST 5.7.0 via project classes | `compat_checks.run_compat` (embedding shape/norm, CE ordering, Qwen load incl. `torch_dtype` warning capture, JSON parse) | **BLOCKED until run on Kaggle** (reports BLOCKED, never PASS, when packages are absent) |
| D7 Qwen JSON behaviour | per-question `json_parse_ok`, `raw_invented_evidence_ids`, `llm_errors` | **BLOCKED until Kaggle** |
| Revision pinning | `pin_revisions()` resolves exact commit shas at run time (cannot be pre-resolved offline; none were guessed) and records them; pre-pin via env | **BLOCKED until Kaggle** (needs network) |

Tests: 13 offline adapter tests pass; 7 integration tests (real-mode strict) pass in `mock_dryrun` wiring mode only and skip unless `PHASE2_MODE` is set; notebook cells ran end to end in mock dry run (99 PASS, 0 FAIL, 4 BLOCKED compat checks). Project suite 241 passed / 4 skipped; Track A 11 passed.
Dev-only: `assert_dev_only` refuses `test` (and the split-ignoring M8 runner) unless `PHASE2_CONFIG_FROZEN=yes`; dev questions = 13 (12 answerable, 1 unanswerable); no test question is loaded into results.
Architecture preserved: Qwen receives evidence IDs only; a check proves no citation ID appears in the prompt; citations are validated against the M8 store.
