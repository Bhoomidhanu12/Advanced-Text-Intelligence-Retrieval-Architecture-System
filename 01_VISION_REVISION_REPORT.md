# 01_VISION_REVISION_REPORT.md
## Vision Amendment Report — v1.1 → v1.2

**Date:** 2026-12-16  
**Input:** Stakeholder decisions on audit blocking issues B1–B4  
**Prior audit:** `01_VISION_AUDIT_REPORT.md` (APPROVED WITH CONDITIONS)  
**Output artifact:** `01_PROJECT_VISION.md` **v1.2**  

---

## 1. Summary

Applied all four blocking-issue decisions (B1–B4), incorporated selected non-blocking audit recommendations that improve clarity or prevent technical ambiguity, bumped the document to **v1.2**, and updated the change log. No architectural choices beyond the mandated decisions were locked. Category A remains a research track with an explicit Full / Partial / Conceptual claim ladder.

**Final status of vision doc:** Pending Stakeholder Review (Audit Conditions B1–B4 Applied).

---

## 2. Blocking Issues — Changes and Reasons

### B1 — Rename the project

| Item | Detail |
|------|--------|
| **Change** | Replaced title `STAIR-Powered Agentic Retrieval-Augmented Generation System` with `Structure-Aware Agentic Document Intelligence System`. Added mandated subtitle. Added a naming rule callout that only Category A is STAIR reproduction. |
| **Where** | Document H1, subtitle, naming rule (header), §2 vision wording, §7/§12 governance references, CL-17 |
| **Reason** | Prevent implying that B/C (or the whole product) implement original STAIR. |
| **Not done** | No rename of Category A methodology content; STAIR remains correctly named as the research method. |

### B2 — Category A reproduction levels

| Item | Detail |
|------|--------|
| **Change** | Added §3.5 defining **Full**, **Partial**, and **Conceptual** levels with requirements, permitted claims, and forbidden claims. Added governance rules: no paper parity without matching dataset/protocol/model/eval; disclose HW/dataset deviations; Partial ≠ Full; preserve A even if Full infeasible. Softened Track A targets (§4.2) to gate on project baselines and treat paper Δ as reference unless Level 1. |
| **Where** | §3.5, §4.1–4.2, §7 table, §7.1 diagram, §12 criterion 1, CL-18–CL-19 |
| **Reason** | Make “faithful reproduction” enforceable and prevent overclaim under hardware limits. |
| **Not done** | Did **not** lock the near-term delivery level (left in §13 as unresolved). |

### B3 — No-paid-API / judge policy

| Item | Detail |
|------|--------|
| **Change** | Kept core-app no-paid-API rule (§10.6). Added §10.7: default local open-weight judge; human eval allowed; external API judges optional and separately reported; experiment cards required; explicit statement that RAGAS does not inherently require paid APIs. Updated Track C and §8 evaluation rows accordingly. |
| **Where** | §8, §4.2 Track C, §10.6–10.7, §11 generation stream, CL-20 |
| **Reason** | Resolve tension between evaluation and local-first policy without forcing paid APIs or inventing a judge model ID. |
| **Not done** | Did **not** select a concrete judge or answer model (left in §13). |

### B4 — SearchTome ground-truth policy

| Item | Detail |
|------|--------|
| **Change** | Added §3.6: official SearchTome gold is primary; no replacement by re-parsed ToC; separate mapping/adapter layer; re-parse = diagnostic only; document access/licensing/format/mapping limits; block “official” scores if gold inaccessible. Clarified A PDF tooling is optional for SearchTome scoring. |
| **Where** | §3.6, §5.1 Category A bullets, §5.3, §10.3, §11, Assumptions 1/14, CL-21–CL-22 |
| **Reason** | Prevent drifted or unfair Category A claims. |
| **Not done** | Did **not** design the concrete adapter schema (left in §13). |

---

## 3. Non-Blocking Recommendations (§11 of Audit) — Disposition

