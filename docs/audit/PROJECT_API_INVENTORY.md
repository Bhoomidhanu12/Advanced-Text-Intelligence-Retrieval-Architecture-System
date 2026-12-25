# Project API Inventory

**Audit date:** 2026-12-16  
**Mount:** all routers under `/api` via `backend/app/main.py` L39–49.  
**Functional** here means: registered + covered by automated API/unit tests with mock backends (unless noted). Destructive endpoints were **not** executed against live production data in this audit.

| Method | Endpoint | Router file | Primary service | Persistence | Tests | Functional (tests) |
|--------|----------|-------------|-----------------|-------------|-------|--------------------|
| GET | `/api/health` | `api/health.py` | settings/version | none | `test_health.py` | Yes |
| POST | `/api/documents` | `api/documents.py` | DocumentStore | PDF+meta | `test_documents.py` | Yes |
| GET | `/api/documents` | `api/documents.py` | DocumentStore | meta | `test_documents.py` | Yes |
| GET | `/api/documents/{id}` | `api/documents.py` | DocumentStore | meta | `test_documents.py` | Yes |
| DELETE | `/api/documents/{id}` | `api/documents.py` | DocumentStore | deletes all derived | `test_documents.py` | Yes |
| POST | `/api/documents/{id}/parse` | `api/parsing.py` | parser factory | parse.json | `test_parsing.py`, liteparse | Yes (existing); liteparse blocked on host |
| GET | `/api/documents/{id}/parse` | `api/parsing.py` | store | parse.json | parsing tests | Yes |
| GET | `/api/documents/{id}/pages/{i}/text` | `api/parsing.py` | PyMuPDF extract | PDF | parsing tests | Yes |
| GET | `/api/documents/parser/status` | `api/parsing.py` | settings/adapter | none | liteparse tests | Yes |
| GET/POST | `/api/documents/{id}/structure` | `api/structure.py` | structure/chunking | parse | `test_structure_chunking.py` | Yes |
| GET | `/api/documents/{id}/sections` | `api/structure.py` | structure | parse | structure tests | Yes |
| POST/GET | `/api/documents/{id}/chunks` | `api/structure.py` | chunking | chunks.json + BM25 refresh | structure tests | Yes |
| GET | `/api/documents/{id}/chunks/{cid}` | `api/structure.py` | store | chunks | structure tests | Yes |
| GET | `/api/documents/{id}/chunks/{cid}/provenance` | `api/structure.py` | store | chunks | structure tests | Yes |
| POST | `/api/search` | `api/retrieval.py` | BM25 search | bm25 index | `test_bm25_retrieval.py` | Yes |
| POST/GET/DELETE | `/api/documents/{id}/index` | `api/retrieval.py` | BM25IndexService | bm25 | bm25 tests | Yes |
| GET | `/api/index/stats` | `api/retrieval.py` | BM25 registry | bm25 | bm25 tests | Yes |
| POST | `/api/search/dense` | `api/dense.py` | dense retrieval | dense npy | `test_dense_retrieval.py` | Yes (mock emb) |
| POST/GET/DELETE | `/api/documents/{id}/dense-index` | `api/dense.py` | DenseIndexService | dense | dense tests | Yes (mock) |
| GET | `/api/dense-index/stats` | `api/dense.py` | dense registry | dense | dense tests | Yes |
| POST | `/api/search/hybrid` | `api/hybrid.py` | hybrid RRF | bm25+dense | `test_hybrid_retrieval.py` | Yes (mock dense) |
| POST | `/api/search/rerank` | `api/rerank.py` | rerank service | none (scores) | `test_reranking.py` | Yes (mock CE) |
| POST | `/api/evidence/extract` | `api/evidence.py` | EvidenceService | evidence/ | `test_evidence.py` | Yes |
| GET | `/api/evidence/{id}` | `api/evidence.py` | EvidenceStore | evidence/ | evidence tests | Yes |
| GET | `/api/documents/{id}/evidence` | `api/evidence.py` | EvidenceStore | evidence/ | evidence tests | Yes |
| GET | `/api/evidence/{id}/citation` | `api/evidence.py` | EvidenceStore | citations | evidence tests | Yes |
| POST | `/api/qa/answer` | `api/qa.py` | qa_service | may create evidence | `test_grounded_qa.py` | Yes (mock LLM) |
| POST | `/api/qa/agentic` | `api/qa.py` | AgenticOrchestrator | traces+evidence | `test_agentic_verification.py` | Yes (mock) |
| GET | `/api/qa/agentic/config` | `api/qa.py` | settings | none | agentic tests | Yes |
| GET | `/api/qa/agentic/{execution_id}` | `api/qa.py` | AgentTraceStore | agent_traces/ | agentic tests | Yes |
| GET | `/api/qa/model` | `api/qa.py` | llm status | none | grounded_qa tests | Yes |

## Compatibility notes

- M0–M10 endpoints coexist; BM25 `/api/search` unchanged by dense/hybrid/agentic.  
- Track A has **no** production API surface.  
- Frontend consumes only a **subset** (health + documents + parse).

## Conversation document selection (added 2026-12-24)

`POST /api/conversation/{id}/ask` (`api/conversation.py`, tests `test_conversation.py`, `test_document_selection.py`):

- `document_ids` list: searched exactly as given. `[]` returns `document_selection_required` (400); it no longer means all ready documents.
- `document_ids` omitted: inherits the previous turn's selection; on a first turn returns `document_selection_required` (400), or `documents_not_ready` (409) if nothing is indexed.
- Unknown ID: `document_not_found` (404). Unindexed ID: `documents_not_ready` (409). Errors arrive as SSE `error` events.
- Turns and `active_run` add `document_ids` and `documents` (`document_id`, `filename`); the `answer` event adds `documents`.
- The `document_selection` stage metadata adds `document_labels` and `selection_source`.
- `/api/search*`, `/api/qa/answer` and `/api/qa/agentic` are unchanged: an empty `document_ids` still means all indexed documents.

### Conversation history (added 2026-12-24)

- `GET /api/conversation`: saved conversations, latest activity first (`title`, timestamps, `turn_count`, `running`). Never-used empty conversations are omitted.
- `PATCH /api/conversation/{id}` `{"title": ...}` (1 to 120 characters): rename; does not change `updated_at`.
- `DELETE /api/conversation/{id}`: 204; 409 `conversation_busy` while a run is active.
- Run state (`active_run`, now with `query`) is held in memory and no longer written to the conversation file.

## Answer quality, phase 1: additive response fields

- `QAAnswerResponse.prompt_evidence[]`: `evidence_id`, `document_id`, `chunk_id`, `physical_page_indices`, `text`, `chars_sent`, `chars_total`, `truncated`.
- `AnswerClaim.part` (1-based, reported by the model); `support_status` can be `unverified`.
- `metadata.question_parts` and `metadata.claim_support_verification` (`not_performed`) on `/api/qa/answer`; `metadata.prompt_evidence` on `/api/qa/agentic`.
