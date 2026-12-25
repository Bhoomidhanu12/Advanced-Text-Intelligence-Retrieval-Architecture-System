# M6 — Hybrid Retrieval (BM25 + Dense + RRF)

Status: implemented (engineering). Decisions are **provisional**. OPEN-UQ / CONF remain open.

## Architecture

```
Query + filters
    ├─► BM25Retriever  (candidate top_k = bm25_top_k)
    ├─► DenseRetriever (candidate top_k = dense_top_k)
    └─► Reciprocal Rank Fusion (rrf_k)
            └─► final top_k HybridSearchResponse
```

- `/api/search` (BM25) and `/api/search/dense` remain independently callable and unchanged in behavior.
- Hybrid does **not** add raw BM25 scores to cosine scores.
- Fusion version: `rrf_v1`.

## RRF formula

For each chunk \(c\):

\[
\mathrm{RRF}(c) = \sum_{r \in R_c} \frac{1}{k + \mathrm{rank}_r(c)}
\]

where \(R_c\) is the set of retrievers that returned \(c\), ranks are **1-based**, and missing retrievers contribute **nothing** (not zero).

Default \(k = 60\) (configurable).

### Worked example

| Retriever | Rank 1 | Rank 2 |
|-----------|--------|--------|
| BM25 | A | B |
| Dense | B | A |

With \(k=60\):

- A: \(1/61 + 1/62\)
- B: \(1/62 + 1/61\) (equal to A)
- Tie-break: lower `chunk_id`

RRF scores are **ranking scores**, not probabilities or confidence.

## API

### `POST /api/search/hybrid`

Request:

```json
{
  "query": "How does the author explain the central argument?",
  "top_k": 10,
  "bm25_top_k": 30,
  "dense_top_k": 30,
  "rrf_k": 60,
  "document_ids": [],
  "section_path_contains": null
}
```

Response (shape): `HybridSearchResponse` with `results[]` as `RetrievalHit` including:

- `hybrid_score`, `score` / `score_type=rrf`
- `bm25_rank`, `dense_rank` (null if absent)
- `bm25_score`, `dense_score` (null if absent)
- `contributing_retrievers`
- full M3 provenance (+ `source_*_offset` when resolvable)

Timings: `bm25_duration_ms`, `dense_duration_ms`, `fusion_duration_ms`, `search_duration_ms`.

### Errors (no silent fallback)

| Code | When |
|------|------|
| `bm25_index_unavailable` | Requested/global BM25 index missing |
| `dense_index_unavailable` | Dense index missing |
| `stale_bm25_index` / `stale_dense_index` | Index out of sync with chunks/model |
| `hybrid_indexes_unavailable` | No doc has both indexes |
| `invalid_query` | Empty query |

## Configuration defaults (provisional)

| Setting | Default |
|---------|---------|
| `RRF_K` | 60 |
| `HYBRID_BM25_TOP_K` | 30 |
| `HYBRID_DENSE_TOP_K` | 30 |
| `HYBRID_DEFAULT_TOP_K` | 10 |

## Index lifecycle

Unchanged from M4/M5: reparse invalidates both; delete removes both; chunk save refreshes BM25 and refreshes dense **if** dense already exists. Hybrid never rebuilds indexes on search.

## Evaluation methodology

Labelled **synthetic ranked lists** (not live MiniLM quality):

| Method | Recall@3 | MRR@3 | nDCG@3 (approx) |
|--------|----------|-------|-----------------|
| BM25 (gold@3) | 1.0 | 0.333 | lower |
| Dense (gold@1) | 1.0 | 1.0 | 1.0 |
| Hybrid RRF | 1.0 | 1.0 | 1.0 |

Fixture design: gold appears in both lists (BM25@3 + Dense@1); top BM25 distractors are absent from dense. Hybrid keeps gold@1 and beats BM25 MRR. **Not** a claim of production retrieval gains.

## Performance (mocked embeddings, synthetic)

Reported via hybrid response fields on developer CI-like runs: BM25/dense/fusion latencies in low milliseconds; wall clock soft-bounded in tests. Label as **synthetic/mocked**.

## Known limitations

- Requires both indexes for searched documents (by design).
- Mock dense backend is not semantic; live quality needs real embeddings + labelled corpus.
- No cross-encoder rerank, query rewrite, or agents (later milestones).
- Brute-force dense + in-memory BM25 unchanged.

## Test results

See pytest: hybrid unit + API tests plus full M0–M5 regression suite.
