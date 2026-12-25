# STAIR final completion matrix

Last updated: 2026-12-21, after the D1 final review and commit and the read-only audit of the historical Kaggle Phase 2B notebook. Maintained per the master completion plan. Status values: NOT_STARTED, IN_PROGRESS, BLOCKED_EXTERNAL, BLOCKED_DECISION, IMPLEMENTED_UNVERIFIED, VERIFIED, FAILED. A stage is not marked VERIFIED while any acceptance criterion is unverified. Git state: D1 is committed (`1f8390a`); the CI workflow and pinned requirements are committed (`047cd68`); the documentation and environment profile (this matrix, `README.md`, `docs/ENVIRONMENT.md`, `backend/requirements-gpu.txt`) is committed (`42a62b6`); nothing has been pushed, and the CI workflow has never run on GitHub.

**Local-only references.** The labels "D0" (for example "D0 H-2") and "Phase 2B", and the file named in the Phase 2B section below, refer to audit documents under `docs/audit/` that are **not committed** (`PHASE_D0_FULL_STACK_INTEGRATION_AUDIT.md`, `PHASE2B_ARTIFACT_RECONCILIATION.md`) and are therefore absent from a fresh clone. They are historical audit evidence, not links a reader of this repository can follow. `track_a/`, `evaluation/track_a/`, `docs/track_a/` and `notebooks/` are also uncommitted.

## Matrix

| Stage | Requirement | Implemented | Automated tested | Browser tested | Real-model tested | Security tested | Deployment tested | Evidence | Status |
|---|---|---|---|---|---|---|---|---|---|
| D1 | Backend hardening | yes | yes (mock backends) | no (no UI change) | n/a | partly (upload bounds, temp-file cleanup; no auth work) | no | `backend/tests/test_d1_hardening.py` (21 tests); full backend 324 passed / 4 skipped; Track A 11 passed; launch-from-unrelated-cwd smoke; final review 2026-12-21 (15 of 20 scratch mutations caught, then the 2 gaps it found were closed by a finite bounded-read fake and a lifespan sweep test) | **VERIFIED** for the D1 scope below (see limitations) |
| D2 | Reproducible environment | yes (pinned CPU/dev/GPU requirement files, `docs/ENVIRONMENT.md`) | yes: 323 passed / 4 skipped in a clean CPU venv at D2 time (324 / 4 after the D1 tests were extended); frontend clean `npm ci` copy 251 passed at D2 time, 259 passed on 2026-12-21 | no (no UI change) | **no**: torch cannot even be imported on this machine (Application Control) | no | no | `backend/requirements{,-dev,-gpu}.txt`; verification table in `docs/ENVIRONMENT.md` | **IMPLEMENTED_UNVERIFIED** for the GPU profile (installs and resolves; never run on a GPU from these requirement files, although the same two package versions ran on a Kaggle T4 in the historical notebook); **VERIFIED** for the CPU/dev profile and the frontend install |
| D3 | Real-model integration | no (current HEAD) | no | no | **historical only**: real MiniLM, CrossEncoder and Qwen ran once on a Kaggle T4 (2026-12-18, interactive, older snapshot); **not on current HEAD** | no | no | see "Real-model evidence" below; nothing reproduced on the current commit, no committed or retrievable result file, no human evaluation, React frontend not exercised against real models; `torch`/`transformers`/`sentence_transformers` not installed here | **NOT_COMPLETE**: the historical run is supporting evidence only; current-HEAD integration is NOT_STARTED and needs a committed, reproducible T4 run (**BLOCKED_EXTERNAL**) |
| D4 | Evaluation repair | no | no | no | no | no | no | open items from D0: test-split use in M11, mock arms, the earlier M11 report recorded corpus hash `61568c…` from a different corpus build, whereas the current manifest and the historical Phase 2B run use `1a823f…`, so M11 results do not correspond to the current corpus; no provenance in results | NOT_STARTED |
| D5 | Research validation | no | no | no | no | no | no | depends on D3 and D4; human review needs user approval | NOT_STARTED |
| D6 | Security and reliability | no | no | no | no | no | no | no authentication or isolation exists (D0 H-2, from the uncommitted D0 audit) | NOT_STARTED, will need **BLOCKED_DECISION** (auth design) |
| D7 | Deployment and release | no | no | no | no | no | no | a CI workflow exists (`.github/workflows/ci.yml`, committed in `047cd68`) but has **never run on GitHub**; no container or production serving exists | NOT_STARTED |

