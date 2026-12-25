# M11 — Experimental Validation, Benchmarking and Reproducibility

Evaluation-only milestone. No new retrieval/agent features. Tracks A / B / C remain separate scores.

## Research questions

1. How effective is BM25 vs dense vs hybrid vs hybrid+rerank on a labelled long-document pilot (Track B)?
2. Are M8 evidence/citation records syntactically valid and provenance-consistent?
3. How do M9 single-pass and M10 agentic QA compare on identical questions (Track C)?
4. What are runtime/resource requirements on available CPU (and free T4 when available)?
5. Can Track A (STAIR/SearchTome) be faithfully reproduced with assets on hand?

## Experimental tracks

| Track | Scope | Combined with others? |
|-------|-------|------------------------|
| A | STAIR generative ToC→leaf on SearchTome | **Never** |
| B | M3–M7 structure-aware retrieval | Separate |
| C | M9 vs M10 grounded/agentic QA | Separate |

## Dataset and corpus

- Location: `evaluation/datasets/`
- Pilot corpus: **5** project-authored multi-page PDFs (CC0 evaluation materials), including bookmark and non-bookmark docs; domains IR/ML, policy, history, biomedical brief, software.
- Manifest: `evaluation/datasets/corpus/corpus_manifest.json` (`corpus_hash` over file hashes).
- Questions: **25** human-reviewed pilot labels (`pilot_questions_v1.json`); target 100 deferred.
- Splits: `dev` / `test` with near-duplicate policy documented.
- Gold is **not** derived from system outputs.

## Gold-label methodology

See `evaluation/protocols/annotation_protocol.md`. Relevance = chunk contains designated unique token / gold excerpt.

## Evaluation protocols

- Track B runner: `evaluation/runners/run_track_b_retrieval.py`
- M8 runner: `evaluation/runners/run_m8_evidence_eval.py`
- Track C runner: `evaluation/runners/run_track_c_qa.py`
- Hardware probe: `evaluation/runners/run_hardware_probe.py`
- Track A status: `evaluation/protocols/track_a_stair_status.md` (**BLOCKED**)

## Metric definitions

IR (binary relevance): Recall@K, Precision@K, MRR@K, nDCG@K — `evaluation/metrics/ir.py` and `backend/app/services/eval_metrics.py`.

QA helpers: citation validity/coverage, abstention P/R, claim verification P/R — `evaluation/metrics/qa.py`.

Macro means over queries; bootstrap 95% CIs are **descriptive** for small n.

## Hardware profiles

| Profile | Status in this session |
|---------|------------------------|
| Local laptop CPU | Measured (Windows 11, Python 3.12) |
| MX570 2GB | Not used (torch absent) |
| Free T4 | **Not executed** |

## Reproducibility procedure

1. Build corpus: `python evaluation/runners/build_pilot_corpus.py`
2. Run track scripts; each writes stamped config under `evaluation/results/raw/` and summary under `processed/` (no silent overwrite).
3. Config captures dataset hashes, backend mode, package versions, seed, git commit (null if no git repo).

## Results (summary)

See `evaluation/reports/M11_FINAL_RESULTS.md` for numbers. Key honesty constraints:

- **BM25** metrics on the pilot are real sparse IR.
- **Dense / hybrid / rerank** in the default run used `mock` embedding/reranker backends — **not** production semantic claims.
- **M9/M10** default run used `LLM_BACKEND=mock` — HF Qwen inference **not run** (`torch`/`transformers` not installed).
- Track A: **no scores**.

## Error analysis

- Mock dense collapses ranking quality; hybrid RRF is dragged down vs BM25-only on this pilot.
- Mock rerank partially restores order but cannot invent missing candidates; still not a real cross-encoder claim.
- Agentic path adds latency (~1.5× mean in mock run) with limited abstention change under mock LLM.
- `structural_overlap_v1` remains lexical overlap, not NLI.

## Limitations

- Pilot n=25 (test subset smaller); no significance claims.
- Project-authored corpus ≠ third-party long books.
- No SearchTome assets.
- No human semantic correctness panel completed for QA answers.
- No paid APIs / paid GPUs used.

## Conclusions

M11 establishes reproducible evaluation plumbing and a real BM25 pilot baseline. Full Track B/C model claims and Track A STAIR reproduction remain **incomplete** until real embedding/rerank/LLM deps and SearchTome access are available.
