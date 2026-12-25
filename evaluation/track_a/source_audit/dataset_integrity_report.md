# Dataset Integrity Report — `meghanadh/SearchTome`

**Pinned revision:** `48d3b3545950b3857dc3657fb22e4b79b8ed8df5`  
**Local root:** `evaluation/track_a/source_audit/raw/`  
**Computed from:** downloaded JSONL files (not card text alone)  
**Companion JSON:** `search_tome_source_audit.json`

## Global totals

| Metric | Value | Card claim | Match |
|--------|-------|------------|-------|
| Corpus rows | 413 | 413 sections | Yes |
| Train | 4405 | 308+940+591+1473+435+658 | Yes |
| Dev | 1056 | 86+180+152+346+94+198 | Yes |
| Test | **6005** | 437+1214+820+1996+579+959 | **Yes** |
| All rows (corpus+queries) | 11879 | 11879 | Yes |
| Domains / configs | 6 / 12 | 6 / 12 | Yes |
| Source textbooks | 6 | 6 | Yes |

## Per-domain validation

For every domain (`education`, `finance`, `law`, `medicine`, `natural_sciences`, `social_sciences`):

| Check | Result |
|-------|--------|
| Corpus row count vs card | Pass |
| Train/dev/test counts vs card | Pass |
| Corpus schema `{title, content}` only | Pass (observed) |
| Query schema `{query_id, query, gold_doc_title, answer}` | Pass |
| Unique corpus titles within domain | Pass (0 duplicates) |
| Empty title / empty content | 0 / 0 |
| Missing gold labels | 0 |
| Gold titles unresolved against corpus | 0 |
| Duplicate `query_id` within a split file | 0 |
| UTF-8 / replacement-char rows | 0 |
| Train∩Dev / Train∩Test / Dev∩Test query-text leakage | 0 / 0 / 0 |

**Invalid rows removed:** none (none found; none dropped).

## Gold-label integrity

- `gold_doc_title` matches a corpus `title` **exactly** for all query rows in all domains/splits (build-time claim verified on download).  
- Resolution is **domain-local** (title uniqueness claimed/verified within domain only).

## ToC / hierarchy integrity

| Check | Result |
|-------|--------|
| ToC hierarchy fields present | **FAIL / missing** |
| Parent–child edges | **Missing** |
| Leaf ID field | **Missing** |
| Ability to mark non-leaves | **Missing** |
| Paper-faithful constrained leaf set | **Cannot derive** without external structure |

Numbered title prefixes exist in many domains (e.g. finance `1.3.1 The Journal`, medicine `1.2 The Communication Process`). These are **string conventions**, not a stored hierarchy. They were **not** fabricated into a ToC.

## Domain isolation

- Data stored in separate domain directories.  
- Cross-domain identical query-text overlaps: none reported in audit JSON.  
- No shared multi-book inventory inside a domain folder.

## Encoding

All JSONL files decoded as UTF-8 successfully. LICENSE and README present.

## Relationship to paper protocol integrity

This report certifies **internal consistency of the HF release**, not equivalence to paper Table 1.  
Paper-protocol blockers (18 books, complete ToC, leaf protocol, scale) remain outside this file’s “pass” rows — see `search_tome_source_audit.md`.
