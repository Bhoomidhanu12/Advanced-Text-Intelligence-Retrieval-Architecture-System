# Track A — STAIR / SearchTome status

## Status: **BLOCKED**

Faithful STAIR reproduction on the official SearchTome protocol was **not** executed.

Authoritative report: `docs/track_a/STAIR_REPRODUCTION_REPORT.md`  
Paper analysis: `docs/track_a/STAIR_PAPER_ANALYSIS.md`  
Manifest: `evaluation/track_a/searchtome_manifest.json`

### Required assets

- Official SearchTome 18-book benchmark + gold leaf labels (paper Table 1)
- STAIR generative leaf-selection training protocol
- Constrained decoding over valid leaf titles (model tokenizer)
- Documented prompt, decoding, and candidate constraints

### Blocker

Paper-cited `anonymous.4open.science` release returns **404**. No verified Table-1-equivalent 18-book dump was obtained.

`meghanadh/SearchTome` was **downloaded and audited** (revision `48d3b3545950b3857dc3657fb22e4b79b8ed8df5`): classification **C — RELATED REVISED DATASET** (6 textbooks, flat `{title,content}`, no complete ToC). See `evaluation/track_a/source_audit/`. It is **not** treated as the official complete benchmark. `SGK86/searchtome-subset` remains unused.

### Reproduction level

| Level | Claimed? |
|-------|----------|
| Full | No |
| Partial | No |
| Conceptual | Scaffolding only — **not** scored as Conceptual reproduction of the paper protocol |
| **BLOCKED** | **Yes** |

### What exists locally (non-claim)

- Isolated package under `track_a/` (ToC, prompts, trie, resolve, metrics, train/eval entrypoints)
- CI fixture + unit tests (`pytest track_a/tests`) — no 7B download
- Train/eval scripts refuse paper-claim runs without `official_18_book_searchtome.present`

### Explicit non-claims

- Production M3–M10 hierarchical / hybrid / agentic retrieval is **not** STAIR.
- No SearchTome metrics are claimed.
- Fixture dry-run is not a reproduction.

### Next step when unblocked

1. Obtain official SearchTome legally; record hash + license in the manifest.
2. Pin Mistral-7B + tokenizer revisions; run LoRA per paper config.
3. Evaluate held-out test with constrained decoding.
4. Reclassify Full / Partial only with experimental evidence.
