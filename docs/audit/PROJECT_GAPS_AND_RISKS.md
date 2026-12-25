# Project Gaps and Risks

**Audit date:** 2026-12-16

## Architecture mismatches

| # | Documented / assumed | Actual code | Severity |
|---|----------------------|-------------|----------|
| 1 | Qdrant (Vision/PRD candidate; user audit assumes ≥1.8) | NumPy dense store; no `qdrant-client` | **High** (expectation gap) |
| 2 | Default embedding/reranker/LLM = real HF models | Optional deps missing in app venv; pilots used **mocks** | **High** |
| 3 | Silent ST→mock fallback when package missing (`embeddings.py`) | Can silently degrade quality while config says `sentence_transformers` | **High** |
| 4 | LangGraph-style graphs (PRD) | Custom orchestrator | Medium |
| 5 | Full STAIR / SearchTome 18-book | BLOCKED; HF release ≠ Table 1 | **High** (research claim) |
| 6 | README “Current milestone: M0+M1” | Backend implements through M11.2 APIs | Medium (docs drift) |
| 7 | Stage-0 docs claim “no application code” | Large FastAPI/React codebase exists | Medium (stale docs) |
| 8 | LiteParse optional path ready | Package present but native DLL blocked | Medium |
| 9 | Agentic “verification” | Structural token overlap ≠ calibrated NLI | Medium (overclaim risk) |
| 10 | Frontend as product surface | Upload/parse only; no search/QA UX | Medium (demo gap) |
| 11 | Auth gate when exposed (FR-API-007 Should) | No authentication implemented | Medium/High if exposed |
| 12 | Track A2 revised experiment | Not implemented as a track | Low (naming only) |

## Missing features / validations

- Real MiniLM dense + CE + Qwen end-to-end measured run.  
- Qdrant integration (if still required by stakeholders).  
- Docker / CI pipeline.  
- Frontend coverage of M4–M10 APIs.  
- Human semantic citation/QA review.  
- Paper-faithful STAIR training.  
- API auth, malware scan (OPEN-UQ-14), production hardening.  
- Dependency vulnerability scan report: **UNKNOWN** (none found).

## Security & production readiness (inspect-only)

| Area | Finding | Severity |
|------|---------|----------|
| Upload type/size/page limits | Present (provisional) | OK / Medium (limits provisional) |
| Path traversal on doc IDs | Sanitized in storage | OK |
| AuthN/AuthZ | **Absent** | High if non-localhost |
| CORS | Dev localhost origins | OK for local; review for deploy |
| Secrets | No paid API keys required; `.env.example` has none | OK |
| Error messages | Structured AppError codes | OK |
| Resource budgets | Agent timeouts/iterations configured | Partial |
| OCR/model downloads | Explicit pull required (good) | OK |
| Production mock LLM block | Enforced unless override | OK |
| Embedding silent mock fallback | Can violate “no silent degrade” spirit | High for honesty |
| CVE audit | Not present | UNKNOWN |

## Portfolio demonstration readiness

**Credible for:** local FastAPI architecture walkthrough; structure-aware chunking; real BM25 retrieval; evidence schema; agentic control-flow demo with **explicitly labeled mocks**.

**Not credible for (without caveats):** “Qdrant-backed RAG”, “validated MiniLM/CE/Qwen quality”, “faithful STAIR reproduction”, “production OCR”, “full product UI”.

## Recommended next priorities (importance order)

1. **Honesty layer:** disable or loudly surface embedding silent mock fallback; document backend_mode in any demo.  
2. **Install & measure real models** in `backend/.venv` (torch + sentence-transformers + transformers) — re-run Track B/C without mock contamination.  
3. **Decide Qdrant:** either implement for real or formally close OPEN-UQ-01 as “NumPy accepted”.  
4. **Frontend demo path:** wire search + grounded/agentic QA to existing APIs.  
5. **Track A decision:** approve partial experiment on meghanadh (protocol change) **or** keep BLOCKED.  
6. **LiteParse:** Linux/CI or Windows policy fix if OCR is a demo claim.  
7. **Auth + Docker** before any non-local exposure.  
8. Human semantic review sample for M8/M9/M10 claims.
