# Project Technology Inventory

**Audit date:** 2026-12-16  
**Git commit observed:** `5a0c81c`  
**Machine-readable twin:** `technology_inventory.json`  
**Rule:** Status reflects code + deps + tests + existing eval evidence — not docs alone.

## Status legend

| Label | Meaning |
|-------|---------|
| IMPLEMENTED AND VERIFIED | Code path exists; tests and/or real-data evidence |
| IMPLEMENTED, NOT EMPIRICALLY VALIDATED | Code exists; no real-model/host evidence |
| PARTIALLY IMPLEMENTED | Subset of intended surface works |
| CONFIGURED ONLY | Defaults/IDs in settings; runtime deps/models missing or unused |
| SCAFFOLDED | Structure/fixtures without paper-protocol execution |
| PLANNED | Named in vision/PRD; not in deps/code |
| BLOCKED | Attempted path cannot proceed |
| UNKNOWN | Insufficient evidence |

## Runtime of record

| Environment | Role |
|-------------|------|
| `backend/.venv` | App/test runtime for this audit |
| System Python 3.12.10 | May contain extra packages; **not** treated as app runtime |

### Declared dependencies (`backend/requirements.txt`)

Required: FastAPI, uvicorn, python-multipart, pydantic, pydantic-settings, pymupdf, rank-bm25, numpy, pytest, httpx.  
Optional (commented): sentence-transformers, transformers, torch, liteparse.

### Frontend (`frontend/package.json`)

react, react-dom, vite, typescript, `@vitejs/plugin-react`. No CSS framework / component library / router / state library.

---

## Inventory table

| Technology | Architecture | Declared | Imported | Runtime path | Tests | Real data | Status |
|------------|--------------|----------|----------|--------------|-------|-----------|--------|
| FastAPI | Yes | Yes | Yes (`backend/app/main.py`) | Yes | Yes | Yes (API tests) | **IMPLEMENTED AND VERIFIED** |
| Uvicorn | Yes | Yes | No (CLI) | Documented | No | UNKNOWN | **IMPLEMENTED, NOT EMPIRICALLY VALIDATED** |
| Pydantic v2 + Settings | Yes | Yes | Yes | Yes | Yes | Yes | **IMPLEMENTED AND VERIFIED** |
| React + Vite + TS | Yes | Yes | Yes | Yes (UI M0/M1) | No FE tests | UNKNOWN | **PARTIALLY IMPLEMENTED** |
| PyMuPDF | Yes (default parser) | Yes | Yes | Yes | Yes | Yes (pilot) | **IMPLEMENTED AND VERIFIED** |
| LiteParse + OCRia-nano | Optional M11.2 | Optional comment | Yes (adapter) | Blocked (DLL) | Mocked yes | No | **PARTIALLY IMPLEMENTED** |
| rank-bm25 | Yes | Yes | Yes | Yes | Yes | Yes (M11 Track B) | **IMPLEMENTED AND VERIFIED** |
| NumPy `.npy` vectors | Provisional M5 | Yes | Yes | Yes | Yes | Mock dense in pilot | **IMPLEMENTED AND VERIFIED** |
| **Qdrant** | Vision candidate | **No** | **No** | **No** | No | No | **PLANNED** |
| sentence-transformers MiniLM | Default config | Optional | Yes | No in venv | Mock; integration skipped | No | **CONFIGURED ONLY** |
| CrossEncoder MiniLM-L-6 | Default config | Optional | Yes | No in venv | Mock | No | **CONFIGURED ONLY** |
| Qwen2.5-1.5B-Instruct | Default LLM | Optional | Yes | No in venv | Mock | No | **CONFIGURED ONLY** |
| Mistral-7B + LoRA (STAIR) | Track A paper | No | No | Blocked | Fixture unit | No | **BLOCKED** |
| SQLAlchemy / SQLite ORM | No | No | No | No | — | — | **PLANNED** (unused) |
| Redis | No | No | No | No | — | — | **PLANNED** |
| Docker / GitHub Actions | No | No | No | No | — | — | **PLANNED** |
| LangGraph | PRD assumption | No | No | No | — | — | **PLANNED** (custom orchestrator instead) |
| Elasticsearch (paper BM25) | Paper baseline only | No | No | No | — | — | N/A to product |

---

## Critical Qdrant answers

1. **Installed?** No (`qdrant_client` absent in `backend/.venv` and requirements).  
2. **Imported?** No matches under `backend/`.  
3. **Client instantiated?** No.  
4. **Collection created?** No.  
5. **Real embeddings in Qdrant?** No.  
6. **Dense search uses Qdrant?** No — `DenseIndexService` + NumPy (`backend/app/services/dense_index.py`).  
7. **Hybrid uses Qdrant?** No — BM25 + dense NumPy + RRF.  
8. **NumPy instead?** **Yes.**  
9. **Documented/planned only?** **Yes** (Vision/PRD candidate; M5 defers; Implementation Decisions: “not Qdrant yet”).  
10. **Evidence of Qdrant retrieval?** **None.**

> **Qdrant is an architecture decision, not an implemented database integration.**

Exact “Qdrant >= 1.8.0” pin was **not found** in requirements or lockfiles; Vision lists “Qdrant (local) or equivalent” as a **candidate**.

---

## Models (configured vs real)

| Role | Config default (`backend/app/config.py`) | Backend default | Real inference evidence |
|------|------------------------------------------|-----------------|-------------------------|
| Embedding | `sentence-transformers/all-MiniLM-L6-v2`, dim 384 | `sentence_transformers` | **None** in backend venv; M11 pilot used **mock** |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` | `cross_encoder` | **None**; M11 pilot **mock** |
| LLM | `Qwen/Qwen2.5-1.5B-Instruct` | `huggingface` | **None**; M11 Track C **mock** |
| STAIR | `mistralai/Mistral-7B-Instruct-v0.2` + LoRA r=16 α=32 | N/A | **Not loaded**; training refused |

Silent risk: if `EMBEDDING_BACKEND=sentence_transformers` but package missing, `get_embedding_backend` **falls back to mock** (`embeddings.py` ~L243–251) — can look “configured real” while serving hash vectors.

---

## Frontend stack detail

- No React Router, Redux/Zustand, Tailwind/MUI.  
- Plain CSS in `App.tsx` composition.  
- `fetch` API client (`frontend/src/api.ts`) — health, list, upload, delete, parse only.  
- Vite proxies `/api` → `127.0.0.1:8000`.
