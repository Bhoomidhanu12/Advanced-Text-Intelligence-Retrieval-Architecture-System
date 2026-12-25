# 00_DECISION_REGISTER.md
## Decision Register

| Field | Value |
|-------|-------|
| **Document ID** | DOC-DEC-000 |
| **Version** | 0.1 |
| **Status** | DRAFT |
| **Updated** | 2026-12-16 |
| **Rule** | Do not close OPEN items without explicit stakeholder decision |

---

## 1. Purpose

Single register for closed decisions, open decisions, conflicts, and environment facts. Future sessions must read this before changing architecture or claims.

## 2. Status Codes

`OPEN` · `PROPOSED` · `DECIDED` · `SUPERSEDED` · `DEFERRED`

## 3. Decided (from Vision v1.2 — still pending overall Vision approval)

These are **content decisions already written into Vision v1.2**, but the Vision document itself is not stakeholder-APPROVED yet.

| ID | Decision | Source | Notes |
|----|----------|--------|-------|
| DEC-B1 | Product title/subtitle; only Track A is STAIR | Vision CL-17 | Naming rule |
| DEC-B2 | Full / Partial / Conceptual reproduction levels | Vision §3.5 | Claim ladder |
| DEC-B3 | No paid API for core app; local judge default; API judges optional/separate | Vision §10.6–10.7 | |
| DEC-B4 | Official SearchTome gold primary; re-parse diagnostic only | Vision §3.6 | |
| DEC-PDF | v1 production ingest PDF-only | Vision §5.3 | |
| DEC-METRICS | Performance targets provisional until baselines | Vision §4.2 | |
| DEC-HW | Profiles: CPU / low-VRAM / T4 / optional 24GB (24GB not mandatory) | Vision §9 | |

## 4. Open — Research / Architecture (OPEN-UQ-01…17)

Carried from Vision §13 / Requirements §18.4. **Not resolved in Stage 1.**

| ID | Question | Blocks | Options (non-binding) |
|----|----------|--------|------------------------|
| OPEN-UQ-01 | Single binary vs separate A vs B/C codepaths | Packaging, API layout | Separate packages / monorepo modules / single service |
| OPEN-UQ-02 | Does production B call STAIR-style generative leaf selector? | B architecture | Default today: **No** (FR-RET-007) until decided |
| OPEN-UQ-03 | Near-term Track A delivery level | A MVP depth | Full / Partial / Conceptual |
| OPEN-UQ-04 | A base model under T4/low-VRAM | A training | TO_VERIFY compatibility |
| OPEN-UQ-05 | Constrained decoding mechanism | A Level 1/2 | FSM / trie / logit mask / library — UNKNOWN |
| OPEN-UQ-06 | Embedding model | B quality/VRAM | OPEN |
| OPEN-UQ-07 | Cross-encoder reranker | B optional path | OPEN |
| OPEN-UQ-08 | BM25 standalone vs native sparse | B indexing | OPEN |
| OPEN-UQ-09 | Local answer model class per profile | C generation | OPEN |
| OPEN-UQ-10 | Local judge model class/version | Default eval | OPEN |
| OPEN-UQ-11 | Custom gold methodology (page/evidence) | B/C citation eval | OPEN |
| OPEN-UQ-12 | Multi-hop benchmark selection | C eval | HotpotQA / 2Wiki / custom / none |
| OPEN-UQ-13 | Exact retry count + stage timeouts | C runtime | Vision proposal exists; **not locked** |
| OPEN-UQ-14 | Upload size/page limits; malware scan policy | Security hardening | OPEN |
| OPEN-UQ-15 | Dynamic ToC induction in any v1 milestone? | B scope | In / out / deferred |
| OPEN-UQ-16 | Clean-room A vs public STAIR/reference code | A engineering | OPEN + license TO_VERIFY |
| OPEN-UQ-17 | B-on-SearchTome adapter design | Optional eval | OPEN |

## 5. Open — Documentation / Process Conflicts (Stage 0–1)

| ID | Conflict | Recommendation (PROPOSED only) | Status |
|----|----------|--------------------------------|--------|
| CONF-01 | Vision at repo root vs `docs/01_*.md` | Keep root Vision; index from `docs/00_*`; avoid duplicate bodies | OPEN |
| CONF-02 | PRD `02_PRD.md` root vs `docs/03_PRODUCT_REQUIREMENTS_DOCUMENT.md` | After Gate 4, revise PRD in place **or** migrate to docs/03 with root stub pointer | OPEN |
| CONF-03 | PRD IDs (FR-A/B/C) ≠ Requirements IDs (FR-STA/RET/…) | Requirements Spec is FR-normative after Gate 4; PRD remaps | OPEN |
| CONF-04 | PRD v1.0 predates Requirements v1.1 | Revise PRD only after Requirements approval | OPEN |
| CONF-05 | Vision audit file audits v1.1 not v1.2 | Accept revision report as bridge **or** request fresh Vision v1.2 audit | OPEN |
| CONF-06 | Master prompt laptop SKU not in Vision body | Add ENV-001 fact to register; optional Vision appendix later | OPEN |
| CONF-07 | Which doc owns normative FR IDs? | **PROPOSED:** Requirements Spec after Gate 4 | OPEN |

## 6. Environment Facts (not architecture locks)

| ID | Fact | Status |
|----|------|--------|
| ENV-001 | Intended primary laptop: Intel Core 7 150U; NVIDIA MX570 A **2 GB** VRAM; Intel iGPU; plus free Colab/Kaggle T4-class (~15–16 GB) | RECORDED from master prompt — **not** copied into Vision yet |
| ENV-002 | Optional 24 GB workstation exists as non-mandatory profile | Aligns with Vision DEC-HW |

## 7. Hygiene Items (Non-blocking)

| ID | Issue | Proposed fix | Status |
|----|-------|--------------|--------|
| HYG-001 | Requirements §18.6 still mentions `NFR-PRIV-002` (merged into NFR-PRIV-001) | One-line text fix + patch note when Requirements next edited | OPEN (not fixed in Stage 1 — originals preserved) |

## 8. Explicitly Not Decided Here

- Model/library/version pins  
- Retry numeric defaults (beyond “must be finite”)  
- Dataset download/licensing confirmation beyond TO_VERIFY  
- Any APPROVED stamp on Vision / Requirements / PRD  

## 9. Revision History

| Version | Date | Notes |
|---------|------|-------|
| 0.1 | 2026-12-16 | Stage 1 initial register |

---

*Not approved. Stakeholder decisions required to close OPEN/CONF items.*
