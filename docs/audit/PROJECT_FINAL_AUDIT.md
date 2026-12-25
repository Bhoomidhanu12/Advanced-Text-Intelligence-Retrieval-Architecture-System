# Project Final Audit

**Project:** Structure-Aware Agentic Document Intelligence System  
**Research title:** Integrating Faithful STAIR Reproduction, Structure-Aware Retrieval, and Agentic Evidence Verification  
**Audit date:** 2026-12-16  
**Scope:** Read-only verification of code, deps, tests, configs, and existing results.  
**Non-actions:** No app code changes, no installs, no model/dataset downloads, no GPU jobs, no Qdrant startup.

## Companion deliverables

| File | Content |
|------|---------|
| `PROJECT_TECHNOLOGY_INVENTORY.md` + `technology_inventory.json` | Stack truth table |
| `PROJECT_ARCHITECTURE_MAP.md` | Components & storage map |
| `PROJECT_IMPLEMENTATION_STATUS.md` | M0–M11.2 + Track A |
| `PROJECT_API_INVENTORY.md` | Endpoint table |
| `PROJECT_TEST_AND_VALIDATION_STATUS.md` | Tests vs real evidence |
| `PROJECT_GAPS_AND_RISKS.md` | Mismatches, security, priorities |

---

## A. Complete technology stack (verified)

**Backend:** Python 3.12, FastAPI, Uvicorn (CLI), Pydantic v2, pydantic-settings, PyMuPDF, rank-bm25, NumPy, pytest, httpx.  
**Optional (code present, not in app venv):** sentence-transformers, transformers, torch; liteparse (venv has 2.25.0, native DLL blocked).  
**Frontend:** React 18, Vite 5, TypeScript — no router/CSS framework.  
**Research:** `track_a` scaffold; HF datasets used only for audit artifacts already on disk.  
**Not present:** Qdrant, Redis, SQLAlchemy usage, Docker, CI workflows, LangGraph, Elasticsearch.

## B. Databases and storage

Filesystem-centric: PDF + JSON metadata, BM25 JSON, **NumPy dense vectors**, evidence/citation JSON, agent trace JSON, evaluation JSON/MD.  
**No** SQL database. **No** Qdrant. **No** Redis.

## C. Exact vector database status

**Qdrant is an architecture decision, not an implemented database integration.**

Dense retrieval uses NumPy `.npy` + JSON sidecars (`backend/app/services/dense_index.py`).  
No `qdrant-client` dependency, import, client, collection, upsert, or search path.

## D. Models — real vs mock

| Model | Config ID | Real inference in app venv / recorded pilots |
|-------|-----------|-----------------------------------------------|
| Embedding MiniLM-L6-v2 | default | **Mock** in tests & M11 Track B |
| CrossEncoder ms-marco-MiniLM-L-6-v2 | default | **Mock** |
| Qwen2.5-1.5B-Instruct | default | **Mock** |
| OCRia-nano via LiteParse | optional | **Blocked** (DLL policy) |
| Mistral-7B STAIR | paper | **Not loaded** |

## E. Completed milestones (honest)

| Milestone | Status |
|-----------|--------|
| M0 Foundation | IMPLEMENTED AND VERIFIED |
| M1 Documents | IMPLEMENTED AND VERIFIED |
| M2 Parsing (PyMuPDF) | IMPLEMENTED AND VERIFIED |
| M3 Structure/chunking | IMPLEMENTED AND VERIFIED |
| M4 BM25 | IMPLEMENTED AND VERIFIED |
| M5 Dense | PARTIALLY IMPLEMENTED (NumPy+mock path verified; real ST not) |
| M6 Hybrid | IMPLEMENTED, NOT EMPIRICALLY VALIDATED with real dense |
| M7 Rerank | CONFIGURED ONLY (real); mock verified |
| M8 Evidence | IMPLEMENTED AND VERIFIED (syntactic) |
| M9 QA | CONFIGURED ONLY (real LLM); mock verified |
| M10 Agentic | IMPLEMENTED, NOT EMPIRICALLY VALIDATED (real/semantic) |
| M11 Eval harness | PARTIALLY IMPLEMENTED |
| M11.2 LiteParse | PARTIALLY IMPLEMENTED / BLOCKED on host |
| Track A STAIR | BLOCKED + SCAFFOLDED |
| Track A2 | PLANNED (not started) |

## F. Tests and execution evidence

- Backend this run: **161 passed, 4 skipped**.  
- Track A: **11 passed**.  
- Real-data: BM25 pilot metrics; M8 syntactic pilot; mock Track B/C; LiteParse failure recorded; STAIR blocked JSON artifacts.  
- Real MiniLM/CE/Qwen/OCR/STAIR training: **not evidenced**.

## G. Track A / A2

- **Track A:** paper-faithful protocol **BLOCKED**; code scaffold + constrained trie tests; HF `meghanadh/SearchTome` audited as **C — RELATED REVISED DATASET** (6 books, no complete ToC).  
- **Track A2:** no separate implementation package — **PLANNED**.

## H. Architecture mismatches (top)

1. Qdrant expected vs NumPy actual.  
2. “Real model” defaults vs mock pilots / missing venv deps.  
3. Silent embedding mock fallback.  
4. STAIR research title vs blocked reproduction.  
5. Full-stack product narrative vs M0/M1-only UI.  
6. Stale Stage-0 / README milestone text.

## I. Missing features / validations

Real dense+rerank+LLM measurement; Qdrant decision/implementation; FE for retrieval/QA; auth; Docker/CI; human semantic panels; STAIR assets or approved protocol change; LiteParse native on this Windows host.

## J. Security / production readiness

Suitable for **localhost engineering demo** with caveats. **Not production-ready:** no auth, provisional upload limits, optional silent embedding degrade, no container/CI, OCR path blocked, AI quality unverified with real models.

## K. Next priorities

1. Surface/disable silent mock embedding fallback.  
2. Install real model stack in app venv; re-run Track B/C honestly.  
3. Resolve OPEN-UQ-01 (Qdrant vs NumPy) explicitly.  
4. Demo UI for search + QA.  
5. Track A go/no-go on related HF protocol.  
6. LiteParse host fix if OCR claimed.  
7. Auth + packaging before exposure.  
8. Human review samples.

---

## Portfolio verdict

The repository is a **substantial, test-backed engineering codebase** for structure-aware document RAG **through evidence and agentic control flow**, with **one empirically strong retrieval arm (BM25)** and **honest Track A blocking**.

It is **not** yet a fully credible end-to-end “STAIR + Qdrant + validated local LLMs + OCR” portfolio claim without large caveats. Prefer demos that **label mock vs real** and show architecture truth (NumPy, not Qdrant).
