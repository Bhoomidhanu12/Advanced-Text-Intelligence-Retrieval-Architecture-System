# M7 — Cross-Encoder Reranking

Status: implemented (engineering). Decisions are **provisional**. OPEN-UQ / CONF remain open.

## Why reranking

Bi-encoder retrieval (dense) and lexical BM25 + RRF maximize **recall** cheaply. A cross-encoder jointly encodes `(query, passage)` and typically improves **precision** on a small candidate set — at higher cost per pair.

## Bi-encoder vs cross-encoder

| | Bi-encoder (M5) | Cross-encoder (M7) |
|--|-----------------|---------------------|
| Encode | Query and doc separately | Query+doc together |
| Score | Cosine / dot | Model relevance logit |
| Cost | Index once; fast search | O(candidates) per query |
| Use | Candidate generation | Reorder top-N |

## Pipeline

```
Query
  → BM25 + Dense + RRF (hybrid)
  → Top-N candidates (candidate_top_k)
  → Cross-encoder scores
  → Final Top-K
```

BM25 / dense / hybrid endpoints remain independently callable and behaviorally unchanged.

## Model selection

| Candidate | Size | License | Notes |
|-----------|------|---------|-------|
| **`cross-encoder/ms-marco-MiniLM-L-6-v2` (default)** | ~22M | Apache-2.0 | MS MARCO; strong CPU/T4; widely used |
| Larger MiniLM / electra cross-encoders | larger | varies | Better quality, heavier |

**Chosen default:** MiniLM-L-6-v2 — fits CPU and free T4, open license, no paid API.

Configurable: `RERANKER_MODEL_ID`, `RERANKER_MODEL_REVISION`.

## API

### `POST /api/search/rerank`

```json
{
  "query": "How does the author explain the central argument?",
  "candidate_mode": "hybrid",
  "candidate_top_k": 30,
  "top_k": 10,
  "bm25_top_k": 30,
  "dense_top_k": 30,
  "rrf_k": 60,
  "document_ids": []
}
```

Response includes: reranked hits with `rerank_score`, `rerank_rank`, `reranker_model`, preserved hybrid/bm25/dense fields + provenance, and `hybrid_duration_ms` / `rerank_duration_ms` / `search_duration_ms`.

`rerank_score` is a ranking score — **not** a probability or calibrated confidence.

## Configuration

| Setting | Default | Notes |
|---------|---------|-------|
| `RERANKER_ENABLED` | true | `/api/search/rerank` returns 403 if false |
| `RERANKER_BACKEND` | `cross_encoder` | `mock` for CI only |
| `RERANKER_MODEL_ID` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | |
| `RERANKER_DEVICE` | `auto` | `low_vram` → CPU |
| `RERANKER_BATCH_SIZE` | 16 | |
| `RERANKER_MAX_CANDIDATES` | 50 | Caps candidate_top_k |

## Error behavior

| Code | Meaning |
|------|---------|
| `reranker_disabled` | Enabled flag false |
| `reranker_unavailable` | sentence-transformers missing |
| `reranker_load_failed` | Model load error |
| `reranker_inference_failed` | Predict failure |

**No silent fallback** to unreranked hybrid results while claiming success. **No silent mock** in production (`cross_encoder` backend).

## Evaluation (labelled synthetic fixture + mock scorer)

| Method | MRR@3 | Recall@3 |
|--------|-------|----------|
| BM25 (gold@3) | 0.333 | 1.0 |
| Dense (gold@1) | 1.0 | 1.0 |
| Hybrid (gold@3) | 0.333 | 1.0 |
| Hybrid+Rerank (mock) | 1.0 | 1.0 |

On this **synthetic mock-overlap** fixture, reranking lifts gold to rank 1 vs hybrid. **Not** a claim that the real MiniLM cross-encoder improves a production corpus.

Optional `@pytest.mark.integration` runs real CrossEncoder when `sentence-transformers` is installed.

## Performance

| Mode | Notes |
|------|-------|
| Mock CI | Rerank latency typically << 1s for tiny candidate sets |
| Real MiniLM | Depends on CPU/GPU, batch size, candidate count; measure locally |

## Limitations

- M7 supports `candidate_mode=hybrid` only.
- Mock backend is lexical overlap — not semantic.
- Cross-encoder cost grows with candidates; cap via `RERANKER_MAX_CANDIDATES`.
- No query rewrite, agents, or answer generation.
