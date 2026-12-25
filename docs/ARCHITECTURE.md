# Architecture

One FastAPI process, one React single-page app, files on disk. PostgreSQL and Qdrant are optional.

```
browser ── nginx (production) or Vite (development) ── /api ── FastAPI ── services ── DATA_DIR
                                                                   │          └────── PostgreSQL, Qdrant (optional)
                                                                   └── local models (embedding, reranker, LLM)
```

## Question pipeline

Upload → validate → parse (PyMuPDF; LiteParse optional) → section-aware chunks → BM25 and dense indexes → BM25 + dense → rank fusion → cross-encoder rerank → evidence records → LLM → quotation-based verification and formula check → answer with citations. Only statements the verifier supports are displayed.

## Backend (`backend/app`)

| Area | Files |
|---|---|
| Entry, lifecycle | `main.py` |
| Request ids, access log, host/origin/size guards | `middleware.py` |
| Configuration, logging, errors, redaction | `config.py`, `logging_config.py`, `errors.py`, `redaction.py` |
| Routes | `api/` (service wiring in `api/dependencies.py`) |
| Schemas and domain models | `models/` |
| Ingestion | `services/parsing/`, `chunking.py`, `validation.py`, `storage.py` |
| Retrieval | `bm25_index.py`, `retrieval.py`, `dense_index.py`, `dense_retrieval.py`, `embeddings.py`, `rrf.py`, `hybrid_retrieval.py`, `reranker.py`, `rerank_service.py` |
| Evidence, generation, verification | `evidence_*.py`, `citations.py`, `qa_*.py`, `llm.py`, `answer_*.py`, `claim_support.py`, `formula_check.py` |
| Agentic QA | `services/agent/` |
| Storage adapters | `metadata_backend.py`, `vector_backend.py`, `storage_factory.py` |

Models load on first use, once per process. Errors reach clients as `{"error": {code, message, details}}`.

## Frontend (`frontend/src`)

| Area | Files |
|---|---|
| API client | `api.ts` (public surface), `api/` (transport and one file per domain) |
| Shell and state | `App.tsx` |
| Components | `components/` |
| Pure view logic and request runners (unit tested) | `*View.ts`, `*Runner.ts`, `pipelineActions.ts`, `conversationPrep.ts` |

The browser calls same-origin `/api`. `VITE_API_BASE` changes that at build time.

## Constraints

- **One API process.** Running questions and index caches are held in memory.
- BM25 and dense indexes are read from disk for each request.
- Some services import each other inside functions (embedding, LLM, reranker and status reporting). There are no import-time cycles.
