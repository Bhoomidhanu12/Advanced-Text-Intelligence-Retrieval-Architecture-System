# 02_REQUIREMENTS_AUDIT_REMEDIATION_REPORT.md
## Requirements Specification Audit Remediation — v1.0 → v1.1

**Date:** 2026-12-16  
**Artifact:** `docs/02_REQUIREMENTS_SPECIFICATION.md`  
**From → To:** v1.0 → **v1.1**  
**Baseline preserved:** `01_PROJECT_VISION.md` v1.2  
**Not modified:** Vision, Vision Audit, Vision Revision Report, PRD, application code  

**Status:** Remediation complete — **not self-approved**; awaiting explicit stakeholder review.

---

## 1. Summary

Corrected circular dependencies, MoSCoW ambiguity, citation/eval operational rules, page locator semantics, metadata alignment, Conceptual vs generative Track A clarity, reproducibility metadata, local-first external-evaluator handling, and retention/deletion without inventing a retention period. OPEN-UQ-01…17 remain unresolved. Counts corrected to **NFR = 15**, **NFR+DR = 26**.

---

## 2. Mandatory Corrections — Disposition

| # | Correction | Disposition |
|---|------------|-------------|
| 1 | Remove circular dependencies | **Done** — dependency DAG; 0 cycles in validation |
| 2 | Fix FR-PAR-002 / FR-PAR-006 / FR-RET-006 deps | **Done** — see §3 |
| 3 | Split dual MoSCoW requirements | **Done** — see §4 |
| 4 | Operational eval rules for three citation metrics | **Done** — §10.1–10.3 |
| 5 | Separate provenance vs semantic evidence support | **Done** — FR-AGT-006, FR-CIT-007 vs FR-CIT-003 |
| 6 | Claim-to-evidence binding + citation schema | **Done** — FR-CIT-004, §10.4–10.5 |
| 7 | Conceptual mocks vs generative leaf selection | **Done** — FR-STA-015 (+ FR-STA-003 clarification) |
| 8 | physical_page_index vs printed_page_label | **Done** — §1.5, FR-PAR-003, DR-004, FR-CIT-002 |
| 9 | Align FR-ING-006 and DR-008 | **Done** — identical field vocabulary |
| 10 | Strengthen experiment reproducibility metadata | **Done** — NFR-REPRO-001 expanded |
| 11 | External evaluator data under local-first | **Done** — NFR-PRIV-001 expanded; FR-EVL-011 |
| 12 | Retention/deletion without inventing period | **Done** — FR-SEC-010; OOS-017 |
| 13 | NFR=15, NFR+DR=26 | **Done** — validated |

---

## 3. Changed Requirement IDs and Reasons

### 3.1 Dependency fixes (same ID, deps rewritten)

| ID | v1.0 problem | v1.1 fix |
|----|--------------|----------|
| FR-ING-001 | Depended on FR-SEC-001 (cycle) | Depends on DR-001 only |
| FR-ING-002 | Cycle with FR-SEC-002 | Depends on FR-ING-001 |
| FR-ING-005 | Cycle with FR-SEC-003 | Depends on FR-ING-001 |
| FR-ING-006 | Cycle with FR-PAR-006; weak DR align | Depends on DR-008, FR-ING-001; field list = DR-008 |
| FR-PAR-002 | Depended on FR-UI-004 (wrong layer; not structure warning UI) | Depends on FR-PAR-001 only |
| FR-PAR-003 | Cycle with FR-CIT-002 | Depends on FR-PAR-001, DR-004; page index/label split |
| FR-PAR-006 | Cycle with FR-ING-006; depended on FR-CIT-004 | Depends on FR-PAR-002, FR-PAR-003 |
| FR-RET-006 | Cycle with FR-CIT-001 | Depends on FR-RET-001, FR-PAR-003 |
| FR-STA-* / FR-EVL-* / FR-AGT-* / FR-ANS-* / FR-CIT-* / FR-API-* / FR-UI-* / FR-SEC-* / NFR-* | Multiple presentation↔capability cycles | Rewritten to downward-only DAG (§6.0) |

### 3.2 Content clarifications (same ID, requirement text updated)

