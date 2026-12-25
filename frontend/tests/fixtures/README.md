Fixtures are real responses captured from the FastAPI app (commit 18e113b) via TestClient with
mock backends, a temporary data dir, and no model loading:

- `documents_list.json`: five documents at different stages (not parsed, parsed, chunked+BM25,
  dense recorded, dense `missing_artifact`)
- `document_detail_*.json`: GET /api/documents/{id}
- `backends_mock|real_not_loaded|unavailable.json`: GET /api/system/backends under each config
  (real_not_loaded used stub modules so dependency probes succeed; nothing was loaded)
- `error_422|404|500.json`: standardized error envelopes
- `health_*.json`: GET /api/health

They are static snapshots and can drift from the backend; regenerate them if the contract changes.

`action_*.json` capture the pipeline action endpoints (same method: TestClient, mock backends, temp
data dir, no model loading):

- `action_chunk_ok|cached.json`: POST /chunks, first call and an unforced repeat (bodies are identical,
  and both contain full chunk text, which the frontend deliberately drops)
- `action_bm25_up_to_date|rebuilt.json`: POST /index without and with `force=true`
- `action_dense_built_mock|up_to_date.json`: POST /dense-index; the up-to-date response carries no
  `backends` entry, so the embedding backend kind is not reported there
- `action_error_*.json`: chunk before parse (404), index before chunks (404), `max_chars` below the
  minimum (422), overlap >= max_chars (400), dense build with the embedding package absent (503)
- search_*_mock_backend.json: responses captured from the real FastAPI app with MOCK embedding/reranker backends (Phase A contract fixtures; not model output).
