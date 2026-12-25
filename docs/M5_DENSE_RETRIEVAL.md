# M5 — Dense Retrieval Engine

Status: implemented (engineering). Choices are **provisional**. CONF-* / OPEN-UQ-* remain open.

## Embedding model selection

| Model | Size | Dim | License | CPU | Notes |
|-------|------|-----|---------|-----|-------|
| **`sentence-transformers/all-MiniLM-L6-v2` (default)** | ~22M | 384 | Apache-2.0 | Excellent | Symmetric encode; no query/doc prompt |
| `BAAI/bge-small-en-v1.5` | ~33M | 384 | MIT | Good | Set `EMBEDDING_QUERY_PREFIX=Represent this sentence for searching: ` |
| `mock/...` | n/a | configurable | n/a | Instant | Deterministic hash vectors for tests only — **not** semantic quality |

Default remains configurable via `EMBEDDING_MODEL_ID` / `EMBEDDING_BACKEND`.

Revision: optional `EMBEDDING_MODEL_REVISION` (HF revision pin). Mock uses revision `mock-1`.

### Query vs document encoding

- MiniLM: empty prefixes (symmetric).
- BGE-style: configure `EMBEDDING_QUERY_PREFIX` / `EMBEDDING_DOCUMENT_PREFIX`.
- Indexing uses `role=document`; search uses `role=query`.

## Vector storage decision

**Chosen:** per-document NumPy `dense_vectors.npy` + `dense_index.json` provenance sidecar, registry at `data/dense/registry.json`.

| Option | Decision |
|--------|----------|
| Filesystem + NumPy | **Selected** — matches existing storage, no service, CPU-friendly |
| FAISS | Deferred — ANN useful later; adds native build complexity |
| Chroma / Qdrant | Deferred — OPEN-UQ-01; heavier than needed for M5 |

Not a production ANN scalability claim.

## Similarity

- Metric: **cosine similarity** (embeddings L2-normalized by default).
- Score field: `dense_score` / `score` with `score_type=dense`.
- Not a probability or calibrated confidence.
- Ranking: score desc, then `document_id`, then `chunk_id`.
- No top-K padding: require `score > min_score` when set; otherwise require `score > 0`.

## Device selection

| Setting | Behavior |
|---------|----------|
| `EMBEDDING_DEVICE=cpu` | Always CPU |
| `cuda` | CUDA if available, else CPU + warning |
| `auto` (default) | `t4_class` / `gpu_24gb_optional` → CUDA if present; `low_vram` / `cpu` → CPU |

Does not silently place models on tiny GPUs when profile is `low_vram`.

## Index lifecycle

| Event | Behavior |
|-------|----------|
| `POST …/dense-index` | Build / no-op if fresh; `force=true` rebuilds |
| Chunk save | Rebuild dense **only if** dense index already exists |
| Reparse | Invalidate dense (+ BM25 + chunks) |
| `DELETE …/dense-index` | Remove vectors + sidecar |
| Document delete | Remove dense registry entry + files |
| Model/dim/config mismatch | `stale=true`; search skips incompatible docs |

Schema version: `dense_index_v1`. Embedding config version: `embed_v1`.

## RetrievalHit contract

Shared with M4. Additive field: `dense_score` (optional). BM25 responses unchanged aside from optional null `dense_score`.

## APIs

| Method | Path | Notes |
|--------|------|-------|
| POST | `/api/search/dense` | Dense only — does **not** alter `/api/search` BM25 |
| POST | `/api/documents/{id}/dense-index` | Build/rebuild |
| GET | `/api/documents/{id}/dense-index` | Status + stale |
| DELETE | `/api/documents/{id}/dense-index` | Remove dense index |
| GET | `/api/dense-index/stats` | Stats |

## Performance (mock backend, synthetic)

Measured on developer machine with `EMBEDDING_BACKEND=mock`, dim=32 (test config). Indicative only:

| Metric | Approx |
|--------|--------|
| Dense index build (few chunks) | tens of ms |
| Search | low ms (`search_duration_ms` in response) |
| Index size | sidecar JSON + float32 matrix (`dim × chunks × 4` bytes) |

Real MiniLM load/embed times depend on first download and hardware — measure locally after `pip install sentence-transformers`. **No labelled retrieval-quality claim** without an eval set.

## Limitations

- Mock backend is not semantic.
- Dense auto-rebuild only when an index already exists (avoids surprise downloads).
- Brute-force cosine over loaded vectors (no ANN).
- Incompatible model/dim indexes are skipped, not auto-migrated.
- `sentence-transformers` is an **optional** dependency.

## Deferred

- Hybrid / RRF (M6).
- FAISS/Qdrant (OPEN-UQ-01).
- Cross-encoder rerank, agents, STAIR.
- Labelled dense quality benchmarks.