| ID | Reason |
|----|--------|
| FR-ING-006 | Align metadata vocabulary with DR-008 |
| FR-PAR-003 | Physical page index vs printed page label |
| FR-PAR-005 | Single Must (honest status); OCR guarantee remains OOS-007 |
| FR-STA-002 / FR-STA-003 | Full/Partial generative path explicit; Conceptual excluded from generative claim |
| FR-STA-008 | Full-only Must constrained decoding (Partial moved to FR-STA-016) |
| FR-STA-014 | SFT support without Conceptual mock conflation |
| FR-RET-006 | Emit distinct page locator fields |
| FR-AGT-006 | Redefined as **deterministic provenance** only |
| FR-ANS-002 | Bind to FR-CIT-004 schema |
| FR-CIT-001–003 | Point to operational §10 rules |
| FR-CIT-004 | Full citation schema including `claim_ref` |
| DR-004 | Distinct page locator fields |
| DR-007 | Must honest status only (OCR Won't via OOS) |
| DR-008 | Field list aligned with FR-ING-006 |
| NFR-REPRO-001 | Expanded experiment card fields |
| NFR-PRIV-001 | External evaluator sharing rules folded in (keeps NFR count = 15) |
| NFR-SCALE-001 | Single Must for single-node (distributed remains OOS-005) |
| FR-API-006 | Must document local trust only |
| FR-SEC-007 | Won't RBAC only |

### 3.3 New requirement IDs

| ID | Reason |
|----|--------|
| FR-STA-015 | Conceptual mocks ≠ generative leaf selection |
| FR-STA-016 | Partial constrained-decoding Should (split from dual-priority FR-STA-008) |
| FR-CIT-007 | Deterministic provenance validation result object |
| FR-API-007 | Should: auth gate when exposed beyond localhost |
| FR-EVL-011 | External evaluator payload minimization / no default raw PDF exfil |
| FR-SEC-010 | Operator delete; no mandated retention period |
| OOS-016 | Perfect table/layout guarantee Won't |
| OOS-017 | Mandated automatic retention period Won't |
| AC-016…019 | Page locators, experiment cards, external eval share, delete |

### 3.4 Removed / not carried as dual-priority rows

| Former issue | Replacement |
|--------------|-------------|
| FR-PAR-005 “Must / Won't” | FR-PAR-005 Must + OOS-007 |
| FR-API-006 “Should / Won't” | FR-API-006 Must + FR-API-007 Should + OOS-004 / FR-SEC-007 Won't |
| FR-SEC-007 “Won't / Should” | FR-SEC-007 Won't + FR-API-007 Should |
| NFR-SCALE-001 “Won't / Must” | NFR-SCALE-001 Must + OOS-005 |
| DR-006 “Should / Won't” | DR-006 Should + OOS-016 |
| DR-007 “Won't / Must” | DR-007 Must + OOS-007 |

---

## 4. Preservation Checklist

| Rule | Status |
|------|--------|
| Track A/B/C separation | Preserved |
| Official SearchTome gold | Preserved |
| Full / Partial / Conceptual | Preserved (+ FR-STA-015) |
| Local open-weight judge default | Preserved |
| No-paid-API core app | Preserved |
| PDF-only v1 | Preserved |
| Provisional performance targets | Preserved |
| OPEN-UQ-01…17 unresolved | Preserved (referenced; not closed) |
| No model/library/DB/retry/architecture locks | Preserved |
| Vision / audit / revision / PRD untouched | Confirmed |

---

## 5. Validation Results

| Check | Result |
|-------|--------|
| Unique requirement IDs (`**ID**` fields) | **Pass** — 108 unique; 0 duplicates |
| FR count | **93** |
| NFR count | **15** |
| DR count | **11** |
| NFR+DR | **26** |
| UC / AC / OOS | **17 / 19 / 17** |
| Dependency references resolve | **Pass** — 0 missing |
| Dependency cycles | **Pass** — **0 cycles** |
| Must requirements have acceptance criteria | **Pass** |
| MoSCoW unambiguous (one priority per ID) | **Pass** |
| Summary tables vs actual IDs | **Pass** (priority counts updated to Must 100 / Should 16 / Could 1 / Won't 2 among FR+NFR+DR) |
| Traceability + open-decision mappings | **Pass** — OPEN-UQ-01…17 referenced |
| Track separation | **Pass** |

### Priority distribution (FR + NFR + DR)

| Priority | Count |
|----------|------:|
| Must | 100 |
| Should | 16 |
| Could | 1 |
| Won't | 2 |

### Track distribution (FR primary, approx.)

| Track | Count |
|-------|------:|
| A | 22 |
| B | 20 |
| C | 18 |
| Shared | 33 |

---

## 6. Unresolved Limitations (intentional)

1. OPEN-UQ-01…17 remain open (models, packaging, retries, gold methodology, etc.).  
2. Evidence sufficiency **algorithm** still unspecified (FR-AGT-004 outcome-only).  
3. Exact upload size/page numeric limits unset (`[OPEN-UQ-14]`).  
4. Automatic retention duration unset by design (FR-SEC-010 / OOS-017).  
5. This remediation report does **not** approve the specification.

---

## 7. Non-Blocking Notes

1. Stakeholder should freeze requirement IDs after approving v1.1.  
2. Architecture work must keep FR-RET-007 default until OPEN-UQ-02 decides otherwise.  
3. Existing root `02_PRD.md` (if retained) is **not** updated in this pass and may drift until a future alignment task.

---

## 8. Files Touched

| File | Action |
|------|--------|
| `docs/02_REQUIREMENTS_SPECIFICATION.md` | Updated to **v1.1** |
| `docs/02_REQUIREMENTS_AUDIT_REMEDIATION_REPORT.md` | **Created** (this file) |
| All other project docs | **Not modified** |

---

**STOP.** Await explicit stakeholder review of Requirements Specification v1.1.
