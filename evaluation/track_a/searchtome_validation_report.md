# SearchTome Validation Report (Track A)

**Date:** 2026-12-16 (updated after HF source audit)  
**Protocol expected:** Paper Table 1 — 18 books, 6 domains, train/dev/test with gold leaves + complete ToC.

## Executive result

| Check | Result |
|-------|--------|
| Official 18-book release present locally | **FAIL** |
| anonymous.4open.science reachable | **FAIL** (404) |
| Paper Table 1 book inventory satisfied | **FAIL** (0/18 protocol books) |
| Train/dev/test integrity on official assets | **N/A** — assets absent |
| Silent dropping of invalid records | **N/A** / none for HF audit |

## Official link probe

| URL | Status |
|-----|--------|
| `https://anonymous.4open.science/r/s_331/README.md` | HTTP 404 / unavailable |

## Audited related release — `meghanadh/SearchTome`

Full audit: `evaluation/track_a/source_audit/`

| Item | Verified value |
|------|----------------|
| Pinned revision | `48d3b3545950b3857dc3657fb22e4b79b8ed8df5` |
| License | CC BY-SA 4.0 |
| Source textbooks | **6** (1 per domain) |
| Corpus / train / dev / test | **413 / 4405 / 1056 / 6005** |
| Gold titles resolve | **Pass** (all query rows) |
| Complete ToC hierarchy | **Missing** |
| Equivalence to paper Table 1 | **False** |
| Source-audit classification | **C — RELATED REVISED DATASET** |
| Used for paper-protocol training | **No** |

### SGK86/searchtome-subset

- Community rebuild; explicitly not the expired official dump.
- **Not used.**

## Synthetic CI fixture

`track_a/data/fixtures/mini_book_v1.json` — 1 toy book, hierarchical ToC, few queries.  
Purpose: unit tests for ToC / trie / metrics only. **Not** SearchTome.

## Conclusion

Cannot validate the **official** 18-book SearchTome protocol. The Hugging Face author-associated release is internally consistent but is a **related revised** 6-book flat benchmark without complete ToC — insufficient for paper-faithful STAIR training without an approved protocol change.  
Track A experimental training/evaluation on the **paper** protocol remains **blocked**.
