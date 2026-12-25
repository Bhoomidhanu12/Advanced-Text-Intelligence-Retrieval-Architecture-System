# SearchTome Source Audit — `meghanadh/SearchTome`

**Audit date (UTC):** 2026-12-16  
**Pinned revision:** `48d3b3545950b3857dc3657fb22e4b79b8ed8df5` (HF lastModified 2026-10-11T08:05:46Z)  
**Machine-readable twin:** `search_tome_source_audit.json`  
**Download record:** `download_manifest.json`  
**Integrity detail:** `dataset_integrity_report.md`

## Classification

**C — RELATED REVISED DATASET**

Author-associated Hugging Face release that accompanies STAIR work, but **does not match** the original paper’s 18-book SearchTome benchmark (Table 1). Flat `{title, content}` corpora without a complete ToC hierarchy.

---

## 1. What was inspected

| Item | Result |
|------|--------|
| Dataset card / README | Inspected (CC BY-SA 4.0; 12 configs; 6 domains × 1 textbook) |
| Repo files | LICENSE, README.md, stats.json, 6×(corpus+train+dev+test).jsonl |
| Revision | **Pinned** `48d3b3545950b3857dc3657fb22e4b79b8ed8df5` |
| Configurations | All 12 loaded via `datasets` |
| Splits | corpus / train / dev / test as declared |
| Schemas | corpus: `{title, content}`; queries: `{query_id, query, gold_doc_title, answer}` |

## 2. Measured sizes (from downloaded files)

| Domain | Corpus | Train | Dev | Test |
|--------|--------|-------|-----|------|
| education | 8 | 308 | 86 | 437 |
| finance | 86 | 940 | 180 | 1214 |
| law | 47 | 591 | 152 | 820 |
| medicine | 121 | 1473 | 346 | 1996 |
| natural_sciences | 34 | 435 | 94 | 579 |
| social_sciences | 117 | 658 | 198 | 959 |
| **Total** | **413** | **4405** | **1056** | **6005** |

- Corpus + all query rows = **11,879** (matches card).  
- Test rows = **6,005** (verified).  
- Source textbooks represented = **6** (one per domain).

## 3. Comparison with paper (arXiv:2609.03874v2 Table 1)

| Question | Evidence-based answer |
|----------|----------------------|
| Does this release contain 18 books? | **No** — 6 textbooks. |
| How many source textbooks? | **6**. |
| Six or eighteen books? | **Six**. |
| Multiple books per domain? | **No** — card states “a single open-access textbook” per domain. |
| Corpus record unit? | Flat document with `title` + `content`. Titles often look chapter- or section-numbered (e.g. `1.1 …`, `1.3.1 …`), but schema does **not** mark leaf vs non-leaf. |
| Complete ToC hierarchy available? | **No** — missing parent/child/is_leaf/ToC serialization fields. |
| Original paper training examples? | **Not established.** Queries are synthetic; card does not claim identity with the 18-book Mixtral split. Scale differs sharply (HF test 6,005 vs paper Table 1 test sum ≈ 103k). |
| Splits consistent with paper? | Same *names* (train/dev/test), **not** the same counts or book inventory. |
| Questions identical to original benchmark? | **No evidence of identity**; likely a related/smaller synthetic set. |
| Explicit official complete 18-book release? | Card: “accompanies the STAIR work” / structure-aware benchmark with **six** corpora — **not** “complete Table 1 SearchTome”. |

### Book overlap with Table 1

| HF textbook | In paper Table 1? | Paper #Leaves | HF corpus docs |
|-------------|-------------------|---------------|----------------|
| Action Research (education) | **No** | — | 8 |
| Principles of Financial Accounting | **Yes** | 98 | 86 |
| Introduction to Intellectual Property (law) | **No** | — | 47 |
| Nursing Assistant | **Yes** | 118 | 121 |
| Introduction to Soil Science (nat. sci.) | **No** | — | 34 |
| Foundations of Aural Skills | **Yes** | 118 | 117 |

Even overlapping titles disagree on leaf/doc counts → not a drop-in Table 1 dump.

### Paper Table 1 books absent from this release (15)

Open Music Theory; The Whole Child…; Teaching in a Digital Age; Accounting in the Finance World; Financial and Managerial Accounting; Construction Contracting; Criminal Procedure; Tort Law…; Nursing Fundamentals; Nursing Management…; Introduction to Genetics; Principles of Mechanics; Organic Chemistry; Introduction to Comparative Government…; A Practicum in Behavioral Economics.

## 4. ToC / hierarchy audit (critical)

| Check | Result |
|-------|--------|
| Explicit ToC tree in files | **Missing** |
| Parent–child fields | **Missing** |
| `is_leaf` / leaf IDs | **Missing** |
| Paper Table 2 “leaf N.N title” serialization | **Absent** |
| Section numbering in some titles | Present as text prefixes only |
| Treat flat title list as original ToC? | **Forbidden** — not done |
| Unambiguous paper leaf-ID derivation | **Not possible** from this release alone |

STAIR’s paper protocol (complete ToC in the prompt + constrained generation over leaf titles) **cannot** be executed faithfully from these files without inventing hierarchy.

## 5. Integrity (summary)

From downloaded JSONL (see integrity report):

- All gold `gold_doc_title` values resolve to in-domain corpus titles.  
- No missing gold labels; no duplicate corpus titles within domain.  
- No train↔test query-text leakage detected.  
- Domain configs isolated (separate folders).  
- UTF-8 readable; no silent row drops.

## 6. License & provenance

- **Dataset license:** CC BY-SA 4.0 (required for ShareAlike sources).  
- **Attribution:** six open textbooks listed in LICENSE + README (authors, publishers, original CC BY / CC BY-SA).  
- **Revision / checksums:** `download_manifest.json`.  
- Authors of citation bibtex match STAIR paper author list (IBM-affiliated work) — association noted; **not** used alone to claim Table-1 completeness.

## 7. Impact on Track A training pipeline

| Question | Answer |
|----------|--------|
| Can paper-faithful Track A training proceed **without** changing protocol? | **No** |
| Why? | Protocol needs official 18-book assets + complete ToC/leaf structure; this release is a related 6-book flat retrieval set. |
| Training / Mistral load in this task? | **Not started** (per scope). |
| Production M3–M10 APIs? | **Untouched**. |

Overall Track A paper-reproduction status remains **BLOCKED** for the original protocol; this audit upgrades evidence about the HF candidate only.
