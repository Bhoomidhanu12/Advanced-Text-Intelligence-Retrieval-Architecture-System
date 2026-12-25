# STAIR Reproduction Report (Track A)

**Paper:** STAIR — STructure Aware Information Retriever (arXiv:2609.03874v2)  
**Date:** 2026-12-16  
**Track:** Independent research Track A (does not replace production M3–M10 RAG)

---

## Reproduction classification

**BLOCKED** (paper-faithful 18-book SearchTome protocol)

Required official SearchTome 18-book assets (paper-cited anonymous.4open.science release) remain unavailable as a Table-1-complete dump. No paper-protocol training or held-out test metrics were produced. Scaffolding and CI fixtures exist; they do **not** upgrade this status.

**HF candidate audit (2026-12-16):** `meghanadh/SearchTome` @ `48d3b3545950b3857dc3657fb22e4b79b8ed8df5` classified **C — RELATED REVISED DATASET** (6 books, flat corpora, no complete ToC). Details: `evaluation/track_a/source_audit/`. Not used to claim FULL/PARTIAL paper reproduction. Training not started pending approval.

---

## 1. Original paper methodology

See `docs/track_a/STAIR_PAPER_ANALYSIS.md` (sourced from arXiv HTML/PDF, not blogs).

Summary:
- Model-based indexing with two correlated SFT tasks: corpus knowledge ingestion + ToC-conditioned retrieval.
- Input: book identity + complete ToC + query; target: leaf section title string.
- Base: `mistralai/Mistral-7B-Instruct-v0.2`; LoRA r=16, α=32; max 200 epochs; early stop patience 20 on dev Recall@1; ~14k input / 64 output tokens.
- Inference: constrained generation over valid leaf titles → resolve to section text.
- Metrics: Recall@1, Recall@3, nDCG@3.

## 2. SearchTome asset provenance

| Source | Role | Status |
|--------|------|--------|
| `https://anonymous.4open.science/r/s_331/README.md` | Paper-cited code + benchmark | **404 / Gone** (inspected 2026-12-16) |
| `meghanadh/SearchTome` (HF) | Author-associated related release | **Downloaded & audited**; classification **C**; **not** Table-1 equivalent |
| `SGK86/searchtome-subset` | Community rebuild | **Not used** |

Manifest: `evaluation/track_a/searchtome_manifest.json`  
Validation: `evaluation/track_a/searchtome_validation_report.md`  
Source audit: `evaluation/track_a/source_audit/search_tome_source_audit.md`

**Books obtained (official 18-book protocol):** 0 / 18  
**Related HF textbooks obtained (non-protocol):** 6 / 6 domains (1 book each)  
**HF measured counts (pinned revision):** corpus 413; train 4405; dev 1056; test **6005**; total rows 11879  
**Complete ToC in HF release:** **absent**  
**License (HF):** CC BY-SA 4.0; revision `48d3b3545950b3857dc3657fb22e4b79b8ed8df5`

No fabricated books, queries, or gold labels. Flat title lists were **not** treated as original ToCs.

## 3. Dataset integrity results

**Official 18-book protocol:** integrity checks still **cannot run** (assets absent) — FAIL / N/A in the validation report.

**`meghanadh/SearchTome` (related release):** internal integrity **pass** on downloaded files (gold titles resolve; card counts match; no split query-text leakage; no silent drops). See `evaluation/track_a/source_audit/dataset_integrity_report.md`. This does **not** equal paper Table 1 equivalence.

CI-only fixture `track_a/data/fixtures/mini_book_v1.json` validates hierarchical ToC / gold membership for unit tests only.

## 4–6. Training configuration, revisions, training details

| Item | Intended (paper) | This run |
|------|------------------|----------|
| Base model | `mistralai/Mistral-7B-Instruct-v0.2` | **Not loaded** |
| Model / tokenizer revision | Unspecified in paper | **Not pinned / not downloaded** |
| LoRA | r=16, α=32 | Config recorded in `track_a/configs/paper_defaults.yaml` / `.json` |
| Max epochs / patience | 200 / 20 on dev R@1 | Not executed |
| Training examples | Official SearchTome train | **Refused** |

Entrypoint: `track_a/training/train_stair.py`  
- Default: exits status 2 with `blocked` if `official_18_book_searchtome.present` is false.  
- `--dry-run-fixture`: prepares fixture examples only; `reproduction_claim: none`.

