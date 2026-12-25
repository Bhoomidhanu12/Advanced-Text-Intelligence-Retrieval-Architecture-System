# 01_PROJECT_VISION.md
## Structure-Aware Agentic Document Intelligence System

**Subtitle:** Integrating Faithful STAIR Reproduction, Structure-Aware Retrieval, and Agentic Evidence Verification.

**Document Version:** 1.2  
**Status:** Pending Stakeholder Review (Audit Conditions B1–B4 Applied)  
**Primary Research Reference:** Kumar et al., *STAIR (STructure Aware Information Retriever)*, [arXiv:2609.03874](https://arxiv.org/abs/2609.03874)  
**Primary Benchmark Reference:** SearchTome ([Hugging Face](https://huggingface.co/datasets/meghanadh/SearchTome))

> **Naming rule:** Only **Category A** implements or reproduces original STAIR. Categories **B** and **C** are structure-aware / agentic project tracks inspired by, but **not** equivalent to, the STAIR paper system. The project title must not be read as “the entire product is STAIR.”

---

## 1. Executive Summary

This project builds a document intelligence platform that retrieves, verifies, and synthesizes answers from long, structured documents with section- and page-level citations, using locally executable open-source components.

The platform has **two deliberately separated layers**:

1. **Research layer (Category A)** — STAIR-oriented generative ToC-conditioned leaf-section retrieval, pursued at an explicitly declared **reproduction level** (Full / Partial / Conceptual; see §3.5). Evaluated primarily on SearchTome using official gold labels.
2. **Production layer (Categories B + C)** — a structure-aware hybrid retrieval stack plus an agentic evidence-verification workflow designed for practical document QA. This layer is **STAIR-inspired**, not identical to the paper system.

The original STAIR paper does **not** describe hybrid BM25+dense retrieval, RRF, cross-encoder reranking, or agentic multi-step verification. Those belong to Categories B and C and must be evaluated separately from Category A reproduction metrics.

---

## 2. Vision Statement

> **Build a production-ready, research-backed document intelligence platform that retrieves, verifies, and synthesizes information from structured documents with page-level and section-level citation accuracy, using locally executable open-source components — while pursuing STAIR as an independent Category A research track at a declared reproduction level, and keeping production architecture deviations explicitly documented.**

---

## 3. Verified STAIR Methodology (Category A Ground Truth)

The following description is derived from arXiv:2609.03874 (v2). Project documents must treat this as the definition of “original STAIR methodology,” not as a synonym for generic ToC filtering or hierarchical chunking.

### 3.1 Problem Formulation

Given a long document \(D\) and its Table of Contents \(\mathrm{ToC}_D = \{T_1, \ldots, T_n\}\), STAIR retrieves the **leaf section title** \(T_l \in LN_D\) whose content can answer query \(q\).

**Operational leaf definition (used by this project):** leaf nodes are the deepest ToC entries used as retrieval identifiers (titles with no child sections in the hierarchy).  
**Note:** The formal set notation for \(LN_D\) in paper §4.1 appears internally inconsistent with this operational meaning; training examples and evaluation use leaf titles as retrieval IDs. This project follows the operational definition and does not treat the ambiguous formal formula as authoritative.

### 3.2 Core Method (Four Pillars)

| Pillar | Paper Behavior |
|--------|----------------|
| **Complete ToC as model input** | At train and inference time, the model receives `prompt + (q, ToC_D)`. The full ToC is part of the input, not merely an offline index filter. |
| **Query-conditioned generative leaf-section selection** | The model **generates** the leaf section title that answers \(q\) (model-based / DSI-style indexing with ToC augmentation). Retrieval unit = ToC leaf title. |
| **Supervised fine-tuning** | Train/dev/test queries from SearchTome are used for SFT (paper uses Mistral-7B-Instruct-v0.2 with LoRA). Training teaches both corpus knowledge ingestion (map content → section titles) and the task of selecting from ToC. |
| **Constrained decoding** | At inference, generation is restricted so outputs are valid ToC leaf nodes (reduces invalid / non-leaf identifiers; paper reports ~0.05% non-leaf predictions under their full STAIR setup). |

### 3.3 What STAIR Is Not

STAIR is **not**:

- Flat chunking with ToC used only as a pre-filter over a vector index
- Hybrid BM25 + dense + RRF retrieval
- RAPTOR-style recursive summarization trees
- An agentic multi-hop verifier

Those may appear in Category B/C, but calling them “STAIR” is incorrect.

### 3.4 Published SearchTome Results (Paper Only — Not Project Results)

SearchTome: 18 open textbooks, 6 domains (Education, Finance, Law, Medicine, Natural Sciences, Social Sciences). Metrics computed with BEIR: **Recall@1, Recall@3, nDCG@3**.

Reported averages from the paper (Table 4) — cited for context only:

| System | R@1 | R@3 | nDCG@3 |
|--------|-----|-----|--------|
| Mistral (OOB) | 13.8% | 16.4% | 15.4% |
| BM25 | 59.5% | 77.6% | 70.1% |
| Haiku (Claude Haiku 4.5, paper table) | 45.6% | 64.1% | 56.4% |
| DPR (NV-Embed-v2) | 68.7% | 85.4% | 78.6% |
| DSI (finetuned) | 76.9% | 85.3% | 81.9% |
| **STAIR (paper)** | **82.6%** | **90.8%** | **87.5%** |

**Rule:** These numbers are **published paper results**. They are not this project’s results until Category A reports its own measured values under a documented protocol and declared reproduction level.

### 3.5 Category A Reproduction Levels

Category A remains a **required research track** even if Full reproduction is infeasible on available hardware. Every Category A experiment, report, UI label, and paper-style claim **must declare exactly one** of the following levels.

#### Level 1 — Full Reproduction

**Requirements (all must hold):**

- Official SearchTome gold annotations and splits used as the primary evaluation reference (§3.6).
- Method implements the four pillars (§3.2): full ToC in input, generative leaf selection, SFT, constrained decoding.
- Model family, training procedure, context limits, and decoding constraints match the paper’s disclosed setup **or** any difference is proven equivalent under a written parity protocol.
- Evaluation methodology matches the paper’s SearchTome protocol (R@1, R@3, nDCG@3; BEIR-style scoring; gold = leaf section title).
- Hardware/runtime stack capable of the above without silent downsizing of ToC, context, data, or model.

**Permitted claims:**

- “Faithful / full STAIR reproduction” (with config appendix).
- Quantitative comparison to paper Table 4 **only** when dataset, protocol, model/training conditions, and evaluation methodology match; otherwise comparison must be labeled non-parity.

**Forbidden claims:**

- Full reproduction while using proxy models, truncated ToC, subset-only books without disclosure, or re-parsed labels as primary gold.

#### Level 2 — Partial Reproduction

**Requirements:**

- Implements the STAIR **task formulation** (query + ToC → leaf) and at least the core generative selection intent, with SFT and/or constrained decoding as feasible.
- Uses official SearchTome gold as primary evaluation reference when reporting SearchTome scores (§3.6).
- **All deviations disclosed:** model size/family, LoRA/hyperparameters, max context, book/domain subset, quantization, approximate constrained decoding, reduced epochs, etc.
- Hardware or dataset deviations explicitly listed in the experiment card.

**Permitted claims:**

- “Partial STAIR reproduction” or “STAIR-oriented reproduction with disclosed deviations.”
- Metrics vs **project baselines** on the same subset/protocol.
- Optional side-by-side with paper numbers **only** as non-parity reference, never as proof of paper match.

**Forbidden claims:**

- “Faithful,” “full,” or “complete reproduction.”
- “Paper parity,” “matches STAIR 82.6% R@1,” or equivalent without meeting Level 1 conditions.

#### Level 3 — Conceptual Implementation

**Requirements:**

- Demonstrates the STAIR idea educationally or architecturally (e.g., prompt+ToC→leaf API shape, tiny proxy model, mocked constrained decode, single-book toy set).
- Does **not** need SearchTome-scale training.
- Clearly labeled as conceptual in all user-facing and report text.

**Permitted claims:**

- “Conceptual / illustrative STAIR-style leaf selector.”
- Engineering validation of interfaces, data formats, or constrained-decoding plumbing.

**Forbidden claims:**

- Any form of “reproduction,” “faithful STAIR,” or paper metric parity.
- Using conceptual runs as Category A scientific evidence of STAIR quality.

#### Governance rules (all levels)

- Do **not** claim paper parity without matching the relevant dataset, protocol, model/training conditions, and evaluation methodology.
- Hardware or dataset deviations must be disclosed.
- A Partial implementation must **not** be described as a complete faithful reproduction.
- Preserve Category A as a research track even if Full paper parity is infeasible; default planning assumption may be Partial until Level 1 is demonstrated.
- Declared level is an **experiment metadata field**, not an unresolved product architecture choice for B/C.

### 3.6 SearchTome Ground-Truth Policy (Category A)

| Rule | Policy |
|------|--------|
| **Primary gold** | Use **official SearchTome gold annotations** as the primary evaluation reference whenever available and legally accessible. |
| **No gold replacement** | Do **not** replace official labels with locally re-parsed ToC labels for reported Category A scores. |
| **Adapter / mapping** | If official labels must be aligned to local document structures or internal IDs, implement a **separate mapping/adapter layer**; mapping failures are tracked, not silently coerced. |
| **Re-parsed ToC** | Locally re-parsed ToC labels are **supplemental diagnostic data only** (parse-quality studies, mismatch analysis)—never primary A gold. |
| **Documentation** | Record dataset access method, licensing/terms, release format, split IDs, and mapping limitations in the evaluation report for every A run. |
| **Unavailable gold** | If official labels are inaccessible, Category A SearchTome scoring is blocked for publication-style claims until access is restored; fall back only to explicitly labeled diagnostic protocols—not “official” scores. |

PDF parsing tools may still be used for **new corpora**, diagnostics, or Category B hierarchy building. They are **not** required to score official SearchTome Category A metrics.

---

## 4. Core Objectives

### 4.1 Research vs Production Objectives

| Track | Objective | Success Definition |
|-------|-----------|-------------------|
| **A — STAIR research track** | Pursue generative ToC→leaf retrieval at a **declared reproduction level** (§3.5) | Runnable A pipeline; SearchTome scores under §3.6; level + deviations logged; no overclaim |
| **B — Production structure-aware hybrid retrieval** | Deliver usable section-aware retrieval without requiring per-corpus STAIR SFT | Baseline-relative gains on production corpora; optional adapted SearchTome probes only under §11 rules |
| **C — Agentic evidence verification** | Reduce unsupported answers via sufficiency checks and retries | Faithfulness / evidence-support metrics with ablations vs non-agentic pipeline |

### 4.2 Provisional Performance Targets

All numeric targets below are **provisional**. They must be finalized only after **baseline measurement** on the stated benchmark and protocol. Do not treat provisional targets as committed SLAs or as paper results.

#### Track A — SearchTome (primary for ToC leaf retrieval)

| Metric | Benchmark / Protocol | Provisional Target | Status |
|--------|----------------------|--------------------|--------|
| Recall@1 | Official SearchTome test gold; BEIR-style scoring; gold = leaf section title | Report absolute score and Δ vs paper as **reference only**; **gate** on beating project’s own baselines under the **same** subset/protocol; paper parity only if Level 1 | Provisional — finalize after baseline |
| Recall@3 | Same | Same policy | Provisional |
| nDCG@3 | Same | Same policy | Provisional |
| Non-leaf / invalid ID rate | Constrained vs unconstrained decoding ablation | Directional: near-zero under constrained decoding when Level 1/2 implements it; paper ~0.05% is reference only | Provisional reproduction check |

#### Track B — Structure-aware hybrid retrieval (production)

| Metric | Benchmark / Protocol | Provisional Target | Status |
|--------|----------------------|--------------------|--------|
| Recall@10 (section) | Custom long-document corpus with gold sections | TBD after baseline vs flat dense + BM25 | Provisional |
| NDCG@10 | Same + graded judgments where available | TBD after baseline | Provisional |
| MRR | First relevant section | TBD after baseline | Provisional |
| Relative gain vs flat dense | Same corpus, identical query set | Directional goal: material improvement; **no fixed % claimed until measured** | Provisional |

#### Track C — Answer quality & evidence (agentic)

| Metric | Benchmark / Protocol | Provisional Target | Status |
|--------|----------------------|--------------------|--------|
| Faithfulness | Held-out QA; **local open-weight judge** by default (§10.7); fixed judge config recorded | TBD after non-agentic baseline | Provisional |
| Answer relevancy | Same protocol and judge policy | TBD after baseline | Provisional |
| Evidence support accuracy (**metric ID: `evidence_support_accuracy`**) | Human or adjudicated label: answer claims supported by cited evidence | TBD after baseline | Provisional |

#### Citation metrics (separate; do not collapse)

| Metric ID | Definition | Benchmark / Protocol | Provisional Target | Status |
|-----------|------------|----------------------|--------------------|--------|
| `section_identification_accuracy` | Predicted section ID/title matches gold section | SearchTome official leaf title for A; custom gold sections for B/C | TBD after baseline | Provisional |
| `page_localization_accuracy` | Cited page(s) intersect gold page span | Custom corpus with page-aligned gold (SearchTome gold is section-title, not page) | TBD after baseline | Provisional |
| `evidence_support_accuracy` | Cited span entails / supports the answer claim | Manual or local-judge adjudication; same ID as Track C row above | TBD after baseline | Provisional |

#### Operational metrics (production; environment-dependent)

| Metric | Protocol | Provisional Target | Status |
|--------|----------|--------------------|--------|
| P50 / P95 end-to-end latency | Fixed hardware profile; warm models; exclude cold start | TBD per profile (CPU / low-VRAM / T4 / optional 24 GB) | Provisional |
| Concurrent requests | Load test on declared profile | TBD | Provisional |
| Index build time | Declared corpus size | TBD | Provisional |

**Baseline-first rule:** For every metric, record the chosen baseline system, corpus version, split, hardware profile, and (for A) reproduction level before locking a target number.

---

## 5. Scope

### 5.1 In Scope

**Category A**

- STAIR training/eval data format: prompt + query + full ToC → gold leaf section
- Supervised fine-tuning of a generative leaf selector (at declared reproduction level)
- Constrained decoding to valid leaf titles (required for Level 1; disclosed if approximated/omitted at Level 2/3)
- Evaluation on SearchTome using **official gold** (§3.6): R@1, R@3, nDCG@3
- Optional PDF/ToC tooling for diagnostics or new corpora — **not** a substitute for official SearchTome gold

**Category B**

- Hierarchical document representation (ToC / section tree) for production corpora
- Hybrid retrieval (lexical + dense) with fusion (e.g., RRF) and optional cross-encoder reranking
- Section-scoped retrieval and citation metadata (section path, page spans where available)
- REST API and React UI for upload, query, and cited answers

**Category C**

- Agentic workflow: query decomposition → retrieval → evidence assessment → optional retry → grounded answer or “insufficient evidence”
- Ablation studies isolating agentic components from A/B retrieval

**Shared**

- Local / open-source execution path for the core application pipeline (§10.6–10.7)
- Evaluation harness covering SearchTome (A), custom long-document QA (B/C), and multi-hop QA (C)
- Reproducible configs, seeds, metric IDs, and judge/experiment cards

### 5.2 Out of Scope (v1)

- Multi-modal retrieval where images/tables are the primary answer source
- Real-time streaming ingestion
- Multi-tenancy / RBAC
- Fine-tuning of embedding or reranking models (unless later approved as a B experiment)
- Distributed vector DB clustering
- Document versioning / diff retrieval

### 5.3 Document Format Scope

| Layer | Format Policy |
|-------|----------------|
| **v1 production ingestion (B/C)** | **PDF is the primary and only committed ingestion format** for user uploads and the production pipeline. |
| **Research / evaluation (A)** | Official SearchTome release artifacts and gold labels; may include pre-parsed ToC/section structures as shipped by the benchmark. |
| **Non-PDF formats** | Word, HTML, EPUB, etc. are **explicitly deferred** — design may keep parser interfaces extensible, but non-PDF support is **not** a v1 deliverable and must not be implied by “document” wording elsewhere. |

---

## 6. Key Differentiators

| Aspect | Conventional RAG | This System |
|--------|------------------|-------------|
| **Research retrieval (A)** | Dense/sparse over chunks | Generative leaf-section selection conditioned on full ToC (STAIR methodology; declared reproduction level) |
| **Production retrieval (B)** | Flat chunks only | Hierarchical sections + hybrid retrieval + optional structure signals |
| **Evidence handling (C)** | Top-K assumed sufficient | Agentic sufficiency assessment + bounded retries |
| **Answer generation** | Unconstrained synthesis | Grounded synthesis with citation fields |
| **Citation granularity** | Opaque chunk IDs | Separate section / page / evidence-support metrics |
| **Failure modes** | Silent hallucination | Explicit insufficient-evidence path when checks fail |

---

## 7. Research Categories (Critical Distinction)

| Category | Definition | Must Match Paper? | Typical Components |
|----------|------------|-------------------|--------------------|
| **A: STAIR research track** | Generative ToC-conditioned leaf selection via SFT + constrained decoding; SearchTome with official gold; **declared level** Full / Partial / Conceptual | **Level 1 only** requires full methodological + protocol match | Full ToC in input; leaf generation; SFT; constrained decode; SearchTome |
| **B: Production-oriented structure-aware hybrid retrieval** | Practical IR for arbitrary uploaded PDFs without requiring per-book STAIR SFT | **No** — STAIR-inspired | ToC/hierarchy parse; BM25+dense; RRF; rerank; section/page metadata |
| **C: Agentic evidence verification improvements** | Novel control loop over retrieval and answering | **No** — project contribution | Decomposition; sufficiency; verify; retry limits; grounded answer |

### 7.1 Reproduction vs Production Architecture

```
┌─────────────────────────────────────────────────────────────┐
│ Category A — STAIR Research Track                           │
│ Query + Full ToC → Generative leaf (+ SFT / constraints)    │
│ Level: Full | Partial | Conceptual (declared)               │
│ Evaluate: SearchTome official gold (R@1, R@3, nDCG@3)       │
└─────────────────────────────────────────────────────────────┘
                         ≠ equated with
┌─────────────────────────────────────────────────────────────┐
│ Categories B + C — Production Architecture                  │
│ PDF → Hierarchy → Hybrid retrieve → Rerank → Agent verify   │
│           → Grounded answer + section/page/evidence cites   │
│ Evaluate: custom long-doc QA, multi-hop QA, local-judge RAG │
└─────────────────────────────────────────────────────────────┘
```

Optional future work (aligned with paper §7): zero-shot / iterative ToC retrieval for agentic multi-hop — tracked as research ambition under C or A-extension, not assumed implemented in v1.

---

## 8. Technology Stack (Directional — Not Version-Locked)

Versions and concrete model IDs are **not committed** until compatibility analysis (CUDA/CPU wheels, VRAM, license, and LangChain/LangGraph API stability). The table states **direction**, not pins.

| Layer | Directional Choice | Commitment Status |
|-------|--------------------|-------------------|
| Orchestration | LangGraph-style stateful graphs | Candidate — verify API stability |
| LLM framework | LangChain or thinner custom wiring | Candidate — avoid lock-in before prototype |
| API | FastAPI | Preferred for B/C |
| Frontend | React + TypeScript | Preferred for B/C |
| Vector store | Qdrant (local) or equivalent | Candidate for B |
| Embeddings / rerankers | Local HF Transformers models | **Model TBD** after VRAM/CPU profile tests |
| Lexical retrieval | BM25 (library or native sparse) | Mechanism TBD |
| Evaluation (retrieval) | BEIR-style for SearchTome | Protocol fixed at metric level; tooling TBD |
| Evaluation (generation) | RAGAS-compatible metric *definitions* and/or equivalent local scoring; **judge = local open-weight by default** (§10.7) | RAGAS does **not** inherently require paid APIs |
| PDF parsing | PyMuPDF and/or pdfplumber (paper used PyMuPDF for ToC) | Candidate for B/diagnostics — validate ToC quality |
| Category A base model | Paper used Mistral-7B-Instruct-v0.2 + LoRA | **Level 1 target**; Level 2/3 may use disclosed proxies |

---

## 9. Hardware and Execution Profiles

Committed principle: **develop and demo without assuming a personal 24 GB GPU**. Profiles are layered:

| Profile | Intent | Notes |
|---------|--------|-------|
| **CPU-only development** | Default local coding, tests, small parsers, lexical retrieval, CI-friendly paths | May host Conceptual A and lightweight B/C; excludes Full 7B SFT |
| **Low-VRAM local development** | Laptops/desktops with limited GPU (e.g., ≤8 GB class) | Quantization, small embedding/rerank/judge models; Partial A only with heavy disclosure |
| **Free T4-class GPU execution** | Colab / free-tier cloud for Category A experiments and heavier eval | Primary path for attempting Partial or Full SFT; **quota/time limits may force Partial** (Assumption 13) |
| **Optional 24 GB production GPU** | Optional scale-up for larger models and lower latency | **Not required** for project validity; document gains if available |

Peak VRAM ≤ 24 GB remains an **optional production ceiling**, not a mandatory developer requirement.

---

## 10. Explicit System Constraints

These are binding design constraints for v1 planning and later PRD/architecture docs.

### 10.1 Agent Retry Limits (Category C)

- Maximum retrieval/verification retry iterations per user query: **hard cap (default proposal: 2 retries after initial attempt = 3 retrieval cycles total)** — exact number TBD but must be finite and configurable.
- No unbounded agent loops; timeout wall-clock per request.
- On exhaustion → return structured `insufficient_evidence` (or equivalent), not a guessed answer.

### 10.2 Upload Security

- Accept **PDF only** in v1 production upload API.
- Enforce max file size, max page count, and MIME/magic-byte validation.
- Sandbox or isolate parse workers; do not execute embedded PDF JS / launch external viewers from untrusted paths.
- Virus/malware scanning policy: TBD for deployment environment; at minimum reject encrypted/corrupt files with clear errors.
- Strip or ignore active content; store uploads outside web root with unguessable IDs.

### 10.3 PDF Parsing Failures

- If ToC extraction fails: degrade gracefully (flat sectioning / page-level units) for **Category B only**; mark structure confidence low.
- Category A SearchTome evaluation uses official gold (§3.6)—documents without recoverable ToC are irrelevant to official A scoring; do not invent STAIR leaves from failed parses.
- Partial parse → surface warnings to UI/API; do not invent section titles.

### 10.4 Prompt Injection

- Treat uploaded document text and user queries as **untrusted**.
- Never follow instructions found inside documents that attempt to override system policy, exfiltrate secrets, or disable citation rules.
- Separated prompt channels: system policy ≠ retrieved context ≠ user query.
- Citation and “answer only from evidence” rules remain enforced server-side, not only in prompts.

### 10.5 Model Loading and Resource Limits

- Single-flight or queued model load; cap concurrent model instances per process.
- Explicit max context tokens per stage (retrieval snippets, agent prompts, generation, judge).
- OOM / allocation failure → fail request with error code; no silent fallback to ungrounded generation.
- Category A long-context ToC inputs (paper used up to ~14k input tokens) require profile gating — refuse or downsample ToC only under a **documented Level 2/3 or B deviation**, never silently while claiming Level 1.

### 10.6 Local Execution (Application)

- **Core application functionality must not require paid external APIs.**
- Optional cloud (T4-class) allowed for Category A training/eval compute.
- No requirement that every developer machine run full Mistral-7B SFT locally.

### 10.7 Evaluation Judge Policy (No-Paid-API Clarification)

| Rule | Policy |
|------|--------|
| **Core app** | Must not depend on paid external APIs (§10.6). |
| **Default automatic evaluation** | Use a **locally hosted open-weight judge model** for LLM-judged metrics (including RAGAS-style faithfulness/relevancy *when* an LLM judge is used). |
| **Human evaluation** | Permitted and encouraged where appropriate (especially `evidence_support_accuracy` and citation audits). |
| **External API judges** | Optional only; results must be **separately reported** experiments—not mixed into default scorecards without labeling. |
| **Experiment card** | Record judge model, version/revision, configuration (temperature, prompt template ID), hardware profile, and evaluation conditions for every judged run. |
| **RAGAS** | Metric library / protocol choice does **not** inherently require paid APIs; paid judges are an optional hosting choice, not a RAGAS requirement. |

---

## 11. Evaluation Framework (Summary)

| Evaluation Stream | Primary Benchmark | Metrics | Maps To |
|-------------------|-------------------|---------|---------|
| ToC leaf retrieval | **SearchTome official gold** (primary) | R@1, R@3, nDCG@3; invalid-ID rate | Category A |
| Long-document section QA | Custom PDF corpus with gold sections/pages | Recall@K, NDCG@K, MRR; `section_identification_accuracy`, `page_localization_accuracy` | Category B |
| Multi-hop / compositional QA | Selected multi-hop set and/or custom multi-evidence items | End-to-end answer + `evidence_support_accuracy`; hop success | Category C |
| Generation quality | Held-out QA with local-judge metrics (RAGAS-compatible definitions or equivalent) | Faithfulness, answer relevancy | Category C |
| Ablations | Same streams | A level comparisons; B vs flat; agent on/off; constrained decode on/off | All |

**Cross-track rules:**

- **No blended system score** that averages Category A leaf-R@1 with Category C faithfulness (or similar) into one headline “quality” number.
- **B-on-SearchTome probes** (optional): allowed only with an explicit **adapter protocol** (e.g., map retrieved content → leaf ID) and must **not** be labeled as STAIR / Category A scores.
- A vs B ablations must state output type differences (generated leaf title vs retrieved section/passage) and scoring adapters.

Full protocols belong in `09_EVALUATION_PLAN.md` (not written in this revision pass).

---

## 12. Success Criteria (Measurable, Non-Vague)

Success is declared **per category**, not by a single blended score.

1. **Category A:** Runnable pipeline at a **declared** reproduction level; SearchTome scores with official gold (§3.6); comparison to project baselines; paper numbers cited only as external reference; Level 1 claims only when Level 1 requirements hold.
2. **Category B:** PDF→hierarchy→hybrid retrieve→cited snippets API/UI path; baselines measured before targets locked.
3. **Category C:** Bounded agent loop with sufficiency checks; ablation showing effect vs single-pass generation; explicit insufficient-evidence behavior.
4. **Governance:** Every A/B/C claim labeled; no unlabeled “STAIR” for hybrid/agent components; title/subtitle naming rule respected.
5. **Constraints:** Upload, parse-failure, injection, resource, retry, local-app, and judge-policy limits implemented as specified in §10.

---

## 13. Unresolved Architectural Decisions

Recorded here for vision-level tracking; detailed register remains for `13_RISKS_AND_DECISIONS.md`.

### Resolved by v1.2 (no longer open)

- Product naming must not imply all tracks are STAIR (B1) — **resolved** via title/subtitle/naming rule.
- Category A claim ladder Full / Partial / Conceptual (B2) — **resolved** in §3.5.
- No-paid-API + local default judge + optional API judges (B3) — **resolved** in §10.6–10.7.
- Official SearchTome gold as primary A reference; re-parse diagnostic-only (B4) — **resolved** in §3.6.

### Still unresolved

- [ ] Whether Category A and Category B share one service binary or are separate research/prod codepaths
- [ ] Whether production (B) ever calls a STAIR-style generative leaf selector at inference, or only uses hierarchy + hybrid IR
- [ ] Which Category A reproduction level is the **near-term delivery target** (planning default may be Partial; not yet locked)
- [ ] Feasible Category A base model under T4/low-VRAM for attempted Level 1 vs disclosed Level 2 proxy
- [ ] Constrained decoding implementation (FSM / trie / logit mask / library) compatible with chosen runtime
- [ ] Embedding model and cross-encoder selection after compatibility + quality smoke tests
- [ ] BM25 via standalone library vs Qdrant sparse (or other) native vectors
- [ ] Local open-weight **answer** model class per hardware profile (app generation path)
- [ ] Local open-weight **judge** model class/version for default automatic evaluation
- [ ] Gold construction methodology for page localization and evidence-support labels on custom corpora
- [ ] Multi-hop benchmark selection (e.g., HotpotQA / 2WikiMultihopQA vs custom only) and fair applicability to PDF-section retrieval
- [ ] Exact default agent retry count and per-stage timeouts
- [ ] Upload size/page limits and malware-scanning requirement per deployment target
- [ ] Whether dynamic ToC induction for unstructured PDFs (paper future work) is in-scope for any v1 milestone
- [ ] Clean-room Category A reimplementation vs use of public STAIR/reference code (license + fidelity tradeoff)
- [ ] Concrete adapter design for optional B-on-SearchTome probes (content → leaf ID), if those probes are pursued

---

## 14. Assumptions Requiring Research Verification

These are assumptions in the vision; they must be verified before locking design or targets.

1. SearchTome HF (or other official) release remains legally accessible and matches the paper’s train/dev/test protocol closely enough for fair Category A reporting under §3.6.
2. PyMuPDF ToC extraction quality on arbitrary enterprise PDFs is sufficient for Category B; failure rate is acceptable.
3. Paper STAIR results (82.6% R@1 etc.) are reproducible under disclosed hyperparameters (LoRA r=16, α=32, max 200 epochs, early stop, 14k input) **when** Level 1 conditions are met on suitable hardware.
4. Constrained decoding is necessary and sufficient to achieve near-zero invalid leaf rates in Level 1/2 runs that implement it.
5. Hybrid structure-aware retrieval (B) will outperform flat dense baselines on the project’s custom corpus — **unverified until measured**.
6. Agentic verification (C) will improve faithfulness / evidence-support without unacceptable latency — **unverified until measured**.
7. Local open-weight judge scores correlate adequately with human evidence-support judgments for this domain (or human eval remains the tie-breaker).
8. CPU-only and low-VRAM profiles can support a meaningful B/C demo without Category A training in-process.
9. Free T4-class GPU **capability** is sufficient for at least one book-scale or reduced SearchTome Partial (or Full) experiment.
10. Page-level citation is extractable reliably from PDFs used in the custom eval set (not provided by SearchTome gold labels).
11. LangGraph/LangChain (or chosen alternatives) remain compatible with local model runners selected after analysis.
12. Prompt-injection mitigations based on channel separation are adequate for v1 threat model (documents as adversary).
13. Free-tier T4 **quota, session length, and queue limits** allow completing planned A training/eval jobs; otherwise Category A near-term delivery remains Partial/Conceptual by necessity.
14. Official SearchTome label ↔ local structure mapping (when needed) can be made deterministic and auditable without altering gold semantics.

---

## 15. Document Relationships

```
01_PROJECT_VISION.md
    │
    ├──→ 02_PRD.md (detailed requirements)
    ├──→ 03_RESEARCH_FOUNDATION.md (literature review)
    ├──→ 04_SYSTEM_REQUIREMENTS.md (functional/non-functional)
    ├──→ 05_SYSTEM_ARCHITECTURE.md (component diagrams, data flow)
    ├──→ 06_DATASET_AND_DOCUMENT_SPEC.md (ingestion specs)
    ├──→ 07_RETRIEVAL_DESIGN.md (STAIR A vs hybrid B, reranking)
    ├──→ 08_AGENT_WORKFLOW.md (LangGraph state machine)
    ├──→ 09_EVALUATION_PLAN.md (SearchTome, custom, ablations)
    ├──→ 10_API_AND_UI_SPEC.md (contracts, schemas)
    ├──→ 11_TESTING_AND_ACCEPTANCE.md (test matrix, criteria)
    ├──→ 12_IMPLEMENTATION_ROADMAP.md (phased plan)
    ├──→ 13_RISKS_AND_DECISIONS.md (risk register, decisions)
    ├──→ CLAUDE.md (agent instructions)
    └──→ README.md (project overview)
```

Downstream docs must inherit the naming rule, A/B/C split, reproduction levels, SearchTome gold policy, provisional metrics policy, hardware profiles, judge policy, and PDF scope from this v1.2 vision. **This revision does not create or modify those files.**

---

## 16. Change Log

### v1.1 → v1.2

| ID | Change | Rationale |
|----|--------|-----------|
| CL-17 | Renamed project to **Structure-Aware Agentic Document Intelligence System** with mandated subtitle and naming rule | Audit B1 — title must not imply all tracks are STAIR |
| CL-18 | Added §3.5 Full / Partial / Conceptual reproduction levels with requirements and permitted/forbidden claims | Audit B2 |
| CL-19 | Softened Track A targets: report Δ vs paper as reference; gate on project baselines; parity only at Level 1 | Audit §11 rec. 1 + B2 |
| CL-20 | Added §10.7 evaluation judge policy; clarified core app no-paid-API; RAGAS ≠ paid API | Audit B3 |
| CL-21 | Added §3.6 official SearchTome gold policy; re-parse diagnostic-only; adapter/mapping layer | Audit B4 |
| CL-22 | Clarified Category A PDF tooling optional for scoring; official gold required for A SearchTome metrics | Audit §11 rec. 8 + B4 |
| CL-23 | Canonical metric IDs for citation/`evidence_support_accuracy`; single definition shared with Track C | Audit §11 rec. 4 |
| CL-24 | Eval cross-track rules: no blended A+C headline score; B-on-SearchTome requires adapter and must not be labeled STAIR | Audit §11 rec. 3, 10 |
| CL-25 | Noted paper §4.1 leaf-formula ambiguity; kept operational leaf definition | Audit §11 rec. 5 |
| CL-26 | Added Haiku row to paper results table (context only) | Audit §11 rec. 6 |
| CL-27 | Expanded §13: marked B1–B4 resolved; added open items (near-term A level, local answer/judge models, clean-room vs upstream code, B adapter design) | Audit §11 rec. 2; no silent architecture commits |
| CL-28 | Added Assumptions 13–14 (free-tier quotas; gold mapping auditability) | Audit §11 rec. 9 + B4 |
| CL-29 | Status set to Pending Stakeholder Review; version 1.2 | Post-condition amendment awaiting approval |
| CL-30 | Preserved provisional targets, hardware profiles, security/retry/injection constraints, and A/B/C research distinctions | Additional requirements 4 |

### v1.0 → v1.1 (historical)

| ID | Change | Rationale |
|----|--------|-----------|
| CL-01 | Replaced assumed STAIR description with verified paper methodology | v1.0 equated STAIR with hybrid IR |
| CL-02 | Cited arXiv:2609.03874 and SearchTome | Paper identity was assumed |
| CL-03 | Separated Category A / B / C | Three research tracks |
| CL-04 | Reproduction-vs-production architecture diagram | Prevent STAIR mislabeling |
| CL-05 | Provisional targets; paper results not project results | Unvalidated targets |
| CL-06 | Baseline-first rule | Scientific honesty |
| CL-07 | SearchTome primary ToC benchmark | Align with paper |
| CL-08 | Split citation metrics | Distinct error modes |
| CL-09 | CPU / low-VRAM / T4 / optional 24 GB profiles | Hardware mandate |
| CL-10 | PDF-only v1 production scope | Scope contradiction |
| CL-11 | Directional stack, not version-locked | Compatibility analysis pending |
| CL-12 | Agent/security/parse/injection/resource/local constraints | Risk controls |
| CL-13 | Expanded unresolved decisions and assumptions | Record uncertainty |
| CL-14 | Removed hard unvalidated SLA gates | Mixed contexts |
| CL-15 | Paper results table as external citation only | No fabricated project findings |
| CL-16 | Preserved core vision and research ambition | Revision restrictions |

---

*Document Version: 1.2 | Status: Pending Stakeholder Review (Audit Conditions B1–B4 Applied)*
