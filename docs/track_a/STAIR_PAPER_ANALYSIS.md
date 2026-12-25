# STAIR Paper Analysis (arXiv:2609.03874v2)

**Source of truth:** paper HTML/PDF on arXiv (v2, 13 Oct 2026).  
**Not authoritative:** blogs, Auto-STAIR demos, community rebuilds.

## Problem formulation (§4.1)

Given long document \(D\) and \(\mathrm{ToC}_D=\{T_1,\ldots,T_n\}\), leaf nodes \(LN_D\) are ToC titles with no children.  
**Goal:** retrieve leaf \(T_l \in LN_D\) whose content answers query \(q\).  
Target is a **semantic leaf section title**, not a numeric chunk ID.

## Training tasks (§4.2)

Two correlated objectives in one supervised SFT setup:

1. **Corpus knowledge ingestion** — map content-derived queries to section titles so the model stores corpus knowledge via ToC titles (vs DSI numeric/doc IDs).
2. **ToC-conditioned retrieval** — given book identity + **complete ToC** + query, generate the correct leaf title.

Training input: `prompt + (q, ToC_D)`.  
`ToC_D` is constant per book; prompt is fixed.  
Target: leaf title string \(T_l\).

## Prompt / target format (Table 2)

```
### Book: <book name>
Pick the best section from the table of contents below
which can answer the user query below. Only generate
the section name, do not generate any explanation!
### Table of Contents
... hierarchical ToC with "leaf <number> <title>" lines ...
### Query: <query>
### Section: leaf
```

**Completion:** e.g. `12.9 Step seven: design course structure and learning`

Ambiguities (not fully specified in paper):
- Exact whitespace / “leaf” prefix in completion vs title-only.
- Disambiguation when duplicate titles appear under different parents.
- Whether non-leaf lines are included in ToC serialization (examples include chapter headings + leaves).
- Learning-rate, batch size, optimizer, LoRA target modules — **not stated**.
- Exact constrained-decoding algorithm — only “constrained generation, restricting the output vocabulary to valid ToC leaf nodes” (Figure 2).

## Model architecture (§5.2)

| Item | Paper |
|------|-------|
| Base | `mistralai/Mistral-7B-Instruct-v0.2` |
| Adaptation | LoRA, \(r=16\), \(\alpha=32\) |
| Max epochs | 200 |
| Early stopping | patience 20 on **dev Recall@1** |
| Max input (STAIR) | ~14k tokens |
| Max input (DSI) | 512 tokens |
| Max output | 64 tokens |
| Tokenizer revision | not pinned in paper |

## Dataset construction (§3)

- 18 open textbooks, 6 domains × 3 books (Table 1).
- PDF → PyMuPDF ToC + section text.
- Paragraphs → Mixtral-8x7B synthetic questions.
- Split: portion train, small dev (checkpoint), majority test.
- Gold = ToC leaf entry for each query.

Exact per-book train/dev/test counts: Table 1 in paper.

## Inference (§4 / Fig. 2 Stage 3)

1. Book + query → build complete ToC input.  
2. Generate leaf titles under **constrained generation** over valid leaves.  
3. Ranked valid predictions (beam / top-k implied by baselines using beam for Mistral).  
4. Resolve title → source section content.

## Evaluation (§5)

- Metrics: Recall@1, Recall@3, nDCG@3 (BeIR).  
- Per-book reporting; domain aggregates in Table 4.  
- Hallucination = generating non-leaf / invalid identifier.

## Baselines (§5.1)

| System | Notes |
|--------|-------|
| Mistral OOTB | beam top-k; R@1 ≈ 13.8% overall |
| BM25 | Elasticsearch 8.11.2; leaf as doc |
| DPR | NV-Embed-v2; 512/256 lengths |
| DSI | fine-tuned Mistral without ToC input; R@1 76.9% |
| STAIR | R@1 **82.6%** |

## Original results (reference only)

STAIR 82.6% R@1 vs DSI 76.9%, BM25 59.5%, DPR 68.7%, Mistral 13.8%.  
Significance: randomization test (Smucker et al., 2007), p=0.05 per domain.

## Official asset links (paper)

- Abstract / abs: `https://anonymous.4open.science/r/s_331/README.md` (cited for code+benchmark).  
- Later abstract text also mentions GitHub + Hugging Face without stable URLs in v2 body for the 18-book release.  
- Inspected 2026-12-16: anonymous URL returns **404/Gone**.

## Limitations (§8)

Requires corpora with existing global structure; future work on induced ToC / zero-shot iterative retrieval.
