# 01_VISION_AUDIT_REPORT.md
## Strict Approval Audit — `01_PROJECT_VISION.md` Version 1.1

**Audit date:** 2026-12-16  
**Audited artifact:** `01_PROJECT_VISION.md` (v1.1, Technically Reviewed — Pending Stakeholder Acceptance)  
**Primary sources checked:** arXiv:2609.03874v2 (HTML/PDF text); SearchTome public dataset listing (Hugging Face: `meghanadh/SearchTome`)  
**Auditor role:** Senior IR / AI Systems Architecture review  
**Scope:** Documentation accuracy and governance only — no code, no dependency installs, no edits to the vision file  

---

## Verdict

### **APPROVED WITH CONDITIONS**

The v1.1 vision correctly states the original STAIR methodology, separates research reproduction from production architecture, marks performance numbers as provisional, cites paper results as non-project outcomes, and records unresolved decisions instead of inventing them.

It is **not** unconditionally approved: a small set of **blocking conditions** must be resolved (or explicitly accepted as deferred with owners) before downstream PRD/architecture documents treat this vision as frozen.

---

## 1. Executive Audit Summary

| Area | Finding |
|------|---------|
| STAIR methodology vs arXiv:2609.03874 | **Pass** — four pillars match the paper; hybrid/RRF/agent stacks correctly excluded from STAIR |
| Paper result attribution | **Pass** — Table 4 averages cited as paper-only; anti-claim rule present |
| Category A / B / C separation | **Pass with branding risk** — body text is clear; product title still says “STAIR-Powered” for the whole system |
| Evaluation track assignment | **Pass with caveats** — SearchTome→A is correct; B “optional SearchTome” needs a non-apples-to-apples protocol warning |
| Provisional targets + baseline-first | **Pass** — numeric SLAs from v1.0 removed; TBD + provisional labeling consistent |
| Hardware profiles | **Pass** — CPU-only, low-VRAM, free T4-class, optional 24 GB all present |
| Citation / security / retries / PDF scope | **Pass with gaps** — required topics present; some limits still TBD (acceptable if tracked) |
| §13 / §14 / §16 | **Pass with missing items** — change log accurate; a few critical decisions still absent from §13 |
| Fabricated findings / invented paper claims | **None found** |

---

## 2. Claim Verification Against Research Sources

### 2.1 STAIR methodology (arXiv:2609.03874v2)

| Vision claim | Paper support | Audit result |
|--------------|---------------|--------------|
| Full \(\mathrm{ToC}_D\) provided with query as model input | §4.2: input = prompt + \((q, \mathrm{ToC}_D)\); Table 2 sample | **Supported** |
| Generative leaf-section selection (not dense ANN over chunks) | §4.1–4.2; conclusion: generate most probable leaf header | **Supported** |
| Supervised fine-tuning on SearchTome train split | §4.2, §5.2 | **Supported** |
| Base model Mistral-7B-Instruct-v0.2 + LoRA (\(r=16\), \(\alpha=32\)) | §5.2 | **Supported** (stated as paper setup, not forced prod default) |
| Max input ~14k tokens for STAIR | §5.2 | **Supported** |
| Constrained decoding to valid leaf titles at inference | Fig. 2 Stage 3; §4.2 pipeline | **Supported** |
| Retrieval unit = ToC leaf title | §4.1 goal statement | **Supported** |
| SearchTome = 18 books, 6 domains | §3, Table 1 | **Supported** |
| Metrics R@1, R@3, nDCG@3 via BEIR | §5 | **Supported** |
| Paper averages Mistral 13.8 / BM25 59.5 / DPR 68.7 / DSI 76.9 / STAIR 82.6 R@1 (and R@3 / nDCG@3 as tabled) | Table 4 | **Supported** (numbers match) |
| ~0.05% non-leaf predictions for STAIR | §6.2 error analysis; abstract “&lt; 0.05%” hallucination framing | **Supported** (vision correctly scopes as non-leaf / invalid-ID style hallucination) |
| STAIR ≠ hybrid BM25+dense+RRF; ≠ agentic verifier | Paper describes generative ToC IR; future work mentions agentic multi-hop as aspiration (§7) | **Supported** |
| Leaf = ToC entries with no children | Operational meaning in prose/examples | **Supported in substance** — see Note A |

**Note A (non-blocking documentation nuance):** The paper’s formal set notation for \(LN_D\) in §4.1 appears internally inconsistent with the standard definition of a leaf (typesetting/logic issue in the paper). The vision wisely uses the operational definition consistent with training examples and evaluation. It does **not** copy the broken formula. No correction to the vision is required for approval; optional clarification can cite “operational leaf = deepest ToC titles used as retrieval IDs.”

**Note B:** Vision omits Table 4’s Haiku baseline. Acceptable selective citation; not an accuracy defect.

