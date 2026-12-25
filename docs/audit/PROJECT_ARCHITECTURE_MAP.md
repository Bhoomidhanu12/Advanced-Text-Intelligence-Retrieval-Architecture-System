# Project Architecture Map

**Audit date:** 2026-12-16  
**Source of truth:** repository layout + imports (not outdated Stage-0 docs).

## High-level topology

```text
┌─────────────────┐     /api proxy      ┌──────────────────────────────┐
│  frontend/      │ ──────────────────► │  backend/app (FastAPI)       │
│  React+Vite+TS  │                     │  routers → services → FS     │
│  (M0/M1 UI)     │                     └──────────────┬───────────────┘
└─────────────────┘                                    │
                                                       ▼
                                        data/  (gitignored runtime store)
                                        ├── documents/{id}/original.pdf
                                        ├── metadata/{id}.json
                                        ├── bm25/
                                        ├── dense/   (.npy + JSON)
                                        ├── evidence/
                                        └── agent_traces/

┌────────────────────────────┐     ┌──────────────────────────────┐
│  evaluation/               │     │  track_a/  (isolated)        │
│  pilot corpus + runners    │     │  STAIR scaffold + HF audit   │
│  M11 metrics / reports     │     │  ≠ production /api/*         │
└────────────────────────────┘     └──────────────────────────────┘
```

## Component dependency map

| Layer | Components | Depends on |
|-------|------------|------------|
| API | `health`, `documents`, `parsing`, `structure`, `retrieval`, `dense`, `hybrid`, `rerank`, `evidence`, `qa` | services, models, config |
| Parsing | `existing_parser` (PyMuPDF), `liteparse_adapter`, `parser_factory`, `page_normalizer` | DocumentStore, Settings |
| Structure | chunking + structure APIs | parse.json, chunks.json |
| Sparse IR | `bm25_index`, `retrieval`, `tokenize` | chunks, rank_bm25 |
| Dense IR | `embeddings`, `dense_index`, `dense_retrieval` | NumPy FS, optional ST |
| Fusion | `hybrid_retrieval`, `rrf` | BM25 + dense services |
| Rerank | `reranker`, `rerank_service` | hybrid/candidates, optional CE |
| Evidence | `evidence_*`, `citations` | retrieval hits, EvidenceStore |
| QA | `llm`, `qa_prompt`, `qa_validate`, `qa_service` | Evidence + LLM backend |
| Agent | `agent/*` orchestrator, planner, verifier, trace_store | QA + Evidence + budgets |
| Track A | `track_a/*` | fixtures / HF audit files only |
| Eval | `evaluation/runners/*` | backend services + pilot corpus |

## Important modules (responsibilities)

| Path | Responsibility |
|------|----------------|
| `backend/app/main.py` | App factory, CORS, router mount |
| `backend/app/config.py` | All provisional knobs (embedding/LLM/agent/parser) |
| `backend/app/services/storage.py` | PDF + JSON metadata; invalidates BM25/dense/evidence |
| `backend/app/services/dense_index.py` | **NumPy** vector persistence (explicitly not Qdrant) |
| `backend/app/services/bm25_index.py` | Per-doc BM25 artifacts + registry |
| `backend/app/services/agent/orchestrator.py` | Bounded agentic loop |
| `track_a/training/train_stair.py` | Refuses paper training without official SearchTome |
| `evaluation/track_a/source_audit/` | meghanadh HF authenticity audit |

## Intended vs actual architecture

| Intended (Vision/PRD) | Actual code |
|-----------------------|-------------|
| Qdrant or equivalent vector DB | NumPy `.npy` + JSON sidecars |
| HF Transformers models in product path | Code present; **optional deps**; pilot used mocks |
| LangGraph-style graphs | Custom `AgenticOrchestrator` |
| Faithful STAIR in Track A | Scaffold + **BLOCKED** / related HF audit |
| Full product UI | Frontend = document library only |

## Storage mechanisms (intentional multiplicity)

Multiple filesystem stores are **intentional layering**, not accidental Qdrant+SQL duplication:

1. Document binaries + metadata JSON  
2. Parse / chunk JSON per document  
3. BM25 index JSON  
4. Dense NumPy + sidecar  
5. Evidence + citation JSON  
6. Agent trace JSON  
7. Evaluation results under `evaluation/results/`  

No SQL DB, no Redis, no Qdrant process.
