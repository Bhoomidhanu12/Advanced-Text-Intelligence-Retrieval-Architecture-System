# 00_PROJECT_STATUS.md
## Project Status Board

| Field | Value |
|-------|-------|
| **Document ID** | DOC-STATUS-000 |
| **Version** | 0.1 |
| **Status** | DRAFT |
| **Updated** | 2026-12-16 |
| **Stage completed** | Stage 1 — Baseline reconciliation (draft artifacts) |

---

## 1. Project Identity

| Field | Value |
|-------|-------|
| **Name** | Structure-Aware Agentic Document Intelligence System |
| **Subtitle** | Integrating Faithful STAIR Reproduction, Structure-Aware Retrieval, and Agentic Evidence Verification. |
| **Tracks** | A (STAIR research) · B (structure-aware hybrid IR) · C (agentic evidence verification) |
| **Codebase** | Documentation-only — **no application implementation authorized** |

## 2. Working Baselines (Unapproved)

| Artifact | Version | Path | Stakeholder status |
|----------|---------|------|--------------------|
| Vision | 1.2 | `01_PROJECT_VISION.md` | Pending Review — **not APPROVED** |
| Requirements | 1.1 | `docs/02_REQUIREMENTS_SPECIFICATION.md` | Pending Review — **not APPROVED** |
| PRD | 1.0 | `02_PRD.md` | Draft — **stale risk vs Requirements v1.1** |

## 3. Approval Gates

| # | Gate | Status | Evidence |
|---|------|--------|----------|
| 0/1 | Repository audit | **COMPLETE** | `docs/reports/REPOSITORY_AUDIT_REPORT.md` |
| 1b | Baseline reconciliation | **DRAFT COMPLETE** | `docs/reports/BASELINE_RECONCILIATION_REPORT.md` + `docs/00_*` |
| 2 | Vision validation / approval | **BLOCKED** on stakeholder | Vision v1.2 |
| 3 | Requirements validation | Remediation done; **not APPROVED** | Req v1.1 + remediation report |
| 4 | Requirements approval | **BLOCKED** | — |
| 5 | PRD | Draft exists; needs remap after Gate 4 | `02_PRD.md` |
| 6–16 | Research → roadmap docs | **NOT STARTED** | Missing |
| 17 | Application implementation | **PROHIBITED** until authorized | No `src/` |
| 18 | Test / release | **NOT STARTED** | — |

## 4. Track Separation Reminder

| Track | Meaning | May claim “STAIR”? |
|-------|---------|-------------------|
| A | Generative ToC→leaf; SearchTome official gold | Only A, at declared Full/Partial/Conceptual level |
| B | PDF hierarchy + hybrid retrieval + citations | **No** |
| C | Agentic sufficiency / verify / abstain | **No** |

## 5. Integrity Snapshot (Stage 1 re-check)

Requirements v1.1 automated check (2026-12-16):

| Check | Result |
|-------|--------|
| Unique `**ID**` fields | Pass (108) |
| FR / NFR / NFR+DR | 93 / 15 / 26 |
| Dependency cycles | **0** |
| OPEN-UQ-01…17 present | Yes |
| Stale `NFR-PRIV-002` string | **1 residual** in §18.6 (hygiene; see DEC/NB) |

## 6. Hardware Profiles (from Vision — not locked SKUs)

| Profile | Role |
|---------|------|
| CPU-only | Default development / smoke |
| Low-VRAM local | Limited GPU laptop path |
| Free T4-class | Heavier Track A / eval |
| Optional 24GB | Non-mandatory |

**OPEN:** Record named laptop SKU (Core 7 150U / MX570 2GB) in decision register as environment fact (ENV-001) — not yet written into Vision body.

## 7. Blockers

1. Vision not APPROVED.  
2. Requirements not APPROVED.  
3. PRD ↔ Requirements ID drift.  
4. Missing `CLAUDE.md` / `README.md` (ops continuity).  

## 8. Exactly One Recommended Next Action

**Stakeholder: Approve or condition-approve Vision v1.2 and Requirements v1.1 (Gates 2–4), and resolve CONF-01/02/07 in the Decision Register.**

Do not authorize Stage 2 bulk documentation until those gates clear (or are explicitly waived with conditions).

## 9. Revision History

| Version | Date | Notes |
|---------|------|-------|
| 0.1 | 2026-12-16 | Stage 1 status board |

---

*Not approved. No implementation authorization implied.*
