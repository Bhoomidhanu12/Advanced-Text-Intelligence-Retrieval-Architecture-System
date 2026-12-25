# Environment and installation reference

What is written here was verified on 2026-12-20 unless it says otherwise. "Installs" and "imports" are not "works": **no real model (MiniLM, CrossEncoder, Qwen) has been executed with the environments verified in this file**. A separate, historical Kaggle T4 notebook run did execute all three on an older snapshot of the backend; see "Historical GPU evidence" below for what it does and does not show. See `docs/audit/STAIR_FINAL_COMPLETION_MATRIX.md` for the evidence behind each statement.

## Supported platforms

| Item | Verified | Notes |
|---|---|---|
| Python | 3.12.10 (Windows 11) | No other Python version has been tried. `requirements.txt` pins were chosen for 3.12. |
| Node / npm | 24.16.0 / 11.13.0 | `package.json` has no `engines` field; other versions are untested. `package-lock.json` is lockfile v3. |
| OS | Windows 11 | Linux (Kaggle/Colab) is the GPU target. A historical Kaggle T4 notebook run on Linux (Python 3.13.16) exists for an older snapshot; nothing from this file's verified environments has run on Linux. |

## Dependency profiles (backend)

| File | Purpose | Contents |
|---|---|---|
| `backend/requirements.txt` | Runtime, CPU, mock-capable | Exact versions of the 8 direct dependencies the test suite passed with |
| `backend/requirements-dev.txt` | Tests | `-r requirements.txt` + pytest, httpx |
| `backend/requirements-gpu.txt` | Real models (T4 target) | `-r requirements.txt` + `transformers==5.20.2`, `sentence-transformers==5.7.0` |
| `backend/requirements-storage.txt` | Optional PostgreSQL + Qdrant adapters | `-r requirements.txt` + `psycopg[binary]==3.2.13`, `qdrant-client==1.13.3` |

Only direct dependencies are pinned. Transitive packages float: a clean install resolved `starlette 1.11.2` while the older project `.venv` has `1.10.0`; the suite passed on both.

`requirements.txt` pins `numpy==2.5.5` and the other runtime packages exactly. Kaggle and Colab images preinstall their own `numpy`, `pydantic` and friends, so installing these pins there can replace preinstalled packages. Whether that is harmless on those images is **unverified**. The Kaggle image used in the historical notebook run (2026-12-18) had Python **3.13.16**, while these pins were tested only on 3.12, and that run installed unpinned `>=` ranges from the bundle's `requirements-kaggle.txt`, not these files, so the pins on Python 3.13 are untested.

`torch` is **not** pinned in `requirements-gpu.txt`. Kaggle and Colab images ship a CUDA build, and reinstalling it can break the driver match. On a bare machine install it yourself (CPU: `pip install torch --index-url https://download.pytorch.org/whl/cpu`; CUDA: the wheel matching your driver). `transformers 5.20.2` requires `torch>=2.6` when you use its torch extra, and `sentence-transformers 5.7.0` requires `torch>=1.11`. The code does not use `accelerate`, so it is not installed.

LiteParse/OCRia-nano is optional and not needed by default (`PDF_PARSER_BACKEND=existing`). It is not in any requirements file; see the comment in `requirements.txt`.

## Install

```bash
# CPU / mock backends (development, tests)
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows;  source .venv/bin/activate elsewhere
pip install -r requirements-dev.txt
python -m pytest -q

# real-model profile (GPU host such as Kaggle/Colab T4)
pip install -r requirements-gpu.txt
```

Frontend: `cd frontend && npm ci && npm test && npm run build` (use `npm ci`, not `npm install`, to honour the lockfile).

## Configuration

Settings come from environment variables or `backend/.env` (read from the backend directory, **not** from the current directory). A template is `.env.example` at the repository root; copy it to `backend/.env`.