### 2.2 SearchTome assignment

| Claim | Audit result |
|-------|--------------|
| SearchTome is primary benchmark for ToC leaf retrieval (Category A) | **Correct** |
| SearchTome gold is section/leaf title, not page span | **Correct** (vision states this under page localization) |
| Custom long-document PDF corpus for B section/page metrics | **Appropriate** (paper does not provide page-level gold for citation UX) |
| Multi-hop / compositional stream for Category C | **Appropriate as project eval**, with §13 correctly flagging HotpotQA/2Wiki applicability risk |
| §4.1 B may use “optional SearchTome comparisons where applicable” | **Conditional risk** — without an explicit adapted protocol (e.g., map hybrid hits → leaf IDs), this invites invalid A/B metric blending |

### 2.3 Unsupported or overstretched claims

| Item | Severity | Comment |
|------|----------|---------|
| Product title / H1: “STAIR-Powered Agentic RAG System” | **Blocking condition** | Body text carefully forbids equating B/C with STAIR; the title re-conflates them for every downstream reader |
| “Match or approach paper STAIR” as Track A provisional target | **Condition** | Directionally fine, but without a defined reproduction acceptance bar (subset of books, allowed HW deviations, Δ vs paper), “faithful” is unenforceable |
| “Production-ready” in vision statement | **Non-blocking** | Aspirational vision language; OK if PRD inherits provisional metrics and constraints |
| Implied feasibility of paper-like 14k-context 7B LoRA SFT on free T4-class | **Condition** | Documented as primary A path + Assumption 9, but success criteria still speak as if full faithful A is a v1 gate without a scoped fallback definition |

No fabricated benchmark results or invented paper findings were found.

---

## 3. Category A / B / C Distinction

### 3.1 Definitions — Pass

| Category | Vision definition quality | Components correctly owned |
|----------|---------------------------|----------------------------|
| **A** | Faithful generative ToC→leaf SFT + constrained decode + SearchTome | Yes |
| **B** | STAIR-inspired hybrid structure-aware IR for uploaded PDFs without per-book STAIR SFT | Yes — BM25, dense, RRF, rerank, hierarchy |
| **C** | Novel agentic evidence verification | Yes — decompose, assess, retry, insufficient evidence |

§7.1 diagram correctly states A ≠ B+C. §1 explicitly lists what the paper does **not** contain.

### 3.2 Contamination risks

1. **Naming:** “STAIR-Powered …” on the whole product (see blocking conditions).
2. **§11 ablation row “A vs B retrieval”:** Valid research comparison only if protocols state different system outputs (leaf title vs passage/section) and scoring adapters. Currently underspecified — non-blocking for vision, mandatory for `09_EVALUATION_PLAN.md`.
3. **§5.1 Category A in-scope “PDF … parsing … to reproduce SearchTome-style leaf labels”:** Risk of re-extracting ToC and drifting from official SearchTome gold. Evaluation fairness requires official split/gold for reported A scores (Assumption 1 helps but §13 lacks an explicit decision).

---

## 4. Evaluation Tracks

| Stream | Assigned track | Correct? | Notes |
|--------|----------------|----------|-------|
| SearchTome R@1/R@3/nDCG@3 | A | **Yes** | Primary ToC leaf benchmark |
| Invalid / non-leaf ID rate | A | **Yes** | Aligns with paper error analysis |
| Custom long-doc Recall@K / NDCG / MRR | B | **Yes** | |
| Section & page citation on custom gold | B/C | **Yes** | Page metrics correctly excluded from SearchTome gold |
| Multi-hop / compositional | C | **Yes** | Benchmark choice unresolved (good) |
| RAGAS faithfulness / relevancy | C | **Yes** | Judge hosting tension — see conditions |
| Ablations across streams | All | **Yes** | Needs stricter protocol later |

---

## 5. Success Targets — Provisional Policy

| Check | Result |
|-------|--------|
| v1.0 hard gates (Recall@10≥0.85, +15% NDCG, faithfulness≥0.90, citation≥0.95, P95&lt;5s) removed as commitments | **Pass** (CL-14) |
| Explicit “provisional” / TBD labeling on numeric targets | **Pass** |
| Baseline-first rule before locking targets | **Pass** |
| Paper Table 4 not claimed as project results | **Pass** |
| §12 success criteria qualitative per category | **Pass**, but A acceptance bar still vague (condition) |

**Minor inconsistency (non-blocking):** Track A still phrases an interim goal as “beat project’s own DSI/BM25/DPR baselines” and “match or approach paper STAIR.” Both are provisional, but “match paper” can be misread as a soft commitment. Prefer “report Δ vs paper; do not gate v1 solely on matching 82.6% R@1.”

---

## 6. Hardware Profiles