## Baseline (before D1, 2026-12-20)

| Suite | Result |
|---|---|
| Backend pytest (mock backends) | 303 passed, 4 skipped (missing `sentence_transformers`, `transformers`; LiteParse DLL blocked by Application Control), 0 failed |
| Frontend tests | 251 passed, 0 failed; both typechecks clean; production build succeeds (259 passed by 2026-12-21; later frontend work added tests) |
| Track A tests | 11 passed |

Existing user work was inventoried first (see Git scope below) and is unchanged by D1 except where listed.

## D1 — what was done

| Item | Change | Files | Evidence |
|---|---|---|---|
| A. Upload safety | Upload is read in 1 MiB chunks and rejected with 413 as soon as it passes `MAX_UPLOAD_BYTES`; the PDF is validated **before** anything is written to the store; a failed write removes the half-created document. Memory is bounded by the limit, not unlimited. API contract unchanged. | `backend/app/api/documents.py` | `test_valid_upload_still_works`, `test_empty_upload_*`, `test_invalid_pdf_*`, `test_oversized_upload_is_413_*`, `test_read_is_bounded_and_stops_early`, `test_failed_write_leaves_no_persistent_residue`, `test_upload_contract_unchanged` |
| B. Data path | `DATA_DIR` default is `backend/data` (the same place existing data already lives, so **no migration**); a relative `DATA_DIR` resolves against the backend directory; `.env` is read from the backend directory, not the CWD. Startup logs the resolved data root and removes stale `.tmp-*.part` files. | `backend/app/config.py`, `backend/app/main.py` | `test_data_root_is_independent_of_launch_directory` (repo root, backend, unrelated dir via subprocess); `test_relative_data_dir_resolves_against_backend_not_cwd`; manual server run from an unrelated directory logged the data root and created no stray `data/` |
| C. Atomic persistence | New helper writes to a temp file, fsyncs, then `os.replace`. Applied to document metadata, parse results, chunks, PDF bytes, BM25 and dense artifacts and registries, dense vectors (`.npy`), evidence/citation records and their index, and agent traces. File formats unchanged. | `backend/app/services/atomic.py` (new), `storage.py`, `bm25_index.py`, `dense_index.py`, `evidence_store.py`, `agent/trace_store.py` | `test_atomic_write_*`, `test_interrupted_write_keeps_the_previous_file`, `test_failed_replace_cleans_temp`, `test_atomic_npy_roundtrip`, `test_sweep_*`, `test_existing_file_formats_still_load` |
| D. Concurrency | Lazy construction of the LLM, reranker and embedding backends is serialised with a lock and re-checked inside it, so concurrent first requests load the model once. | `llm.py`, `reranker.py`, `embeddings.py` | three `*_loaded_once_under_contention` tests (8 threads, slow constructor). A mutation check with the LLM lock removed made the test fail, so the test does detect the race. Also `test_concurrent_uploads_all_succeed_and_are_distinct`. |
| E. Timeouts | `agent_timeout_seconds` is documented in code as advisory: it is checked between steps and cannot interrupt a model load or active call. No behaviour change. | `backend/app/config.py` | description text only |

### D1 limitations (not fixed, stated plainly)
- Concurrent read-modify-write of the same document's metadata is still last-writer-wins. Atomic writes prevent torn files, not lost updates. No per-document lock was added.
- Upload memory is bounded by `MAX_UPLOAD_BYTES` (default 50 MiB per request), not streamed to disk; many parallel large uploads can still use that much memory each.
- Starlette parses the multipart body, spooling it to a temporary file, **before** the endpoint runs. An oversized upload is therefore still fully received to disk before the 413; the early stop bounds memory in the handler only. There is no `Content-Length` precheck.
- `os.replace` can fail with `PermissionError` on Windows if another process (sync client, antivirus) holds the destination open. The data directory here is under OneDrive. Not reproduced; there is no retry.
- Temporary files are created 0600, so persisted artifacts on POSIX change from the previous default mode (0644) to 0600.
- Atomicity is per file, not per set: a crash between the dense `meta` and `.npy` writes can leave new metadata with old vectors. Search then skips that index with a count-mismatch warning.
- `EvidenceStore._index_document` is an unlocked read-modify-write of the per-document index; concurrent builds can lose an ID, so a document delete could leave an orphaned evidence record.
- Model locks cover construction only. `generate`, `predict` and `encode` on a shared model still run concurrently. A failed (unavailable) embedding load is not cached, so concurrent callers retry it one after another.
- The `.env` file is now read from `backend/`; a `.env` in the repository root or another launch directory is silently ignored.
- Real generation/embedding/rerank calls still cannot be interrupted; D1 did not add model-call timeouts because no real backend can be exercised here.
- Contention tests use mock backends with an artificial slow constructor. They prove the locking logic, not real model load behaviour.
- Single-process only; multiple worker processes would not share these locks.
- No test kills the process mid-write (only injected exceptions and a failed replace).
- Verified on Windows only.