- `DATA_DIR` defaults to `backend/data`. A relative value is resolved against `backend/`; use an absolute path for anything else. The resolved path is logged at startup (`Data root: ...`).
- Document metadata defaults to the filesystem catalog (`DOCUMENT_METADATA_BACKEND=filesystem`). Dense search defaults to NumPy (`VECTOR_STORE_BACKEND=numpy`). Optional PostgreSQL/Qdrant services are defined in `docker-compose.yml`; selecting them without a reachable service fails loudly (`storage_unavailable` / `vector_store_unavailable`). When `VECTOR_STORE_BACKEND=qdrant`, dense search queries Qdrant using the same MiniLM vectors and provenance payload. `QDRANT_URL` may be omitted to use local on-disk Qdrant (`QDRANT_PATH`, default `data/qdrant`). PostgreSQL is published on host port `5433` (`DATABASE_URL=postgresql://stair:stair@127.0.0.1:5433/stair`) so localhost does not collide with another process bound to `5432`. `/api/health` reports the selected storage backends and whether they are reachable.
- The default backends are the **real** ones (`EMBEDDING_BACKEND=sentence_transformers`, `RERANKER_BACKEND=cross_encoder`, `LLM_BACKEND=huggingface`). Without the GPU profile installed (and without the mock settings below) `/api/system/backends` and `/api/health` report embedding, reranker and LLM as `unavailable`, and the app does not silently fall back to mocks: dense index and dense search return 503 (`embedding_backend_unavailable`), while hybrid, rerank, QA and agentic QA return 409 (`dense_index_unavailable`). BM25 indexing and search work. (Observed on committed HEAD `42a62b6` in a clean CPU venv, 2026-12-21.) To run the mock profile set `EMBEDDING_BACKEND=mock`, `RERANKER_BACKEND=mock`, `LLM_BACKEND=mock` (and `EMBEDDING_DIMENSION=32` if you want small vectors).
- No secrets are required. Models are public Hugging Face repositories downloaded on first use; model revisions are unpinned unless you set `*_MODEL_REVISION`.
- The frontend calls relative `/api` URLs. In development the Vite proxy forwards them to `127.0.0.1:8000`. There is no production serving configuration yet (Stage D7).

## Windows Application Control limitation

On the machine used for this audit an **Application Control policy blocks unsigned native modules**. Observed, not assumed:

| Package | Result |
|---|---|
| `liteparse` (`_liteparse` native extension) | `DLL load failed ... An Application Control policy has blocked this file`; the LiteParse adapter test skips |
| `torch` 2.16.0 CPU wheel (`torch._C`) | `import torch` fails with the same message, so `sentence_transformers` also fails to import. `transformers` alone imports (it loads torch lazily) |
| PaddlePaddle | not installed or tried here; the same policy would be expected to apply to its native libraries (not verified) |

Consequences:
- Real embedding, reranking and Qwen generation **cannot run on this Windows machine**. They need a host where native wheels are allowed (Kaggle/Colab, Linux, or a Windows machine without that policy).
- In an environment where `torch` is installed but blocked, the three optional real-model tests (`test_optional_sentence_transformers_integration`, `test_optional_hf_llm_smoke`, `test_optional_cross_encoder_integration`) **error** with `torch can only be initialized once per process` instead of skipping, because they only skip on a missing module. That is an environment artefact, not an application defect; the tests were not changed.
- With the CPU profile (no torch) the same tests skip cleanly.

## Verification record (D2)