| Required profile | Present in §9? | Adequacy |
|------------------|----------------|----------|
| CPU-only development | Yes | Adequate; correctly excludes full 7B SFT |
| Low-VRAM local (≤8 GB class example) | Yes | Adequate |
| Free T4-class GPU | Yes | Adequate as experiment path; feasibility for full paper setup unverified (Assumption 9) |
| Optional 24 GB production GPU | Yes | Correctly non-mandatory |

No regression to a single mandatory 24 GB developer baseline. **Pass.**

---

## 7. Citations, Security, Retries, PDF Scope

### 7.1 Citation metrics — Pass

Three separate metrics defined:

1. Section identification accuracy  
2. Page localization accuracy  
3. Evidence support accuracy  

SearchTome correctly limited to section/leaf identity. Page and evidence-support depend on custom labels (§13/§14).

**Minor redundancy:** Evidence support appears in both Track C and citation tables. Harmless if later docs treat them as one metric with one protocol.

### 7.2 Agent retries — Pass with TBD

Hard cap required; default proposal 2 retries (3 cycles); exact number TBD; exhaustion → `insufficient_evidence`. Acceptable for vision-level constraint.

### 7.3 Upload security — Pass with TBD

PDF-only, size/page limits, MIME/magic validation, parse isolation, encrypted/corrupt rejection, unguessable storage IDs. Malware scanning TBD — appropriately unresolved.

### 7.4 Prompt injection — Pass (high-level)

Untrusted doc/query, channel separation, server-side citation enforcement. Adequacy called out in Assumption 12 — correct honesty.

### 7.5 PDF ingestion scope — Pass

§5.3 resolves prior contradiction: production v1 = PDF only; non-PDF deferred; A may use SearchTome artifacts. Aligns with §10.2 and §10.3 (B degrade on ToC failure; A does not silently fake STAIR).

### 7.6 Model / local execution — Pass with tension

Resource caps, OOM fail-closed, no silent ungrounded fallback, no paid API requirement for core B/C demo — good. Tension with RAGAS-as-judge and possible local generator LLM still needs an explicit decision (below).

---

## 8. Inspection of §13, §14, §16

### 8.1 §13 Unresolved Decisions — mostly complete

Present and appropriate items include: A/B codepath split; whether B calls generative STAIR leaf selector; A model under T4; constrained decoding mechanism; embedding/reranker; BM25 mechanism; gold construction; multi-hop benchmark; retry/timeouts; upload limits; dynamic ToC induction.

**Missing from §13 (should be added in a vision patch or immediately captured in `13_RISKS_AND_DECISIONS.md` before PRD freeze):**

| Missing decision | Why it matters |
|------------------|----------------|
| **Category A acceptance bar** | Book count / domain subset; whether proxy smaller models count as “engineering validation” vs “faithful reproduction”; whether matching paper R@1 is required |
| **Official SearchTome gold vs re-parsed ToC for reported A metrics** | Prevents unfair or drifted reproduction claims |
| **Clean-room reimplementation vs use of public STAIR code** | License, fidelity, and engineering effort |
| **RAGAS / LLM-judge hosting** | Local judge model vs eval-only API exception vs alternative metrics — conflicts with “no paid external LLM APIs” for core path if left implicit |
| **Minimum B/C local generator model** | “No paid APIs” still needs a chosen local answer model class per hardware profile |

### 8.2 §14 Assumptions — Pass

Assumptions 1–12 are research-verification appropriate. Especially strong: HF↔paper protocol match; reproducibility of 82.6%; B/C gains unverified until measured; T4 sufficiency; page extraction reliability; injection mitigations.

