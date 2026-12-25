# M11 Final Results Report

**Generated from actual runner outputs on 2026-12-16.**  
Do not treat mock arms as production model quality.

## 1. Corpus and dataset

| Item | Value |
|------|-------|
| Documents | 5 (project-authored pilot PDFs) |
| Corpus hash | `61568c13258145c33da0e5485432d0f4d97316ef07b9b4e195d7fc747a07fe7e` |
| Questions | 25 human-reviewed (`pilot_questions_v1`) |
| Dev / test | 13 / 12 |
| Annotation | `human_reviewed` (not system-derived) |

Raw pointers: `evaluation/results/processed/track_b_latest.json`, `track_c_latest.json`, `m8_latest.json`, `hardware_probe_latest.json`.

## 2. Track A — STAIR / SearchTome

**Status: INCOMPLETE / BLOCKED**

No official SearchTome assets in-repo. No Full / Partial / Conceptual scored reproduction.  
See `evaluation/protocols/track_a_stair_status.md`.

## 3. Track B — Retrieval (test split, n=11 answerable)

Experiment: `track_b_pilot_20261216T141721Z`  
Backend mode: `bm25=real;dense=mock;rerank=mock`

| Method | Recall@1 | Recall@5 | MRR@10 | nDCG@10 | Latency ms (mean) | Claim level |
|--------|----------|----------|--------|---------|-------------------|-------------|
| BM25 | 0.636 | 1.000 | 0.849 | 0.892 | 32.9 | **Real sparse** |
| Dense | 0.000 | 0.227 | 0.106 | 0.136 | 40.2 | Mock embeddings only |
| Hybrid RRF | 0.227 | 0.955 | 0.606 | 0.715 | 61.1 | Contaminated by mock dense |
| Hybrid+CE | 0.636 | 1.000 | 0.864 | 0.904 | 65.1 | Mock reranker only |

Bootstrap 95% CIs are recorded in the JSON summary; **n is small — descriptive only**.

### Reranking comparison

On this mock-contaminated run, mock rerank improved MRR@10 vs hybrid (0.864 vs 0.606) but did not beat real BM25 on Recall@5 (tied at 1.0).  
**Reranking cannot recover chunks never retrieved**; candidate generation failures remain visible in dense mock Recall@1=0.

## 4. M8 evidence / citation (n=8 factual queries)

Experiment: `m8_pilot_20261216T141727Z`

| Metric | Value |
|--------|-------|
| Extraction success rate | 1.0 |
| Citation construction success rate | 1.0 |
| Evidence↔source integrity rate | 1.0 |
| Mean duplicate evidence rate | 0.0 |
| Manual citation semantic review | **pending** |

Dimensions separated: syntactic validity (automated) ≠ semantic support for claims.

## 5. Track C — M9 vs M10 (test split, n=12)

Experiment: `track_c_pilot_20261216T141736Z`  
`llm_backend=mock`, `hf_inference_status=not_run_mock_only`

| Arm | Abstention P | Abstention R | Mean latency ms | Mean retrieval actions | Mean iterations |
|-----|--------------|--------------|-----------------|------------------------|-----------------|
| M9 | 0.50 | 0.50 | 150.0 | — | — |
| M10 | 0.50 | 0.50 | 226.1 | 1.67 | 1.17 |

- Human answer-correctness panel: **pending** (not auto-judged).
- `structural_overlap_v1` is **not** semantic entailment / NLI.
- Additional retrieval often added latency (e.g. comparative `q_pilot_004` +132 ms) without a separate human quality gain measurement under mock LLM.

## 6. Hardware / resources

Probe: `hardware_probe_latest.json`

| Item | Value |
|------|-------|
| OS | Windows 11 10.0.26300 |
| Python | 3.12.10 |
| torch / transformers / sentence-transformers | **not_installed** |
| CUDA / T4 | not measured |
| Process RSS (probe) | ~73 MB |
| BM25 microbench (20q × 50 docs, warm) | ~8.9 ms total |
| Qwen load / gen latency | **not measured** |
| Free T4 session | **not executed** |

## 7. Reproducibility metadata

- Stamped configs under `evaluation/results/raw/*_config.json`
- Git commit: **unavailable** (directory is not a git repository in this environment)
- Random seed recorded in configs (default 42)
- Prior results are not silently overwritten (timestamped sibling files)

## 8. Statistical limitations

Pilot sample is small. Bootstrap intervals are descriptive. Multiple mock runs of the same synthetic/mock fixture are **not** independent evidence of model quality. No significance tests claimed.

## 9. Failed / incomplete experiments

1. Track A SearchTome faithful reproduction — blocked (assets).
2. Real MiniLM dense + real cross-encoder Track B — not run (optional deps missing).
3. Real `Qwen/Qwen2.5-1.5B-Instruct` M9/M10 — not run (torch/transformers missing).
4. Free Kaggle/Colab T4 resource suite — not executed.
5. Human semantic correctness / citation sampling review — pending.
6. Expansion to 100 labelled questions — deferred.

## 10. Remaining blockers

- Obtain SearchTome legally + license record for Track A.
- Install measured CPU/CUDA torch + sentence-transformers + transformers; re-run Track B/C with `backend_mode` reflecting real models.
- Schedule free T4 notebook for load/VRAM/p95 latency.
- Complete human review sample for QA correctness and citation semantics.
- Initialize git remote/repo if commit hashes are required for paper-grade provenance.
