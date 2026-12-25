# Project Implementation Status (M0–M11.2 + Track A)

**Audit date:** 2026-12-16  
Labels: IMPLEMENTED AND VERIFIED | IMPLEMENTED, NOT EMPIRICALLY VALIDATED | PARTIALLY IMPLEMENTED | CONFIGURED ONLY | SCAFFOLDED | PLANNED | BLOCKED | UNKNOWN

---

## M0 — Foundation

| | |
|--|--|
| **Intended** | FastAPI, React/Vite, config, logging, health, errors |
| **Actual** | Present (`main.py`, `config.py`, `logging_config.py`, `errors.py`, frontend Vite) |
| **Files** | `backend/app/main.py`, `frontend/*`, `.env.example` |
| **Tests** | `test_health.py` |
| **Real evidence** | Health API tests pass |
| **Missing** | Docker/CI; README still says “M0+M1” only |
| **Status** | **IMPLEMENTED AND VERIFIED** |

## M1 — Document management

| | |
|--|--|
| **Intended** | PDF upload, validation, IDs, list/delete |
| **Actual** | Filesystem store; size/page limits; UUID paths |
| **Files** | `api/documents.py`, `services/storage.py`, `services/validation.py` |
| **Tests** | `test_documents.py` |
| **Status** | **IMPLEMENTED AND VERIFIED** |

## M2 — PDF parsing

| | |
|--|--|
| **Intended** | PyMuPDF pages, labels, bookmarks, warnings |
| **Actual** | `existing_parser.py` default |
| **Tests** | `test_parsing.py` |
| **Real evidence** | Pilot corpus parsed in M11 runners |
| **Status** | **IMPLEMENTED AND VERIFIED** |

## M3 — Hierarchy & chunking

| | |
|--|--|
| **Intended** | Native ToC, inferred headings, section chunks, provenance |
| **Actual** | Structure + chunk APIs; orphan/oversized handling in services |
| **Tests** | `test_structure_chunking.py` |
| **Status** | **IMPLEMENTED AND VERIFIED** |

## M4 — BM25

| | |
|--|--|
| **Intended** | Tokenization, Okapi params, persistence, `/api/search` |
| **Actual** | `rank_bm25` BM25Okapi; k1=1.5 b=0.75; JSON index |
| **Tests** | `test_bm25_retrieval.py` |
| **Real evidence** | M11 Track B Recall@1≈0.636 (n=11) |
| **Status** | **IMPLEMENTED AND VERIFIED** |

## M5 — Dense retrieval

| | |
|--|--|
| **Intended** | Local embeddings, cosine, storage, rebuild |
| **Actual** | NumPy store + mock/ST backends; **not Qdrant** |
| **Tests** | `test_dense_retrieval.py` (mock); integration skipped without ST |
| **Real evidence** | Pilot used **mock** embeddings |
| **Status** | **PARTIALLY IMPLEMENTED** (code yes; real MiniLM **CONFIGURED ONLY** / not validated in venv) |

## M6 — Hybrid

| | |
|--|--|
| **Intended** | BM25+dense+RRF |
| **Actual** | `hybrid_retrieval.py`, `rrf.py`, `/api/search/hybrid` |
| **Tests** | `test_hybrid_retrieval.py` |
| **Real evidence** | Pilot hybrid contaminated by mock dense |
| **Status** | **IMPLEMENTED, NOT EMPIRICALLY VALIDATED** (with real dense) |

## M7 — Cross-encoder rerank

| | |
|--|--|
| **Intended** | CE model, `/api/search/rerank` |
| **Actual** | CrossEncoder + mock backends |
| **Tests** | `test_reranking.py` (mock) |
| **Real evidence** | Pilot `rerank=mock` |
| **Status** | **CONFIGURED ONLY** for real CE; mock path **IMPLEMENTED AND VERIFIED** |

## M8 — Evidence & citations

| | |
|--|--|
| **Intended** | Schema, provenance, validation, persistence |
| **Actual** | Full M8 stack under `evidence_*` |
| **Tests** | `test_evidence.py` |
| **Real evidence** | M11 m8 pilot syntactic rates = 1.0; semantic review pending |
| **Status** | **IMPLEMENTED AND VERIFIED** (syntactic); semantic **NOT EMPIRICALLY VALIDATED** |

## M9 — Grounded QA

| | |
|--|--|
| **Intended** | Local LLM, grounding, abstention |
| **Actual** | `qa_service` + HF/mock LLM |
| **Tests** | `test_grounded_qa.py` (mock) |
| **Real evidence** | Track C mock only |
| **Status** | **CONFIGURED ONLY** (real Qwen); mock **IMPLEMENTED AND VERIFIED** |

## M10 — Agentic verification

| | |
|--|--|
| **Intended** | Decompose, plan, loop, sufficiency, verify, budgets, traces |
| **Actual** | `services/agent/*` + `/api/qa/agentic` |
| **Tests** | `test_agentic_verification.py` |
| **Real evidence** | Mock Track C; verifier = structural overlap not NLI |
| **Status** | **IMPLEMENTED, NOT EMPIRICALLY VALIDATED** (real LLM/semantic) |

## M11 — Experimental validation

| | |
|--|--|
| **Intended** | Dataset, annotation, runners, metrics, reproducibility |
| **Actual** | Pilot 5 PDFs / 25 Qs; runners; stamped results |
| **Tests** | `test_m11_evaluation.py` |
| **Missing** | Real-model arms; human panels; Track A scores |
| **Status** | **PARTIALLY IMPLEMENTED** |

## M11.2 — LiteParse / OCRia

| | |
|--|--|
| **Intended** | Optional OCR adapter, no silent default change |
| **Actual** | Adapter/factory/config/API query; Windows DLL **blocked** |
| **Tests** | Mocked adapter tests; integration skipped/blocked |
| **Status** | **PARTIALLY IMPLEMENTED** / host **BLOCKED** for real OCR |

---

## Track A — STAIR

| | |
|--|--|
| **Intended** | Faithful paper reproduction |
| **Actual** | Isolated package; paper analysis; train refuses without official 18-book assets; constrained trie scaffold |
| **HF audit** | `meghanadh/SearchTome` = **C RELATED REVISED** (6 books, no ToC) |
| **Status** | **BLOCKED** (paper protocol) + **SCAFFOLDED** (code) |

## Track A2 — revised SearchTome experiment

| | |
|--|--|
| **Intended** | (Implied) separate protocol on related HF set |
| **Actual** | **No** `track_a2/` package; audit only under `evaluation/track_a/source_audit/` |
| **Status** | **PLANNED** / not started |

---

## Storage architecture summary

| Store | Tech | Location |
|-------|------|----------|
| Document metadata | JSON | `data/metadata/` |
| PDFs | filesystem | `data/documents/{id}/original.pdf` |
| Parse / chunks | JSON | per-doc dirs |
| BM25 | JSON + rank_bm25 | `data/bm25/` |
| Dense vectors | **NumPy `.npy` + JSON** | `data/dense/` (typical) |
| Qdrant | — | **absent** |
| Evidence/citations | JSON | `data/evidence/` |
| Agent traces | JSON | `data/agent_traces/` |
| Eval results | JSON/MD | `evaluation/results/`, `evaluation/reports/` |