| Audit §11 Rec | Disposition | Action in v1.2 |
|---------------|-------------|----------------|
| 1 Soften “match paper STAIR” | **Incorporated** | §4.2 Track A + CL-19 |
| 2 Add clean-room vs upstream code; local answer-model class | **Incorporated as unresolved** | §13 open items (no silent commit) |
| 3 B-on-SearchTome adapter protocol; not labeled STAIR | **Incorporated** | §11 cross-track rules + §13 adapter design still open |
| 4 Deduplicate evidence support metric | **Incorporated** | Canonical ID `evidence_support_accuracy` |
| 5 Note paper leaf-formula ambiguity | **Incorporated** | §3.1 note |
| 6 Include Haiku in paper table | **Incorporated** | §3.4 table row |
| 7 Status wording | **Incorporated** | Pending Stakeholder Review |
| 8 Clarify A PDF parsing vs SearchTome scoring | **Incorporated** | §3.6 / §5.1 |
| 9 Free-tier GPU quota assumption | **Incorporated** | Assumption 13 |
| 10 Forbid blended A+C scorecards | **Incorporated** | §11 cross-track rules (eval plan still not created) |

---

## 4. Preserved (Unchanged in Substance)

- Verified STAIR four pillars and “what STAIR is not”
- Category A / B / C research distinction and reproduction ≠ production architecture
- Provisional targets + baseline-first rule
- Hardware profiles: CPU-only, low-VRAM, free T4-class, optional 24 GB
- Security, retry, PDF parse failure, prompt-injection, resource limits
- PDF-only v1 production ingestion scope
- Directional (non-pinned) technology stack
- Document relationship map (files not created)

---

## 5. Updated Unresolved-Decision List (v1.2)

### Resolved in v1.2

1. Product naming / STAIR claim hygiene (B1)  
2. Category A Full / Partial / Conceptual claim ladder (B2)  
3. Core no-paid-API + local default judge + optional API judges (B3)  
4. Official SearchTome gold primary; re-parse diagnostic-only (B4)  

### Still open (must not be silently decided downstream)

1. Single service binary vs separate A vs B/C codepaths  
2. Whether production B invokes a STAIR-style generative leaf selector  
3. Near-term Category A delivery level (Full vs Partial vs Conceptual)  
4. Category A base model under T4/low-VRAM for Level 1 vs Level 2 proxy  
5. Constrained decoding implementation mechanism  
6. Embedding model and cross-encoder selection  
7. BM25 standalone vs native sparse vectors  
8. Local open-weight **answer** model class per hardware profile  
9. Local open-weight **judge** model class/version  
10. Custom gold methodology for page + evidence-support labels  
11. Multi-hop benchmark selection and PDF-section applicability  
12. Exact default agent retry count and per-stage timeouts  
13. Upload size/page limits and malware-scanning requirement  
14. Dynamic ToC induction in-scope for any v1 milestone?  
15. Clean-room A reimplementation vs public STAIR/reference code  
16. Concrete B-on-SearchTome adapter design (if probes pursued)  

---

## 6. Assumptions Added/Updated

| ID | Change |
|----|--------|
| 1 | Strengthened toward official/legal accessibility + §3.6 reporting |
| 3 | Scoped reproducibility claim to when Level 1 conditions hold |
| 4 | Scoped to Level 1/2 runs that implement constrained decoding |
| 7 | Reframed around **local** open-weight judge vs human tie-break |
| 9 | Clarified as GPU *capability* (separate from quotas) |
| **13 (new)** | Free-tier T4 quota/session/queue may force Partial/Conceptual |
| **14 (new)** | Official gold ↔ local mapping can be deterministic/auditable |

---

## 7. File Modification Confirmation

| File | Modified? |
|------|-----------|
| `01_PROJECT_VISION.md` | **Yes** — revised to **v1.2** |
| `01_VISION_REVISION_REPORT.md` | **Yes** — created (this file) |
| `01_VISION_AUDIT_REPORT.md` | **No** |
| Any other project document (`02_*` … `13_*`, README, CLAUDE.md, etc.) | **No** (none created or edited) |
| Application code / dependencies | **No** |

---

## 8. Stop

Deliverables complete. Awaiting explicit stakeholder review and approval of `01_PROJECT_VISION.md` v1.2 before any further documentation or implementation work.

---

*Revision report version: 1.0 | Vision version covered: 1.2*
