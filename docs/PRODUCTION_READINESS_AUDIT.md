# STAIR production readiness audit (Phase 0 baseline)

Baseline: branch `main`, HEAD `d6c7292`, with uncommitted work from the answer-reliability remediation and the semantic verification benchmark. Written before any refactoring change. Outcomes are in `PRODUCTION_READINESS_REPORT.md`.

## Verdict

STAIR is a working single-user application for a trusted local machine. It is **not ready for public or multi-user deployment**: it has no authentication, no per-user data ownership, and no container images.

## Baseline behaviour

| Check | Result |
|---|---|
| Backend tests (mock models) | 483 passed, 7 skipped, 1 expected failure |
| Frontend unit tests | 278 passed |
| Type checks and production build | Clean |
| Python import cycles at import time | None |
| `npm audit --omit=dev` | 0 vulnerabilities |
| `npm audit` (development tools) | 2 (Vite/esbuild development server; fix is a breaking Vite upgrade) |

## Architecture

- **Backend:** FastAPI. `api/` routes, `services/` logic, `models/` Pydantic schemas, `config.py` settings. 12 routers under `/api`. The layering is sound; a directory reorganisation would move code without improving it.
- **Frontend:** React 18, TypeScript, Vite. View logic is in pure, tested modules; components are small.
- **Storage:** PDFs, indexes, evidence, traces and conversations are files under `DATA_DIR`. PostgreSQL (metadata, parse, chunks) and Qdrant (vectors) are optional. Defaults are filesystem and NumPy.
- **Models:** loaded lazily, one instance per process behind a lock. Nothing loads at import.

## Maintainability findings

| # | Finding |
|---|---|
| M1 | `frontend/src/api.ts` is 1534 lines: types, transport, normalizers and every endpoint |
| M2 | Service wiring is repeated across route files (`get_store` in 8 places; the retrieval graph built twice) |
| M3 | Function-local import cycles among `embeddings`, `backend_status`, `llm`, `reranker`, and `dense_index`/`storage_factory` |
| M4 | Index build and status logic sits in route handlers (`api/retrieval.py`, `api/dense.py`) |
| M5 | `orchestrator.py` (806 lines) is large |
| M6 | `.env.example` omits about 50 settings |
| M7 | Older documentation is partly out of date |

No machine-specific paths, private IP addresses or tokens were found in tracked application files.

## Security findings

| # | Severity | Finding | How established |
|---|---|---|---|
| S1 | Blocker | No authentication or authorization. Every document and conversation is readable and deletable by anyone who can reach the API | Code |
| S2 | High | A foreign website can make the browser upload files to a local instance (upload returned 201 with `Origin: http://evil.example`) | Reproduced |
| S3 | High | Any `Host` header is accepted, allowing DNS rebinding to read local data | Reproduced |
| S4 | High | Development Compose publishes PostgreSQL (`stair`/`stair`) and Qdrant (no key) on all interfaces | Config |
| S5 | Medium | The upload limit applies after the whole body has been received | Code |
| S6 | Medium | No rate limit or concurrency limit; each question starts a thread that runs models | Code |
| S7 | Medium | Raw model replies, which quote document text, are written to logs at warning level | Code |
| S8 | Medium | PDFs are parsed by PyMuPDF inside the API process, without a sandbox | Code |
| S9 | Low | `/docs` and `/openapi.json` are always exposed | Code |
| S10 | Low | API responses include `raw_output` (unverified model text) in generation diagnostics, by design of the traceability feature | Code |

Checked and sound: path traversal on document, evidence, trace and conversation IDs; upload filenames never used as paths; parameterised SQL; no pickle or unsafe deserialization found in the storage code; paths and token patterns redacted from error messages.

## Data isolation

Unknown selected IDs return 404 and blank IDs 400; there is no fallback to all documents (reproduced for BM25, dense and hybrid). A later guard drops out-of-selection results. An **empty** `document_ids` list on the search and `/qa/answer` APIs means all documents; the conversation API requires an explicit selection. There is no ownership concept.

## Reliability and operations

| # | Finding |
|---|---|
| R1 | No request IDs or access log; no structured log option |
| R2 | No readiness endpoint; `/api/health` answers 200 when a dependency is down |
| R3 | Shutdown does not close storage clients or wait for running questions |
| R4 | No startup retry for PostgreSQL or Qdrant |
| R5 | Upload validation and writes run on the event loop |
| R6 | Run state and index caches are per process: **only one API worker is safe** |
| R7 | Registry files are last-writer-wins under concurrent writes |
| R8 | BM25 and dense indexes are reloaded from disk for each request, which will not scale to large libraries |
| R9 | No database migration framework; the PostgreSQL schema is `CREATE TABLE IF NOT EXISTS` |

## Deployment

No backend or frontend Dockerfile, no production Compose file, no reverse proxy configuration, no dependency lock for transitive packages, `torch` unpinned, no backup procedure. CI exists but has not been observed running on GitHub.

## Plan for this phase

**Change:** split the API client (M1); centralise route dependencies (M2); request IDs, logging, readiness, shutdown, startup retry, upload off the event loop (R1–R5); origin and host checks, early body limit, log redaction, production API-docs switch (S2, S3, S5, S7, S9); container images, production Compose, rate limiting at the proxy (S4, S6); documentation and a complete `.env.example` (M6).

**Leave alone, deliberately:** answer verification and display policy; model IDs, revisions, retrieval algorithms and evidence limits; storage defaults; API contracts. M3–M5 and R7–R9 are recorded for a later phase, because changing them risks behaviour for little gain now. S1 needs a design decision before implementation (see `SECURITY.md`).