**Gap:** No explicit assumption that free-tier T4 quotas/time limits allow multi-epoch LoRA on even one large SearchTome book (related to #9 but more operational).

### 8.3 §16 Change Log — Pass

CL-01–CL-16 accurately describe the v1.0→v1.1 corrections (STAIR method, A/B/C, provisional metrics, SearchTome, hardware, PDF scope, constraints, no fabricated results). No contradictory changelog entries found.

---

## 9. Contradictions, Unsupported Claims, Implementation Risks

### 9.1 Contradictions / tensions

| ID | Issue | Type |
|----|-------|------|
| X1 | Title “STAIR-Powered …” vs §1/§7 “B+C are not STAIR” | **Contradiction (branding)** |
| X2 | “Faithful STAIR reproduction” success (§12) vs hardware reality (14k / 7B / LoRA likely not on CPU/low-VRAM; T4 uncertain) without scoped A definition | **Tension** |
| X3 | Core path “no paid external LLM APIs” (§10.6) vs RAGAS-style LLM judges and possible need for a capable local generator for B/C answers | **Tension** |
| X4 | §4.1 optional SearchTome comparisons for B vs §11 SearchTome primarily for A | **Soft tension** (resolvable by protocol) |

### 9.2 Implementation risks (documentation-visible)

1. **Category A cost/complexity** dominates schedule if “faithful” means full 18-book SearchTome at paper hyperparameters.  
2. **Constrained decoding** mechanism unspecified — high integration risk with chosen runtime.  
3. **Enterprise PDF ToC quality** may force B into flat mode often — structure-aware gains evaporate (Assumption 2).  
4. **Custom gold for page + evidence-support** is expensive; without it, citation UX claims cannot be validated.  
5. **Multi-hop public QA sets** may not transfer to PDF-section retrieval (already flagged).  
6. **Dual codebase (A vs B+C)** vs single binary — unresolved, affects API/UI design early.

---

## 10. Blocking Issues

These must be addressed (vision patch **or** explicit stakeholder acceptance recorded in the risk register) before treating v1.1 as frozen input to PRD/architecture:

1. **B1 — Product naming / claim hygiene**  
   Resolve the “STAIR-Powered Agentic RAG” title so downstream docs cannot market Category B/C as STAIR. Options: rename, or add a mandatory subtitle/disclaimer that only Category A is STAIR reproduction.

2. **B2 — Category A acceptance definition**  
   Define what counts as successful Category A for this project: e.g., official SearchTome gold only; minimum book/domain subset; allowed deviations (quantization, shorter context, proxy model = “validation” not “faithful”); whether paper R@1 parity is a goal or a reference only.

3. **B3 — Eval judge / local-LLM policy vs no-paid-API rule**  
   Explicitly decide how faithfulness/relevancy are measured without violating §10.6 (local judge model, heuristic metrics, or documented eval-only API exception). Silence here will force silent architectural decisions later.

4. **B4 — Reported A metrics source-of-truth**  
   Decide that published Category A numbers must use official SearchTome labels/splits (not re-extracted ToC), unless a documented re-parse parity study is completed.

---

## 11. Non-Blocking Recommendations

1. Soften Track A wording from “match or approach paper STAIR” to “report absolute metrics and Δ vs paper; gate on beating project baselines + runnable protocol.”  
2. Add to §13: clean-room vs upstream STAIR code; local answer-model class per hardware profile.  
3. In evaluation summary, state that B-on-SearchTome comparisons require an adapter protocol (content→leaf ID) and must not be labeled as STAIR scores.  
4. Deduplicate “evidence support accuracy” into one canonical metric ID for later eval plan.  
5. Optionally note paper §4.1 leaf-formula ambiguity; keep operational definition.  
6. Optionally include Haiku in the paper-results table for completeness.  
7. Change document Status from “Technically Reviewed” to “Pending Audit Acceptance” until conditions clear (meta).  
8. Clarify §5.1 A PDF parsing as optional tooling for new corpora, not required for SearchTome scoring.  
9. Add operational assumption about free-tier GPU time quotas for A experiments.  
10. When writing `09_EVALUATION_PLAN.md`, forbid blended scorecards that average A leaf-R@1 with C RAGAS into one “system quality” number.

---

## 12. Audit Checklist (Requirements Trace)

| # | Requirement | Result |
|---|-------------|--------|
| 1 | Verify major claims against cited research | **Pass** (with branding/feasibility conditions) |
| 2 | Verify STAIR methodology vs arXiv:2609.03874 | **Pass** |
| 3 | Check A / B / C distinction | **Pass** (naming risk) |
| 4 | SearchTome & other datasets on correct tracks | **Pass** (B optional SearchTome caveat) |
| 5 | Success targets provisional + baseline-first | **Pass** |
| 6 | Hardware profiles (CPU / low-VRAM / T4 / optional 24GB) | **Pass** |
| 7 | Citations, security, retries, injection, PDF scope | **Pass** (TBDs appropriately open) |
| 8 | Inspect §13, §14, §16 | **Pass** (missing decisions listed) |
| 9 | Contradictions, unsupported claims, risks | **Documented** — no fabricated results |

---

## 13. Final Verdict Statement

**APPROVED WITH CONDITIONS.**

`01_PROJECT_VISION.md` v1.1 is scientifically aligned with STAIR (arXiv:2609.03874), correctly separates reproduction from production, and does not fabricate results. Proceeding to other project documents is **allowed only after** the stakeholder accepts or resolves blocking issues **B1–B4** (via a small vision amendment **or** written waivers in the risk register).

**STOP.** Awaiting your approval and direction on B1–B4 before any further documentation.

---

## 14. Auditor Actions / Non-Actions

| Action | Status |
|--------|--------|
| Modify `01_PROJECT_VISION.md` | **Not done** (per restrictions) |
| Create other project docs (02–13, README, etc.) | **Not done** |
| Application code / dependency installs | **Not done** |
| Silent architectural decisions | **Not done** — gaps filed as conditions/recommendations |

---

*Audit report version: 1.0 | Artifact under audit: 01_PROJECT_VISION.md v1.1*