### Git scope
Committed as `1f8390a` (`fix(backend): harden persistence and upload handling`), 14 files: `backend/app/{api/documents,config,main}.py`, `backend/app/services/{storage,bm25_index,dense_index,embeddings,evidence_store,llm,reranker}.py`, `backend/app/services/agent/trace_store.py`, `.env.example`, and the added `backend/app/services/atomic.py` and `backend/tests/test_d1_hardening.py`. A read-only final review found no critical defects (its non-critical findings are the limitations above). Protected files untouched. Not pushed.

## D2 — what was done

| Item | Result | Evidence |
|---|---|---|
| Pins | `requirements.txt` now pins the 8 direct runtime dependencies to the exact versions the suite passed with (fastapi 0.168.1, uvicorn 0.58.0, python-multipart 0.0.34, pydantic 2.14.4, pydantic-settings 2.16.4, pymupdf 2.2, rank-bm25 0.2.2, numpy 2.5.5). No version was upgraded; they are the versions already in the project `.venv`. Transitive packages float (starlette resolved 1.11.2 in the clean venv vs 1.10.0 in `.venv`; tests pass on both). | `backend/requirements.txt` |
| Profiles | `requirements-dev.txt` adds pytest 9.2.0 and httpx 0.29.0 (previously mixed into the runtime file). `requirements-gpu.txt` adds `transformers==5.20.2` and `sentence-transformers==5.7.0`; torch is intentionally unpinned (Kaggle/Colab ship a CUDA build). Those two versions come from the Phase 2B notes and were confirmed to resolve and install in D2; D2 ran no model. The same two versions were later seen running on a Kaggle T4 in the historical notebook (see "Real-model evidence"), which installed unpinned ranges, not these files. | `backend/requirements-dev.txt`, `backend/requirements-gpu.txt` |
| Clean CPU environment | new venv outside the repo: installs, `app.main` imports, uvicorn started from an unrelated directory (`/api/health` 200; the original D2 record said all three backends reported as mock, which holds only with the mock settings applied. With default settings they report `unavailable`, re-checked 2026-12-21), backend tests **323 passed, 4 skipped, 0 failed** | `docs/ENVIRONMENT.md` |
| Existing `.venv` | untouched (no torch/transformers/sentence-transformers in it); suite re-run there: 323 passed, 4 skipped (took 279 s this time vs ~30 s before; cause not investigated) | pytest output |
| GPU profile install | separate clean venv: `requirements-dev.txt` + `requirements-gpu.txt` + CPU torch 2.16.0 installed; `pip check` clean; backend tests there: **323 passed, 1 skipped, 3 errors**. The 3 errors are the optional real-model tests; they error instead of skipping because `import torch` is blocked and they only skip on a missing module. | `docs/ENVIRONMENT.md` |
| Application Control | `import torch` fails with "An Application Control policy has blocked this file" (so `sentence_transformers` fails too); LiteParse native module blocked the same way. PaddlePaddle was not tried. Documented. | observed in both venvs |
| Frontend | in a scratch copy: `npm ci`, both typechecks, `npm test` (251 passed), `npm run build` all succeeded. The repo `frontend/node_modules` and lockfile were not touched. `npm audit` at D2 time: 0 production vulnerabilities, 1 moderate dev-only advisory (esbuild via vite). Re-run 2026-12-21 on a fresh checkout of committed HEAD: 0 production vulnerabilities and **2 dev-only advisories (1 critical in vite ≤ 6.4.5, 1 moderate in esbuild ≤ 0.24.2)**, dev server only, which listens on localhost by default. The fix needs a major vite upgrade, **not applied** (decision for you). | scratch run |
| Docs | new `docs/ENVIRONMENT.md`; `README.md` quick start now points to the dev/GPU files, uses `npm ci`, and no longer claims "M0 + M1"; `.env.example` corrected (file belongs in `backend/`, `DATA_DIR` semantics after D1). | git diff |

