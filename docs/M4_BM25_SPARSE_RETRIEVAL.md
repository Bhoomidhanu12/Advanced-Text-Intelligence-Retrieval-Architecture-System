# M4 — BM25 Sparse Retrieval

Status: implemented (engineering). Choices below are **provisional** unless stakeholder-approved. CONF-* / OPEN-UQ-* remain open.

## BM25 implementation choice

| Choice | Detail |
|--------|--------|
| Library | [`rank-bm25`](https://pypi.org/project/rank-bm25/) `BM25Okapi` (v0.2.2) |
| Why | Small, widely used Okapi BM25; no external service; easy to replace behind `BM25Retriever` |
| Formula | Okapi BM25 with TF saturation (`k1`), length normalization (`b`), IDF over the active candidate corpus |
| Limitations | In-memory scoring over loaded token lists; not a production inverted-index engine; IDF is computed on the **filtered candidate set** for a query (not a frozen global collection stats store); scores are **not** probabilities and are **not** comparable across different queries as calibrated confidence |

Custom BM25 was not justified for M4.

### Scoring parameters (provisional)

| Param | Default | Env | Notes |
|-------|---------|-----|-------|
| `k1` | `1.5` | `BM25_K1` | Common literature default band ~1.2–2.0 |
| `b` | `0.75` | `BM25_B` | Standard length-normalization weight |
| `min_score` | `None` (optional, exclusive) | `BM25_MIN_SCORE` | When set, keep `score > min_score`; default is no numeric floor |
| `top_k` default | `10` | `BM25_DEFAULT_TOP_K` | Request may override (1–200); **not** hardcoded to 5 |

**Relevance gate:** a hit is returned only if at least one query token overlaps the chunk tokens. This avoids padding top-K with non-matching chunks. Note: `rank-bm25` Okapi IDF can be **negative** when terms are common relative to a small candidate set; negative scores can still indicate a lexical match and are ranked accordingly. Scores remain uncalibrated across queries.

## Tokenization / preprocessing

Version: **`tokenizer_v1`**

Pipeline (identical for index + query):

1. Unicode NFKC
2. Casefold
3. Whitespace collapse
4. Regex tokenization preserving `c++`, `c#`, `machine-learning`, dotted identifiers, alphanumerics
5. No stop-word removal
6. No stemming

Empty text → empty token list (chunk skipped at index time with warning).

## Index schema

Version: **`bm25_index_v1`**

Each `IndexedChunkRecord` preserves M3 provenance:

`chunk_id`, `document_id`, `node_id`, `parent_node_id`, `section_title`, `section_path`, `physical_page_indices`, `page_labels`, `start_physical_page_index`, `end_physical_page_index`, `text`, `text_hash`, `chunk_index`, plus persisted `tokens`.

### Persistence

| Artifact | Location |
|----------|----------|
| Per-document index | `data/documents/{document_id}/bm25_index.json` |
| Registry | `data/bm25/registry.json` |

Recovery after restart: `BM25IndexService` reloads all `bm25_index.json` files under `documents/`. No separate DB.

Text is retained on the indexed record for provenance round-trip (acceptable for M4 scale; may be slimmed later).

## Lifecycle

| Event | Behavior |
|-------|----------|
| Chunk generation (`save_chunks`) | Rebuild that document’s BM25 artifact (incremental replace) |
| Explicit `POST …/index` | Build or no-op if fresh; `force=true` rebuilds |
| Reparse | Invalidates chunks **and** BM25 index |
| Rechunk | Writes new chunks then refreshes index |
| `DELETE …/index` | Removes sparse index only |
| `DELETE …/documents/{id}` | Removes index registry entry + document directory |
| Stale detection | Compares indexed chunk IDs, source SHA256, tokenizer/schema versions, k1/b |

## Retrieval interface

`BM25Retriever.search(SearchRequest) -> SearchResponse`

Conceptual future siblings (not implemented): `DenseRetriever`, `HybridRetriever`.

Shared hit contract: `RetrievalHit` with generic `score` / `score_type` plus `bm25_score` when lexical.

Tie-break (deterministic): higher score → lower `document_id` → lower `chunk_id`.

Section filter: optional `section_path_contains` (case-insensitive substring).

## API contracts

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/search` | BM25 search body: `query`, `top_k`, `document_ids`, `section_path_contains?`, `min_score?` |
| POST | `/api/documents/{id}/index` | Build/rebuild (`force`) |
| GET | `/api/documents/{id}/index` | Status + stale flag |
| DELETE | `/api/documents/{id}/index` | Remove from index |
| GET | `/api/index/stats` | Global indexing statistics |

Errors use existing `AppError` JSON schema. Filesystem paths are not exposed.

Scores in responses are BM25 lexical relevance scores (`score_type=bm25`), not semantic similarity.

## Performance measurements (synthetic fixture)

Measured during automated `test_performance_smoke` on developer machine (indicative only):

| Metric | Observed bound in tests |
|--------|-------------------------|
| Index+chunk prepare (12 short pages) | Soft assert `< 30s` |
| Search latency | Soft assert `< 5s`; response includes `search_duration_ms` |
| Stats | `indexed_chunks`, `index_dir_bytes` reported via `/api/index/stats` |

**Do not** treat these as production scalability guarantees.

## Architecture prep for M5

- `RetrievalHit` / `SearchResponse` are method-agnostic aside from optional `bm25_*` fields.
- Index/tokenizer versions are explicit on responses for fusion debugging later.
- Dense embeddings / vector DB / RRF are **out of scope** for M4.

## Known limitations

- Full corpus rescored in process memory (no postings list).
- IDF over filtered candidate subset can differ from a global fixed collection.
- Auto-index on every chunk save may be heavy for huge docs (acceptable provisionally).
- No background job queue; indexing is synchronous in the request that saves chunks / builds index.
- Aggressive linguistic normalization intentionally avoided.

## Deferred decisions

- OPEN-UQ-01 long-term store; production IR engine choice.
- Global vs filtered IDF statistics.
- Stopwords / stemming evaluation.
- Async/background indexing.
- CONF-* documentation conflicts remain postponed.
