# Implementation Decisions (Provisional)

Status: working notes for engineering. **Not stakeholder-approved architecture locks.**

| Date | Decision | Milestone | Status | Notes |
|------|----------|-----------|--------|-------|
| 2026-12-16 | FastAPI + React/Vite/TS stack | M0 | Provisional | Candidates from project plan; reversible |
| 2026-12-16 | Filesystem document + JSON metadata store under `data/` | M0/M1 | Provisional | OPEN-UQ-01 unresolved; not Qdrant yet |
| 2026-12-16 | Upload limits default 50MB / 500 pages via env | M1 | Provisional | OPEN-UQ-14 |
| 2026-12-16 | PyMuPDF for PDF open/page count validation | M1 | Provisional | Parser choice still candidate |
| 2026-12-16 | Default B path does not call STAIR leaf selector | — | Aligns FR-RET-007 | OPEN-UQ-02 |
| 2026-12-16 | Native bookmarks vs inferred headings as distinct sources | M2 | Provisional | Heuristic heading inference is best-effort |
| 2026-12-16 | Parse artifacts stored as `parse.json` beside PDF | M2 | Provisional | Reversible storage layout |
| 2026-12-16 | Native TOC preferred; inferred not merged into native tree | M3 | Provisional | Conflict avoidance; diagnostic-only inferred when native exists |
| 2026-12-16 | Section-aware chunking `section_aware_v1` with leaf preference | M3 | Provisional | Orphan pages become page_unit sources |
| 2026-12-16 | Deterministic SHA256 node/chunk ids (`node_v1` / `chunk_v1`) | M3 | Provisional | See `docs/M3_STRUCTURE_AWARE_CHUNKING.md` |
| 2026-12-16 | Canonical offsets: page texts joined by `\f` | M3 | Provisional | `canonical_document_text_v1` |
| 2026-12-16 | Chunks stored as `chunks.json`; invalidated on reparse | M3 | Provisional | No vector DB in M3 |
| 2026-12-16 | Default chunk 1200 chars / 150 overlap via env | M3 | Provisional | Not retrieval-tuned |
| 2026-12-16 | BM25 via `rank-bm25` BM25Okapi; k1=1.5, b=0.75 | M4 | Provisional | Lexical scores ≠ calibrated confidence |
| 2026-12-16 | Shared `tokenizer_v1` for index + query | M4 | Provisional | No stopwords/stemming |
| 2026-12-16 | Per-doc `bm25_index.json` + `data/bm25/registry.json` | M4 | Provisional | Reload on restart; no external IR service |
| 2026-12-16 | Auto-refresh BM25 index on chunk save; invalidate on reparse/delete | M4 | Provisional | Synchronous |
| 2026-12-16 | Common `RetrievalHit` contract for future dense/hybrid | M4 | Provisional | Dense/RRF deferred to M5+ |
| 2026-12-16 | Default embed model `all-MiniLM-L6-v2`; backend configurable | M5 | Provisional | BGE-small alternative; mock for tests |
| 2026-12-16 | Dense store: NumPy `.npy` + JSON sidecar (not FAISS/Qdrant yet) | M5 | Provisional | OPEN-UQ-01 unresolved |
| 2026-12-16 | Cosine similarity on L2-normalized vectors | M5 | Provisional | Scores ≠ calibrated confidence |
| 2026-12-16 | Separate `/api/search/dense`; BM25 `/api/search` unchanged | M5 | Provisional | No fusion in M5 |
| 2026-12-16 | Device auto: low_vram→CPU; t4/24gb→CUDA if available | M5 | Provisional | No silent tiny-GPU placement |
| 2026-12-16 | Hybrid via RRF (`k=60`); no raw score addition | M6 | Provisional | Independent BM25/dense/hybrid endpoints |
| 2026-12-16 | Hybrid requires both indexes; 409 on missing/stale | M6 | Provisional | No silent single-retriever fallback |
| 2026-12-16 | Candidate defaults bm25/dense top_k=30; final top_k=10 | M6 | Provisional | Configurable per request |
| 2026-12-16 | Default reranker `cross-encoder/ms-marco-MiniLM-L-6-v2` | M7 | Provisional | Apache-2.0; CPU/T4 friendly |
| 2026-12-16 | Rerank after hybrid only; no silent mock in production | M7 | Provisional | Mock backend for CI |
| 2026-12-16 | Separate `/api/search/rerank`; preserves prior scores | M7 | Provisional | rerank_score ≠ confidence |
| 2026-12-16 | Evidence layer: full-chunk extract + validation + citations | M8 | Provisional | No NL answers |
| 2026-12-16 | Deterministic evidence/citation IDs (`evidence_v1`) | M8 | Provisional | Filesystem under `data/evidence/` |
| 2026-12-16 | Reparse/rechunk marks evidence stale; delete removes records | M8 | Provisional | Citations only for valid* |
| 2026-12-16 | Default QA LLM `Qwen/Qwen2.5-1.5B-Instruct` (local HF) | M9 | Provisional | Mock for CI; blocked in production |
| 2026-12-16 | Backend owns citation validity from M8 records | M9 | Provisional | Unsupported claims dropped → abstain |
| 2026-12-16 | Evidence-only grounding; untrusted evidence text | M9 | Provisional | Single-pass; M10 adds bounded loops |
| 2026-12-16 | Centralized `AgenticOrchestrator` (no peer agents) | M10 | Provisional | Budgets own stopping |
| 2026-12-16 | Structural claim verifier (`overlap_v1`) | M10 | Provisional | CPU/T4; not calibrated NLI |
| 2026-12-16 | Sufficiency ≠ retrieval/rerank scores | M10 | Provisional | Validated M8 + token coverage |
| 2026-12-16 | Traces under `data/agent_traces/` (IDs only) | M10 | Provisional | Delete annotates stale risk |
| 2026-12-16 | APIs: `POST /api/qa/agentic`, `GET …/{id}`, `GET …/config` | M10 | Provisional | `/api/qa/answer` unchanged |
| 2026-12-16 | M11 eval tracks A/B/C scored separately | M11 | Provisional | No combined score |
| 2026-12-16 | Pilot corpus: 5 project-authored PDFs + 25 human labels | M11 | Provisional | Not SearchTome; CC0 eval materials |
| 2026-12-16 | Mock dense/rerank/LLM arms labelled non-production | M11 | Provisional | Real BM25 pilot only |
| 2026-12-16 | Track A STAIR/SearchTome blocked without official assets | M11 | Provisional | No fabricated scores |
| 2026-12-16 | Track A package under `track_a/`; refuse train/eval without official SearchTome | Track A | Provisional | Classification BLOCKED; see `docs/track_a/STAIR_REPRODUCTION_REPORT.md` |
| 2026-12-16 | Do not treat meghanadh/SGK86 HF sets as paper SearchTome | Track A | Provisional | Table-1 equivalence failed |
| 2026-12-16 | Audited meghanadh/SearchTome @ 48d3b354… → classification C | Track A | Provisional | 6 books; no ToC; see source_audit/ |
| 2026-12-16 | Paper-protocol Track A training still blocked pending approval | Track A | Provisional | No silent protocol change to flat HF set |
| 2026-12-16 | Results never silently overwritten (timestamped) | M11 | Provisional | Config+summary under evaluation/results/ |
| 2026-12-16 | Default PDF parser remains PyMuPDF (`existing`) | M11.2 | Provisional | LiteParse optional |
| 2026-12-16 | LiteParse `ocr_backend=ocria-nano` (2.25 API) | M11.2 | Provisional | Explicit `lit models pull`; no startup download |
| 2026-12-16 | Native bookmarks/labels always from PyMuPDF shell | M11.2 | Provisional | Never from LiteParse Markdown |
| 2026-12-16 | No silent LiteParse→existing fallback | M11.2 | Provisional | `PDF_PARSER_ALLOW_FALLBACK` explicit |
| 2026-12-18 | Verifier retries apply only to verifier *exceptions*; outcomes are never retried | M10 | Provisional | `agent_max_verify_attempts` is per claim; exhaustion → `unverifiable` + `error`, fail closed |
| 2026-12-18 | Verifier fault with no kept claims → `verification_failed` (not `insufficient_evidence`) | M10 | Provisional | Loop stops; see `docs/audit/BACKEND_STABILIZATION_REPORT.md` |
| 2026-12-18 | Non-finite rerank scores raise `reranker_inference_failed` | M7 | Provisional | No arbitrary ordering from NaN/inf |
| 2026-12-18 | Real embedding mode never falls back to mock; unavailable real backend → `UnavailableEmbeddingBackend` (503 on embed/build/search, not cached) | M5 | Provisional | Mock only when `EMBEDDING_BACKEND=mock`; registry ops (delete/stale) still work |
| 2026-12-18 | Mock embedding/reranker blocked when `APP_ENV=production` unless `EMBEDDING_/RERANKER_ALLOW_MOCK_IN_PRODUCTION=true` | M5/M7 | Provisional | Mirrors LLM policy |
| 2026-12-18 | Effective backend reporting (`GET /api/system/backends`, `backends` on responses, `/health.backend_kinds`) derived from instances + non-loading probes | Cross | Provisional | Additive fields only; see `docs/audit/HONEST_BACKENDS_HARDENING_REPORT.md` |
| 2026-12-18 | Agent re-raises backend/index failures (403/409/5xx) instead of reporting `insufficient_evidence`; missing LLM stays a structured `generation_error` (M10 contract) | M10 | Provisional | Budgets (429) and timeouts (504) unchanged |
| 2026-12-18 | Evaluation runners label from live backends; mock arms → `diagnostic_summary`, unavailable → `blocked_arms` | M11 | Provisional | Existing `*_latest.json` results untouched |
| 2026-12-22 | Storage adapters: default filesystem catalog + NumPy dense search; optional PostgreSQL catalog and Qdrant replica | Storage M1 | Provisional | Dual-write keeps existing IDs and FastAPI contracts; no silent fallback if a selected durable backend is down |
| 2026-12-22 | When `VECTOR_STORE_BACKEND=qdrant`, dense search queries Qdrant with the same MiniLM vectors and provenance payload; NumPy remains the default reference path | Storage M2 | Provisional | Local `QDRANT_PATH` is allowed when Docker/Qdrant HTTP is unavailable |
| 2026-12-22 | Qdrant dense search uses exact cosine `query_points`, document filters, and the existing DenseRetriever ranking; hybrid still fuses BM25 with that dense list | Storage M3 | Provisional | Unavailable Qdrant returns 503; no silent NumPy fallback. Default `VECTOR_STORE_BACKEND` remains `numpy` |
| 2026-12-22 | Full-stack runtime keeps explicit real/mock model backends and reports storage reachability on `/api/health`; PostgreSQL host port is 5433 | Storage M4 | Provisional | Default search store remains NumPy until `VECTOR_STORE_BACKEND=qdrant`. CORS also allows Vite on 5174 |
| 2026-12-22 | Failed real LLM/reranker loads stay 503 and are remembered for `/api/system/backends` and `/api/qa/model` | Storage M4 | Provisional | Status probes still never load models; a previous load failure is reported as unavailable, never as mock |

## Deferred documentation conflicts

CONF-01…CONF-07 postponed per stakeholder authorization (2026-12-16). Revisit in later documentation audit.

OPEN-UQ-* remain unresolved. See `docs/M3_STRUCTURE_AWARE_CHUNKING.md` for M3 contracts and limitations.

## Answer quality, phase 1 (provisional)

- Citations are validated against the excerpts sent to the model (`prompt_evidence`), not against everything retrieved.
- The answer text is written by the server from accepted claims; the model is no longer asked for a free-text answer.
- Claims are labelled `unverified`: no step checks that the cited text supports them. The agentic path still applies its lexical-overlap check.
- Questions are split into required parts by rules (`question_parts.py`); when unsure the question is kept whole.
- `display_label` physical page numbers are 1-based.