| Check | Environment | Result |
|---|---|---|
| Install `requirements-dev.txt` | clean venv (CPU profile) | succeeded; the 8 direct pins resolved exactly |
| App import + `uvicorn` startup from an unrelated directory | clean CPU venv | `/api/health` 200. The original D2 record said `/api/system/backends` reported all three backends as mock; it did not state the settings used, so treat that as true only with the mock settings applied. With default settings (re-checked 2026-12-21 on committed HEAD) all three report `unavailable` |
| Backend tests | clean CPU venv | 323 passed, 4 skipped (missing `sentence_transformers`, `transformers`, `liteparse`) |
| Install `requirements-dev.txt` + `requirements-gpu.txt` + CPU `torch` | separate clean venv | succeeded; `pip check` reports no broken requirements; resolved `transformers 5.20.2`, `sentence-transformers 5.7.0`, `huggingface_hub 2.8.0`, `tokenizers 0.23.3`, `safetensors 0.8.0`, `torch 2.16.0` (CPU) |
| `import torch` | that venv | **blocked** by Application Control (see above) |
| Backend tests | that venv | 323 passed, 1 skipped, 3 errors (the optional real-model tests, torch blocked) |
| Frontend `npm ci` + both typechecks + tests + build | scratch copy outside the repo | succeeded at D2 time with 251 tests; the suite now has **259 passed, 0 failed** (re-run 2026-12-21 in the repo's own `frontend/node_modules`, with both typechecks clean and `vite build` succeeding) |
| `npm audit` | scratch copy | At D2 time: 0 production vulnerabilities and 1 moderate dev-only advisory (esbuild ≤ 0.24.2 via vite ≤ 6.4.5, dev-server request exposure). Re-run 2026-12-21 on a fresh checkout of committed HEAD: **0 production vulnerabilities** (`npm audit --omit=dev`) and **2 dev-only advisories, 1 critical (vite ≤ 6.4.5, dev-server issues) and 1 moderate (esbuild ≤ 0.24.2)**. They affect the development server only; `vite.config.ts` sets no `server.host`, so it listens on localhost by default. The fix needs a major vite upgrade, so it was not applied. The advisory database changes over time, so these counts are as observed on that date |

Counts in this table are the results at D2 time. After the D1 tests were added the backend suite is 324 passed, 4 skipped (existing `.venv`, and again in a clean venv built from committed HEAD, 2026-12-21). The Track A tests (11 passed in the working tree) live under `track_a/`, which is not committed; a clone does not contain them and CI does not run them.

Build caveat: on 2026-12-21 one fresh `npm ci` scratch copy failed `vite build` once with `ERR_DLOPEN_FAILED` (Application Control blocking Rollup's native module), while the repo's own `node_modules` built successfully. A later fresh checkout of committed HEAD (`npm ci`, both typechecks, 259 tests, `npm run build`) succeeded with no native-module error. The failure was therefore intermittent or location-dependent on this Windows machine and was not reproduced; its cause was not diagnosed. The CI workflow (`.github/workflows/ci.yml`) runs the build on a GitHub Linux runner, but it **has not been run on GitHub yet**, so the Linux build and the pinned versions are unproven. No browser validation of a Vite build has been done.

## Historical GPU evidence (Kaggle T4, 2026-12-18; audited read-only 2026-12-21)

This is evidence about an **older snapshot**, not about the current commit.

| Capability | Status |
|---|---|
| Real MiniLM embeddings, CrossEncoder reranking and Qwen generation on a Kaggle T4 | Seen in the notebook's saved outputs (Tesla T4, 14.56 GB; torch 2.11.0+cu130, transformers 5.20.2, sentence-transformers 5.7.0, huggingface-hub 1.33.0; Python 3.13.16) |
| Backend exercised | Yes: the project's own FastAPI app driven through its test client, with the backend environment variables forced to the real backends |
| Run on the current commit (D1 hardening, agent fixes) | **No**: the bundle used differs from HEAD in 19 of 99 project files |
| Reproducible committed run | **No**: interactive session, no committed output version, the saved `phase2_results.json` cannot be retrieved |
| Model revisions | Resolved from the `main` branch at run time (MiniLM `1110a243…`, CrossEncoder `233902d2…`, Qwen `989aa798…`), not fixed in advance |
| React frontend to FastAPI to real model | **Not validated** |
| Human evaluation | **Not done** (review packet prepared, recorded as skipped) |

The notebook reported 108 automated checks passing on the dev split only, with a 5-document synthetic corpus and 12 to 13 questions. That shows the stack can run on a free T4. It is not a benchmark, not evidence of answer correctness or semantic support, and not a completed integration. Details are in `docs/audit/STAIR_FINAL_COMPLETION_MATRIX.md`.

Not verified on the current commit: GPU/CUDA operation of any package, installation of the pinned profiles on Kaggle or Colab, Python 3.13 with the pins, Linux, and any model execution through the app.
