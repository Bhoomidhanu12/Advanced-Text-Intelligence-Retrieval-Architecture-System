# 00_DOCUMENTATION_INDEX.md
## Documentation Index — Structure-Aware Agentic Document Intelligence System

| Field | Value |
|-------|-------|
| **Document ID** | DOC-INDEX-000 |
| **Version** | 0.1 |
| **Status** | DRAFT |
| **Created** | 2026-12-16 |
| **Stage** | 1 — Baseline reconciliation |
| **Approval** | Not approved — index only |

---

## 1. Purpose

Canonical map of project documentation: what exists, where it lives, normative role, and planned additions. Prevents duplicate “sources of truth” and silent path drift.

## 2. Normative Document Hierarchy (Proposed — OPEN)

Until stakeholder locks CONF-01/02/07:

| Rank | Document | Normative for |
|------|----------|---------------|
| 1 | `01_PROJECT_VISION.md` (repo root) | Product vision, track boundaries, open research decisions |
| 2 | `docs/02_REQUIREMENTS_SPECIFICATION.md` | Testable FR/NFR/DR IDs (REQ-SPEC-002) |
| 3 | `02_PRD.md` (repo root) | Product behavior / journeys — **must be remapped to Requirements IDs after Gate 4** |
| 4 | Later architecture / eval / API docs | Design after Requirements approval |

**Rule:** Do not treat audit/remediation reports as normative requirements.

## 3. Existing Documents

| Path | ID / Version | Status | Role |
|------|--------------|--------|------|
| `01_PROJECT_VISION.md` | Vision 1.2 | DRAFT / Pending Review | Working vision baseline |
| `01_VISION_AUDIT_REPORT.md` | Audit of Vision 1.1 | Historical | Vision audit (pre-v1.2) |
| `01_VISION_REVISION_REPORT.md` | v1.1→v1.2 | Complete | B1–B4 amendment record |
| `docs/02_REQUIREMENTS_SPECIFICATION.md` | REQ-SPEC-002 v1.1 | DRAFT / Pending Review | Requirements specification |
| `docs/02_REQUIREMENTS_AUDIT_REMEDIATION_REPORT.md` | Remediation | Complete | Req v1.0→v1.1 fixes |
| `02_PRD.md` | PRD 1.0 | DRAFT | Product requirements (ID scheme differs) |
| `docs/00_DOCUMENTATION_INDEX.md` | DOC-INDEX-000 v0.1 | DRAFT | This index |
| `docs/00_PROJECT_STATUS.md` | DOC-STATUS-000 v0.1 | DRAFT | Gate/status board |
| `docs/00_DECISION_REGISTER.md` | DOC-DEC-000 v0.1 | DRAFT | Open/closed decisions |
| `docs/reports/REPOSITORY_AUDIT_REPORT.md` | RPT-REPO-AUDIT-000 | COMPLETE | Stage 0 inventory |
| `docs/reports/BASELINE_RECONCILIATION_REPORT.md` | RPT-BASELINE-001 | DRAFT | Stage 1 reconciliation |

## 4. Planned Documents (Not Created Yet)

Per master documentation plan — create only when Stage 2+ is authorized. Prefer consolidation over empty stubs.

| Planned path | Purpose | Depends on |
|--------------|---------|------------|
| `CLAUDE.md` / `README.md` | Session + contributor entry | Stage 2 auth |
| `docs/03_PRODUCT_REQUIREMENTS_DOCUMENT.md` | Reconciled PRD (or pointer to root) | CONF-02, Gate 4–5 |
| `docs/04_*` Research foundation / STAIR protocol | Track A research | Gate 4 |
| `docs/05_*` Architecture | System design | Gate 4–5 |
| `docs/06_*`–`16_*` | Dataset → release docs | Prior gates |
| `docs/templates/*` | Shared templates | Stage 2 |
| `docs/reports/DOCUMENTATION_COMPLETENESS_REPORT.md` | Completeness audit | Stage 3 |
| `docs/reports/CROSS_DOCUMENT_CONSISTENCY_REPORT.md` | Consistency audit | Stage 3 |
| `docs/reports/FINAL_DOCUMENTATION_AUDIT_REPORT.md` | Final doc audit | Stage 3 |

## 5. Path Policy (Interim)

- **Keep** Vision and supporting vision reports at **repo root** until CONF-01 decided.  
- **Keep** Requirements under `docs/`.  
- **Keep** PRD at root until CONF-02 decided; index both locations.  
- Do **not** duplicate file bodies; use this index for pointers.

## 6. Status Vocabulary

`DRAFT` · `UNDER REVIEW` · `APPROVED` · `APPROVED WITH CONDITIONS` · `REVISION REQUIRED` · `BLOCKED` · `SUPERSEDED` · `COMPLETE` (reports)

**APPROVED requires explicit stakeholder authorization.**

## 7. Open Index Decisions

See `00_DECISION_REGISTER.md`: CONF-01, CONF-02, CONF-07.

## 8. Revision History

| Version | Date | Notes |
|---------|------|-------|
| 0.1 | 2026-12-16 | Stage 1 initial index |

---

*Not approved. Next: stakeholder review of Stage 1 reconciliation.*