## 7. Constrained decoding implementation

Implemented as a **token-prefix trie** (`track_a/decoding/trie.py`):
- Valid leaf title → token-id sequences (fixture whitespace tokenizer for CI; Mistral tokenizer wire-up deferred until assets + model load).
- `allowed_next`, invalid-prefix rejection, complete-path / leaf-id resolution, multi-path enumeration.

This is the correct *mechanism class*; it has **not** been exercised with Mistral tokenization on SearchTome leaves.

## 8. Evaluation protocol

Held-out protocol encoded in `track_a/evaluation/run_eval.py` + metrics helpers (`recall_at_k`, `ndcg_at_k`, validity rates).  
Without assets, eval writes `blocked` JSON and returns exit code 2. **No test metrics claimed.**

## 9. Per-book and per-domain metrics

**Not available** — no official test predictions.

## 10. Baseline comparisons

All paper baselines marked **blocked / unavailable** (`track_a/evaluation/baselines.py`). No invented BM25/DPR/DSI/OOTB/STAIR scores.

## 11. Original-paper comparison

Paper reference Recall@1 (reference only, **not** this run):

| System | Paper R@1 |
|--------|-----------|
| STAIR | 82.6% |
| DSI | 76.9% |
| BM25 | 59.5% |
| DPR | 68.7% |
| Mistral OOTB | 13.8% |

Similarity to these numbers is **not** claimed and was **not** measured.

## 12. Reproduction deviations

| Deviation | Classification |
|-----------|----------------|
| Official 18-book SearchTome missing | **Hard blocker** |
| `meghanadh/SearchTome` is 6-book flat set (classification C) | Related only; protocol unchanged |
| Complete ToC / leaf hierarchy absent in HF schema | Cannot run paper STAIR prompts as-specified |
| No LoRA fine-tune of Mistral-7B | Blocked / awaiting approval; not substituted |
| No constrained decode on real leaves with Mistral tokenizer | Scaffold only |
| SGK86 not used as “official” | Intentional fidelity |
| Production hybrid/BM25/dense/agentic APIs untouched | Required isolation |

## 13. Failure analysis

Primary failure mode is **asset access**, not algorithm bugs. Secondary: paper omits LR/batch/LoRA target modules and exact trie/beam algorithm — would need logging even after assets return.

## 14. Statistical limitations

No randomization tests, confidence intervals, or per-domain significance — no experimental sample.

## 15. Reproducibility instructions

1. Obtain a **verified** official 18-book SearchTome dump matching paper Table 1; record URL, license, date, checksums in `evaluation/track_a/searchtome_manifest.json` and set `local_assets.official_18_book_searchtome.present=true`.
2. Re-run validation → update `searchtome_validation_report.md`.
3. Pin HF revision for `Mistral-7B-Instruct-v0.2` + tokenizer; fill gaps for LR/batch in a dated config (label any guess as deviation).
4. `python track_a/training/train_stair.py` (remove fixture-only path for paper claim).
5. Constrained decode with **model** tokenizer over book leaf displays.
6. `python track_a/evaluation/run_eval.py` on held-out test; never tune on test.
7. Reclassify only with experimental evidence (PARTIAL or FULL).

CI (no 7B / no GPU):

```text
pytest -q track_a/tests
python track_a/training/train_stair.py --dry-run-fixture
```

---

## Final completion snapshot

| Item | Value |
|------|-------|
| SearchTome availability | Official 18-book dump **unavailable**; HF related set audited |
| Books obtained (protocol) | **0 / 18** |
| Related HF textbooks | **6** (not protocol) |
| Domains covered (HF) | **6** (1 book each) |
| Train/dev/test (HF measured) | 4405 / 1056 / 6005 |
| Dataset validation | Protocol FAIL; HF internal integrity pass (see source_audit) |
| Model + revision | Not loaded |
| Training status | **Blocked** / waiting approval (protocol unchanged) |
| Constrained decoding | Implemented (fixture); not SearchTome-executed |
| Actual test metrics | **None** |
| Baseline metrics | **None** (blocked) |
| Deviations | Asset mismatch; HF = classification C |
| Blockers | anonymous.4open 404; HF lacks ToC + 18-book inventory |
| **Classification** | **BLOCKED** (paper protocol) |
