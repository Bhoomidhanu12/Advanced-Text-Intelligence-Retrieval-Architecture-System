# Structure-Aware Agentic Document Intelligence System

Integrating Faithful STAIR Reproduction, Structure-Aware Retrieval, and Agentic Evidence Verification.

**Status:** see `docs/audit/STAIR_FINAL_COMPLETION_MATRIX.md` (this README's quick start is accurate; the milestone list in other docs may be out of date). Backend and frontend run and are tested with **mock** model backends. Real models (MiniLM embeddings, CrossEncoder, Qwen2.5-1.5B) were run once on a Kaggle T4 in an interactive notebook on 2026-12-18, driving an older snapshot of this backend through its test client. That run has **not** been reproduced on the current commit, has no committed or retrievable result file, had no human evaluation, and did not exercise the React frontend, so real-model integration is **not validated** here. Track A (STAIR reproduction) is blocked and not claimed, and nothing here is production-ready.

## Quick start

### Backend

```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
pip install -r requirements-dev.txt   # runtime + tests; real models: requirements-gpu.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health: http://127.0.0.1:8000/api/health

The default backends are the real models, which are not installed by `requirements-dev.txt`, so `/api/system/backends` reports embedding, reranker and LLM as `unavailable` until you install `requirements-gpu.txt` or switch to the mock test doubles (`EMBEDDING_BACKEND=mock`, `RERANKER_BACKEND=mock`, `LLM_BACKEND=mock` in `backend/.env`). Until then:

- building a dense index and dense search return **503** (`embedding_backend_unavailable`);
- hybrid search, rerank search, grounded QA and agentic QA return **409** (`dense_index_unavailable`), because no dense index can be built;
- BM25 indexing and search work.

Mock output is not model inference.

See `docs/ENVIRONMENT.md` for dependency profiles, configuration and platform limitations.

### Frontend

```bash
cd frontend
npm ci
npm run dev
```

UI: http://127.0.0.1:5173 (proxies `/api` to the backend)

### Tests

```bash
cd backend && python -m pytest -q       # mock backends are forced by tests/conftest.py
cd frontend && npm test
```

GitHub Actions (`.github/workflows/ci.yml`) runs the same checks plus both TypeScript checks and the production build; it has not yet run on GitHub.

## Layout

```text
backend/     FastAPI app + tests
frontend/    React + TypeScript (Vite)
backend/data/  Local document storage (gitignored; default DATA_DIR)
docs/        Project docs + implementation decisions
```

## Documentation

| Topic | File |
|---|---|
| Architecture | `docs/ARCHITECTURE.md` |
| Local development and tests | `docs/LOCAL_DEVELOPMENT.md` |
| Configuration | `docs/ENVIRONMENT_CONFIGURATION.md` |
| Deployment (images not yet built) | `docs/DEPLOYMENT_GUIDE.md` |
| Security (**no authentication**) | `docs/SECURITY.md` |
| Storage and backup | `docs/STORAGE_AND_BACKUP.md` |
| Operations | `docs/OPERATIONS_RUNBOOK.md` |
| Production readiness | `docs/PRODUCTION_READINESS_REPORT.md` |

## Constraints (honored)

- Core app does not require paid APIs.
- PDF-only uploads for v1 ingestion.
- Upload limits are **provisional** (OPEN-UQ-14) via env.
- Track A (STAIR) is not claimed by the production upload/QA UI.
- OPEN-UQ / CONF items remain open; see `docs/IMPLEMENTATION_DECISIONS.md`.