### D2 limitations
- D2 did not run the GPU profile on a GPU (here torch 2.16.0 CPU was used and torch cannot be imported). Separately, `transformers 5.20.2` and `sentence-transformers 5.7.0` with torch 2.11.0+cu130 and huggingface-hub 1.33.0 were observed working on a Kaggle T4 in the historical notebook, on an older snapshot and with unpinned installs. The `requirements-gpu.txt` pins themselves, and current HEAD, have not been run on a GPU.
- `transformers` 5.x deprecates the `torch_dtype=` argument used in `app/services/llm.py`. The Phase 2B notes expect a warning, not a failure. It was not exercised and the code was not changed.
- No model was loaded or executed; installation and `pip check` success say nothing about model behaviour.
- Only Python 3.12 on Windows was tried. No Linux, no other Python/Node versions.
- The exact pins in `requirements.txt` (numpy, pydantic, …) may replace packages preinstalled on Kaggle/Colab; the Kaggle image in the historical notebook had Python 3.13.16 (the pins were tested only on 3.12, so the pins on 3.13 are untested). Unverified.
- On 2026-12-21 one fresh `npm ci` scratch copy failed `vite build` once with `ERR_DLOPEN_FAILED` (Application Control blocking Rollup's native module); the repo's own `node_modules` built, and a later fresh checkout of committed HEAD built successfully (259 tests, both typechecks clean). The failure was intermittent or location-dependent and was not diagnosed. The CI workflow has not run on GitHub, so the Linux build is unproven.
- Transitive dependencies are not locked.
- The suite timing difference (30 s vs 279 s) in the existing `.venv` was not diagnosed.

### D2 git scope
`backend/requirements.txt`, `backend/requirements-dev.txt`, `docs/ENVIRONMENT.md` (first version) and the CI workflow are committed in `047cd68`; `.env.example` in `1f8390a`. `README.md`, `backend/requirements-gpu.txt`, this matrix and the first round of 2026-12-21 corrections to `docs/ENVIRONMENT.md` are in `42a62b6`; a later documentation-correction round (README 503/409 behaviour, `npm audit`, default backend status) is in the commit that follows `42a62b6`. No application code, tests, datasets or protocols changed in D2. Scratch environments live outside the repository. Not pushed.

## Phase 2B artifact reconciliation (2026-12-20)
See `docs/audit/PHASE2B_ARTIFACT_RECONCILIATION.md` (a local file that is **not committed yet**, so it is absent from a fresh clone). Local bundle verified (114 files match `MANIFEST.json`; zip SHA-256 matches the recorded value; zip = 116 entries / 671,963 bytes, which numerically matched the Kaggle dataset's 116 files / ~672 KB; on 2026-12-21 the downloaded Kaggle dataset was compared file by file and is **byte-identical (116 of 116) to the local bundle**). The bundle holds code and data only: no results, 0 notebook outputs, no pinned model revisions. It is also **stale versus the current code (19 of 99 project files differ)**. A GPU result **does** now exist as notebook-embedded output from a notebook that used this bundle; see the next section. D3 is still not complete.

## Real-model evidence: historical Kaggle T4 run (audited read-only, 2026-12-21)

Source: private Kaggle notebook `dharanilmp/notebooka882012f69`, an interactive session that started 2026-12-18 09:26 UTC, run against the Phase 2B dataset above. The evidence is the outputs saved inside the notebook (81 cells, 104 outputs, 1 scratch `SyntaxError`). The notebook has **no committed session**: its output version and the `phase2_results.json` (about 50 KB) it wrote are not retrievable. The notebook and dataset copies were downloaded to a scratch folder outside this repository. Nothing was re-run.

| Capability | Status | Evidence |
|---|---|---|
| Real MiniLM embeddings on a Kaggle T4 | Seen | notebook outputs: 384-dimensional, L2-normalised; 22 chunks indexed |
| Real CrossEncoder reranking | Seen | notebook outputs: relevant candidate ranked first; 51 pairs scored |
| Real Qwen2.5-1.5B-Instruct inference | Seen | notebook outputs: JSON parse rate 1.0 and 0 invented evidence IDs on 12 questions; peak GPU memory about 5.4 GB |
| Existing FastAPI backend exercised | Yes | the project's own app driven through its test client with the real backends forced by environment variables |
| Current HEAD validated | **No** | the bundle is stale (19 of 99 files differ) and predates D1 hardening and the agent fixes |
| React frontend to FastAPI to real GPU model | **Not validated** | no browser or UI run against real models |
| Reproducible committed GPU run | **No** | interactive, uncommitted, result file unretrievable |
| Human evaluation | **Not completed** | review packet prepared; recorded as skipped |

Recorded facts: Tesla T4 (14.56 GB); torch 2.11.0+cu130; transformers 5.20.2; sentence-transformers 5.7.0; huggingface-hub 1.33.0; Python 3.13.16. Model revisions were resolved from the `main` branch at run time, not fixed in advance (MiniLM `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, CrossEncoder `233902d25c440f23af6f7d6e94d2946bac0bee0a`, Qwen `989aa7980e4cf806f80c7fef2b1adb7bc71aa306`). Backend mode `bm25=real;dense=real;rerank=real;llm=real`; 108 automated checks passed, 0 failed; dev split only (the held-out test split was not used); the single unanswerable question abstained; of 4 agentic questions 3 were answered and 1 ended `partially_answered` at `max_iterations_reached`. Corpus hashes: the current repository manifest at HEAD records `1a823f14…` (recomputed from the manifest and matching the PDFs), and the historical Phase 2B run used the same `1a823f14…`. The earlier M11 report (`evaluation/reports/M11_FINAL_RESULTS.md`) recorded `61568c13…`, which came from a different corpus build; that difference is the open D4 item, not a difference between the Phase 2B run and the current manifest.

Limits: 5 synthetic documents and 12 to 13 questions; the retrieval figures (recall@5 1.0, MRR@10 0.96 to 1.0) are proxy numbers on that tiny corpus, not quality evidence. This is not a benchmark, not evidence of answer correctness or semantic support, and not a completed D3. An earlier attempt, `dharanilmp/m11-3-real-model-validation`, has Kaggle status `ERROR` and was not inspected.

## Pending decisions and external blockers

| Item | Type | Needed |
|---|---|---|
| D2 | BLOCKED_DECISION (minor) | Whether to upgrade vite past the dev-only vite and esbuild advisories (1 critical, 1 moderate as observed 2026-12-21; 0 production; major upgrade, not done); whether to lock transitive Python dependencies |
| D3 | BLOCKED_EXTERNAL | A fresh bundle built from current HEAD, then a **committed** ("Save & Run All") Kaggle/Colab T4 run with Hugging Face access and fixed model revisions; results and artifact hashes returned by the user. Dev split only. The Kaggle token that was shared in conversation should be revoked. |
| D4 | BLOCKED_DECISION (likely) | Approval before changing evaluation data/protocols or reconciling the corpus hash |
| D5 | BLOCKED_DECISION | Approval to expand the question set and to recruit reviewers |
| D6 | BLOCKED_DECISION | Choice of authentication approach (provider, user store) |
| D7 | BLOCKED_EXTERNAL | Hosting/domain/credentials for an actual deployment |

## Exact next action
D3 is **not complete**. A historical interactive Kaggle T4 run shows the model stack can run on a free T4, but it used an older snapshot and is not reproducible. This machine still cannot import torch, so the proof must be a fresh run elsewhere. Recommended sequence, each step separately reviewed: (1) these documentation corrections; (2) a new Phase 2B bundle built from current committed HEAD (original bundle and notebook preserved, fixed model revisions, held-out test split untouched), run on a Kaggle T4 as a committed session that saves `phase2_results.json`, environment details, model revisions and artifact hashes, and is checked against the source commit; (3) only then, validate the existing React frontend against the existing FastAPI backend with real models, without a second API server or duplicated model adapters. None of steps 2 and 3 has been started.
