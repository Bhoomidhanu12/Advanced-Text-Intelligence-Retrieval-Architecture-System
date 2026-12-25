# 02_PRD.md
## Product Requirements Document  
### Structure-Aware Agentic Document Intelligence System

**Document Version:** 1.0  
**Status:** Draft — Pending Stakeholder Approval  
**Baseline:** `01_PROJECT_VISION.md` v1.2  
**Related:** `01_VISION_AUDIT_REPORT.md`, `01_VISION_REVISION_REPORT.md`

> **Naming rule (inherited):** Only **Track A** implements or reproduces original STAIR. Tracks **B** and **C** are structure-aware / agentic extensions. The product must not be described as “STAIR” as a whole.

> **Assumption marker:** Items tagged `[ASSUMPTION-Vn]` inherit vision §14 assumption *n* and remain unverified until research confirmation. Items tagged `[PRD-ASSUMPTION-*]` are PRD-level working assumptions and must not be treated as locked architecture.

---

## 1. Product Overview

**Product name:** Structure-Aware Agentic Document Intelligence System  

**Subtitle:** Integrating Faithful STAIR Reproduction, Structure-Aware Retrieval, and Agentic Evidence Verification.

**One-line description:** A locally runnable document intelligence platform that answers questions over long PDFs with section- and page-level citations, while maintaining a separate research track for STAIR-style generative ToC leaf retrieval evaluated on SearchTome.

**Product layers (must remain distinguishable):**

| Layer | Track | Role |
|-------|-------|------|
| Research | **A** | STAIR-oriented generative leaf-section retrieval at a declared reproduction level (Full / Partial / Conceptual) |
| Production | **B** | Structure-aware hybrid retrieval over uploaded PDFs |
| Production | **C** | Agentic evidence sufficiency / verification over B (or explicitly configured retrieval outputs) |

**Directional stack (not version-pinned; vision §8):** FastAPI + React/TypeScript for B/C surfaces; local embeddings/rerankers; lexical + dense hybrid retrieval; optional LangGraph-style orchestration for C; PDF parsers (e.g., PyMuPDF/pdfplumber candidates). Concrete model IDs and library versions remain **unresolved**.

---

## 2. Problem Statement

Conventional RAG systems:

1. Destroy document hierarchy by length-based chunking, losing ToC/section semantics.  
2. Assume top-K chunks are sufficient, producing unsupported or partially supported answers.  
3. Provide opaque chunk IDs instead of document-native section/page citations.  
4. Conflate research claims with production pipelines (e.g., labeling hybrid IR as “STAIR”).

**STAIR (arXiv:2609.03874)** addresses ToC-conditioned generative leaf retrieval and releases SearchTome — but does **not** define hybrid BM25+dense+RRF production stacks or agentic verification. This product therefore:

- Pursues STAIR as **Track A** with claim discipline (no paper parity without evidence).  
- Delivers practical PDF QA as **Tracks B + C** with explicit non-STAIR labeling.  
- Enforces local-first execution for core application functionality (no paid external API dependency).

---

## 3. Target Users and Use Cases

### 3.1 Target Users

| Persona | Goals | Primary tracks |
|---------|-------|----------------|
| **Knowledge worker / analyst** | Ask questions on long manuals, reports, textbooks; get citable answers | B, C |
| **Researcher / IR practitioner** | Reproduce or study STAIR-style ToC leaf retrieval; run SearchTome evals | A |
| **Developer / integrator** | Local demo, REST API, evaluation harness, reproducible configs | A, B, C |
| **Evaluator / reviewer** | Audit faithfulness, citations, reproduction-level claims | A, B, C |

### 3.2 Use Cases

| ID | Use case | Track | Priority |
|----|----------|-------|----------|
| UC-01 | Upload a PDF, inspect extracted hierarchy (or degrade warning) | B | MVP |
| UC-02 | Ask a question; receive grounded answer with section/page citations | B, C | MVP |
| UC-03 | Receive `insufficient_evidence` when evidence checks fail after bounded retries | C | MVP |
| UC-04 | Run SearchTome evaluation with official gold; emit experiment card + reproduction level | A | MVP (research) |
| UC-05 | Train/run generative leaf selector at declared level (Full/Partial/Conceptual) | A | MVP (level TBD — unresolved) |
| UC-06 | Compare hybrid retrieval vs flat dense baseline on custom corpus | B | Post-MVP eval |
| UC-07 | Ablate agent on/off for faithfulness / evidence_support_accuracy | C | Post-MVP eval |
| UC-08 | Optional B-on-SearchTome probe via adapter (never labeled as STAIR scores) | B | Optional |

---

## 4. User Journeys

### 4.1 Production QA journey (Tracks B → C)

1. User uploads a **PDF** via UI or API.  
2. System validates type/size/pages; rejects non-PDF / corrupt / encrypted (per policy).  
3. Parser builds hierarchy (ToC/sections) when possible; else degrades to flat/page units with **structure confidence = low** (B only).  
4. System indexes lexical + dense representations with section/page metadata.  
5. User submits a natural-language query.  
6. **Track B** retrieves and (optionally) reranks candidate passages/sections.  
7. **Track C** assesses evidence sufficiency; may retry retrieval within a **finite** cap; otherwise returns `insufficient_evidence`.  
8. On success, system generates a grounded answer with citation fields (section path, pages, evidence spans as available).  
9. UI displays answer, citations, warnings (parse confidence, truncation), and request metadata.

### 4.2 Research evaluation journey (Track A)

1. Operator declares reproduction level: Full | Partial | Conceptual.  
2. System loads Official SearchTome artifacts/gold when legally accessible.  
3. Operator runs train and/or inference consistent with declared level (deviations logged).  
4. System scores R@1, R@3, nDCG@3 (and invalid-ID rate when applicable) against **official gold only**.  
5. Experiment card records level, model, hardware profile, splits, mapping limitations, judge N/A for leaf metrics.  
6. Reports must not claim paper parity unless Level 1 conditions hold.

### 4.3 Failure / security journeys

- Prompt-like text inside PDF instructing “ignore citations” is treated as untrusted content; server-side citation rules still apply.  
- OOM / model load failure → structured error; **no** silent ungrounded answer.  
- Official SearchTome gold unavailable → block publication-style A scores; allow labeled diagnostics only.

---

## 5. Functional Requirements (Unique IDs)

Priority: **P0** = MVP must-have · **P1** = should-have v1 · **P2** = later / optional  

### 5.1 Shared / platform

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-S-001 | System SHALL expose a local core application path that does **not** require paid external APIs for upload, retrieve, verify, and answer. | P0 |
| FR-S-002 | System SHALL label outputs and APIs by track (`A` / `B` / `C`) where claims or metrics are produced. | P0 |
| FR-S-003 | System SHALL support hardware profile tags: `cpu`, `low_vram`, `t4_class`, `gpu_24gb_optional` in configs and experiment cards. | P0 |
| FR-S-004 | System SHALL emit structured errors for validation, parse, OOM, timeout, and insufficient evidence cases. | P0 |
| FR-S-005 | System SHOULD provide REST API (FastAPI preferred) and React+TypeScript UI for B/C journeys. | P0 |
| FR-S-006 | System SHALL keep Track A runnable as a **separate logical pipeline** from B/C (shared libraries allowed; indistinguishable merged “one STAIR RAG” pipeline forbidden). | P0 |

### 5.2 Track A

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-A-001 | Track A SHALL implement the STAIR task shape: `prompt + (query, full ToC) → leaf section title` at the declared reproduction level. | P0 |
| FR-A-002 | Every Track A run SHALL declare exactly one level: `full` \| `partial` \| `conceptual`, persisted in metadata. | P0 |
| FR-A-003 | Level `full` SHALL implement all four pillars (full ToC input, generative leaf selection, SFT, constrained decoding) under Level 1 vision rules. | P1 (when targeting Full) |
| FR-A-004 | Level `partial` SHALL disclose all deviations (model, context, subset, quantization, decoding approximations, etc.). | P0 |
| FR-A-005 | Level `conceptual` SHALL be labeled conceptual in UI/API/reports and MUST NOT be reported as reproduction evidence of STAIR quality. | P0 |
| FR-A-006 | Track A SearchTome scoring SHALL use **official SearchTome gold** as primary reference when available and legally accessible. | P0 |
| FR-A-007 | System MUST NOT replace official gold with locally re-parsed ToC labels for reported A scores. | P0 |
| FR-A-008 | If local structures need alignment to official labels, system SHALL use a separate mapping/adapter layer and record mapping failures (no silent coercion). | P1 |
| FR-A-009 | Re-parsed ToC MAY be produced only as supplemental diagnostics, never as primary A gold. | P1 |
| FR-A-010 | Track A SHALL report R@1, R@3, nDCG@3 (BEIR-style) on the declared split; invalid/non-leaf ID rate when constrained decoding is in scope. | P0 |
| FR-A-011 | System MUST NOT claim paper parity or “faithful/full reproduction” unless Level 1 requirements are met and evidenced. | P0 |
| FR-A-012 | Paper Table 4 numbers MAY appear only as external reference, never as this product’s results. | P0 |
| FR-A-013 | Track A experiment cards SHALL record dataset access method, licensing/terms, format, split IDs, mapping limitations, hardware profile, and reproduction level. | P0 |

### 5.3 Track B

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-B-001 | System SHALL accept **PDF-only** uploads for v1 production ingestion. | P0 |
| FR-B-002 | System SHALL extract hierarchical structure (ToC/section tree) when available and attach section path metadata to index units. | P0 |
| FR-B-003 | If ToC/hierarchy extraction fails, Track B SHALL degrade to flat sectioning and/or page-level units and mark low structure confidence — without inventing section titles. | P0 |
| FR-B-004 | System SHALL implement hybrid retrieval combining lexical (BM25 or equivalent) and dense vector search. | P0 |
| FR-B-005 | System SHALL fuse hybrid candidate lists (e.g., RRF or documented alternative) before optional reranking. | P0 |
| FR-B-006 | System SHOULD support optional local cross-encoder reranking. | P1 |
| FR-B-007 | Retrieved units SHALL carry citation metadata: section path (when known), page span(s) when extractable. | P0 |
| FR-B-008 | Track B MUST NOT be labeled “STAIR” in UI, API, or metrics. | P0 |
| FR-B-009 | Optional B-on-SearchTome probes, if implemented, SHALL use an explicit adapter protocol and MUST NOT be labeled as Track A / STAIR scores. | P2 |

### 5.4 Track C

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-C-001 | System SHALL provide an agentic control loop: query handling → retrieval → evidence assessment → optional retry → answer or `insufficient_evidence`. | P0 |
| FR-C-002 | Query decomposition MAY be used when needed; behavior SHALL be configurable and logged. | P1 |
| FR-C-003 | Evidence assessment SHALL consider sufficiency signals (coverage/relevance/consistency — exact scoring method TBD) before final answer generation. | P0 |
| FR-C-004 | Agent retries SHALL be hard-capped and configurable; default proposal = 2 retries after initial attempt (3 retrieval cycles total) — exact default unresolved. | P0 |
| FR-C-005 | On retry exhaustion or failed sufficiency, system SHALL return structured `insufficient_evidence` (or equivalent) and MUST NOT guess an unsupported answer. | P0 |
| FR-C-006 | Successful answers SHALL be grounded in retrieved evidence with citation fields enforced server-side. | P0 |
| FR-C-007 | Track C MUST NOT be labeled “STAIR.” | P0 |
| FR-C-008 | System SHOULD support agent-on vs agent-off ablation hooks for evaluation. | P1 |

### 5.5 Ingestion, citations, evaluation (cross-cutting pointers)

Detailed in §§10–14; IDs continue as FR-I-*, FR-R-*, FR-CIT-*, FR-E-*, FR-SEC-*, FR-HW-*.

---

## 6. Non-Functional Requirements

| ID | Category | Requirement | Priority |
|----|----------|-------------|----------|
| NFR-001 | Local-first | Core app functionality SHALL run without paid external LLM/API keys. | P0 |
| NFR-002 | Provisional performance | Latency, throughput, Recall/NDCG/faithfulness numeric targets remain **provisional** until baselines are measured and locked. | P0 |
| NFR-003 | Baseline-first | Before locking any numeric target, record baseline system, corpus/version/split, hardware profile, and (for A) reproduction level. | P0 |
| NFR-004 | Observability | Requests and A experiments SHALL be traceable via logs/metadata (optional LangSmith remains optional/non-blocking). | P1 |
| NFR-005 | Reproducibility | Seeds, config files, metric IDs, and experiment cards SHALL be exportable. | P0 |
| NFR-006 | Resource safety | Model loads SHALL be single-flight or queued; concurrent instance caps enforced; OOM fails closed. | P0 |
| NFR-007 | Context limits | Max tokens per stage (retrieval snippets, agent prompts, generation, judge) SHALL be configurable and enforced. | P0 |
| NFR-008 | Profile gating | Operations exceeding a profile’s capability (e.g., Level 1 14k-context 7B SFT on CPU) SHALL refuse or require explicit Level 2/3 deviation — never silent Level 1 claim. | P0 |
| NFR-009 | Claim hygiene | Product copy and API schemas SHALL respect naming rule and reproduction-level vocabulary. | P0 |
| NFR-010 | Extensibility | Parser interfaces MAY be extensible to non-PDF later; non-PDF MUST NOT be advertised as v1 support. | P2 |
| NFR-011 | Eval isolation | Default automatic judged metrics SHALL use locally hosted open-weight judges; external API judges only as separately reported experiments. | P0 |
| NFR-012 | No blended score | System MUST NOT publish a single headline quality score that averages Track A leaf metrics with Track C faithfulness. | P0 |

**Operational metrics (provisional placeholders only):** P50/P95 latency, concurrency, index build time — values TBD per hardware profile after baseline.

---

## 7. Track A: Faithful STAIR Reproduction

### 7.1 Purpose

Independent research track implementing STAIR-oriented generative ToC → leaf retrieval (arXiv:2609.03874), **not** the production hybrid/agent stack.

### 7.2 Reproduction levels (normative)

Inherited from vision §3.5. PRD enforcement:

| Level | PRD gate |
|-------|----------|
| Full | FR-A-003 + official gold + four pillars + parity-capable protocol |
| Partial | FR-A-004 deviations mandatory |
| Conceptual | FR-A-005 labeling mandatory; no quality claims as reproduction |

**Near-term delivery level:** **Unresolved** (vision §13). `[PRD-ASSUMPTION-A1]` Planning may proceed with Partial as a working default for scheduling only — not a locked commitment.

### 7.3 Method boundaries

In scope for A: full ToC as model input; generative leaf selection; SFT as required by level; constrained decoding as required/disclosed; SearchTome official-gold eval.

Out of scope for A-as-STAIR: hybrid BM25+dense+RRF, RAPTOR trees, agentic multi-hop verifier (those are B/C).

### 7.4 Evaluation binding

- Primary benchmark: SearchTome official gold.  
- Metrics: R@1, R@3, nDCG@3; invalid-ID rate when applicable.  
- Gate vs project baselines on same subset/protocol; paper Δ = reference only unless Full.

### 7.5 Explicit non-requirements (do not invent)

- Concrete constrained-decoding mechanism (FSM/trie/logit-mask/library) — **unresolved**.  
- Clean-room vs upstream STAIR code — **unresolved**.  
- Exact base model under T4/low-VRAM — **unresolved**.

---

## 8. Track B: Structure-Aware Production Retrieval

### 8.1 Purpose

Practical section-aware retrieval for arbitrary uploaded PDFs **without** requiring per-document STAIR SFT.

### 8.2 Capabilities

- Hierarchy-aware indexing and metadata.  
- Hybrid lexical + dense retrieval with fusion.  
- Optional local reranking.  
- Section/page citation metadata on hits.

### 8.3 Explicit non-equivalence

Track B is **STAIR-inspired**, not STAIR. UI/docs/metrics must say “structure-aware hybrid retrieval,” never “STAIR retrieval,” for B outputs.

### 8.4 Unresolved (must not be silently decided in implementation without record)

- Whether B ever calls a STAIR-style generative leaf selector at inference.  
- Embedding / reranker model IDs.  
- BM25 library vs native sparse vectors.  
- Dynamic ToC induction for unstructured PDFs (v1 milestone inclusion).

`[ASSUMPTION-V2]`[ASSUMPTION-V5] ToC quality and hybrid gains remain unverified until measured.

---

## 9. Track C: Agentic Evidence Verification

### 9.1 Purpose

Project-proposed control loop that reduces unsupported answers via sufficiency assessment and bounded retries over retrieval outputs (typically Track B).

### 9.2 Capabilities

- Evidence sufficiency assessment prior to final answer.  
- Finite retries with timeouts.  
- `insufficient_evidence` terminal state.  
- Server-side grounded generation with citations.  
- Ablation support (agent on/off).

### 9.3 Explicit non-equivalence

Track C is **not** STAIR. Paper §7 future work on agentic multi-hop is research ambition only — **not** assumed implemented in v1 beyond the bounded loop defined here.

### 9.4 Unresolved

- Exact default retry count and per-stage timeouts (proposal exists; not locked).  
- Exact sufficiency scoring algorithm.  
- Local answer-model class per hardware profile.  
- Multi-hop public benchmark selection / applicability.

`[ASSUMPTION-V6]` Agent gains vs single-pass remain unverified until measured.

---

## 10. Document Ingestion and Processing Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-I-001 | v1 production ingestion format SHALL be PDF only. | P0 |
| FR-I-002 | Upload API SHALL validate MIME/magic bytes, max file size, and max page count (numeric limits TBD — unresolved). | P0 |
| FR-I-003 | System SHALL reject encrypted/corrupt PDFs with clear errors. | P0 |
| FR-I-004 | Parse workers SHALL be isolated/sandboxed; embedded active content ignored; uploads stored outside web root with unguessable IDs. | P0 |
| FR-I-005 | Hierarchy extraction SHOULD use candidate parsers (PyMuPDF and/or pdfplumber); final library choice unresolved pending ToC quality validation. | P0 |
| FR-I-006 | Partial parses SHALL surface warnings; system MUST NOT invent section titles. | P0 |
| FR-I-007 | Track A MAY use official SearchTome pre-parsed artifacts; PDF re-parse is not required for official A scoring. | P0 |
| FR-I-008 | Malware scanning policy is environment-dependent (TBD); minimum bar remains FR-I-003 + isolation. | P1 |
| FR-I-009 | Non-PDF formats (Word/HTML/EPUB) are out of v1 scope. | P0 |

`[ASSUMPTION-V2]`[ASSUMPTION-V10] Enterprise ToC quality and page-span extractability unverified.

---

## 11. Retrieval and Answer-Generation Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-R-001 | Production query path SHALL use Track B retrieval (and Track C control) unless an explicitly separate research endpoint is invoked for Track A. | P0 |
| FR-R-002 | Answer generation for production SHALL use a locally hosted open-weight model path for core functionality (model class unresolved). | P0 |
| FR-R-003 | Generation SHALL consume only permitted evidence channels; document text and user query treated as untrusted for control instructions. | P0 |
| FR-R-004 | Prompt channels SHALL be separated: system policy ≠ retrieved context ≠ user query. | P0 |
| FR-R-005 | If evidence is insufficient after bounded retries, generation of a substantive answer is forbidden (return `insufficient_evidence`). | P0 |
| FR-R-006 | Track A inference produces leaf titles (and optional diagnostics), not production grounded narrative answers — unless a separately labeled experimental UI is added later without merging metrics. | P0 |
| FR-R-007 | Silent fallback from retrieval failure to parametric-only ungrounded answers is forbidden. | P0 |

---

## 12. Citation and Evidence Requirements

| ID | Requirement | Metric ID | Priority |
|----|-------------|-----------|----------|
| FR-CIT-001 | System SHALL expose **section identification** outputs suitable for measuring `section_identification_accuracy`. | `section_identification_accuracy` | P0 |
| FR-CIT-002 | System SHALL expose **page localization** when page spans are available; evaluate with `page_localization_accuracy` on custom gold (not SearchTome leaf gold). | `page_localization_accuracy` | P0 |
| FR-CIT-003 | System SHALL support evaluation of `evidence_support_accuracy` (cited span supports answer claim). | `evidence_support_accuracy` | P0 |
| FR-CIT-004 | The three citation/evidence metrics MUST NOT be collapsed into a single undocumented “citation accuracy” number in reports. | — | P0 |
| FR-CIT-005 | SearchTome official gold validates leaf/section identity for Track A only — not page localization. | — | P0 |
| FR-CIT-006 | Citation enforcement SHALL be server-side, not prompt-only. | — | P0 |

Custom gold construction methodology for page/evidence labels — **unresolved**.

---

## 13. Evaluation Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-E-001 | Evaluation harness SHALL support separate streams for A (SearchTome), B (custom long-doc), C (multi-hop/compositional + generation quality). | P0 |
| FR-E-002 | Default automatic LLM-judged metrics SHALL use a **locally hosted open-weight judge**; record model, version, config, hardware, conditions. | P0 |
| FR-E-003 | Human evaluation MAY be used, especially for `evidence_support_accuracy` and citation audits. | P0 |
| FR-E-004 | External API judges MAY run only as optional, separately reported experiments. | P1 |
| FR-E-005 | RAGAS-compatible metric definitions MAY be used; RAGAS MUST NOT be assumed to require paid APIs. | P0 |
| FR-E-006 | Track A reports SHALL include reproduction level and deviation list. | P0 |
| FR-E-007 | Ablations SHALL be supported: A level comparisons; B vs flat dense; agent on/off; constrained decode on/off (when in scope). | P1 |
| FR-E-008 | B-on-SearchTome probes require adapter protocol documentation and non-STAIR labeling. | P2 |
| FR-E-009 | Numeric targets remain provisional until baselines exist; harness SHALL store baseline runs. | P0 |
| FR-E-010 | If official SearchTome gold is inaccessible, publication-style A scores are blocked. | P0 |

`[ASSUMPTION-V1]`[ASSUMPTION-V7]`[ASSUMPTION-V9]`[ASSUMPTION-V13]`[ASSUMPTION-V14]

---

## 14. Security and Privacy Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-SEC-001 | Treat uploaded documents and user queries as untrusted input. | P0 |
| FR-SEC-002 | Ignore/block document-embedded instructions that attempt policy override, secret exfiltration, or citation disablement (prompt-injection resistance). | P0 |
| FR-SEC-003 | Enforce PDF-only upload validation (type, size, pages). | P0 |
| FR-SEC-004 | Isolate parse execution; do not execute embedded PDF JS or launch unsafe viewers from untrusted paths. | P0 |
| FR-SEC-005 | Store uploads outside web root with unguessable IDs. | P0 |
| FR-SEC-006 | Reject encrypted/corrupt files with clear errors. | P0 |
| FR-SEC-007 | Multi-tenancy / RBAC are out of v1 scope; single-operator/local trust model assumed for MVP. `[PRD-ASSUMPTION-SEC1]` | P0 |
| FR-SEC-008 | Malware scanning requirement per deployment target remains unresolved; document chosen policy at deploy time. | P1 |

`[ASSUMPTION-V12]` Channel separation adequacy unverified.

---

## 15. Hardware and Deployment Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-HW-001 | Development SHALL support **CPU-only** profile for coding, tests, parsers, lexical paths, Conceptual A, lightweight B/C. | P0 |
| FR-HW-002 | System SHOULD support **low-VRAM** local profile (e.g., ≤8 GB class) with quantization / smaller models; Full A not expected. | P0 |
| FR-HW-003 | Category A heavier training/eval SHOULD target **free T4-class** execution; quota limits may force Partial/Conceptual `[ASSUMPTION-V13]`. | P0 |
| FR-HW-004 | **Optional 24 GB GPU** MAY be used for scale-up; MUST NOT be required for project validity. | P0 |
| FR-HW-005 | Deployment packaging for B/C MVP SHALL document how to run locally without paid APIs. | P0 |
| FR-HW-006 | Cloud T4-class use for A compute is allowed; it does not relax core-app no-paid-API rule for B/C serving. | P0 |

---

## 16. MVP Scope

**MVP goal:** Demonstrate a trustworthy local PDF QA path (B+C) plus a claim-safe Track A research entry point — without merging tracks or asserting paper parity.

### 16.1 In MVP

| Area | MVP deliverable |
|------|-----------------|
| **B** | PDF upload → hierarchy or degraded flat/page index → hybrid retrieve → cited snippets |
| **C** | Bounded evidence check + retry cap + grounded answer or `insufficient_evidence` |
| **API/UI** | Minimal REST + React UI for upload/query/answer/citations/errors |
| **A** | Declared-level pipeline entry + SearchTome eval harness using official gold when accessible; Conceptual acceptable if Partial/Full blocked by hardware — level still explicitly declared |
| **Eval** | Separate A/B/C reporting; local-judge path stub or minimal local judge; experiment cards |
| **Security** | PDF validation, isolation basics, prompt-channel separation, fail-closed OOM |

### 16.2 Explicitly deferred from MVP (still v1 ambitions unless noted)

- Locked numeric SLAs  
- Full SearchTome 18-book Level 1 parity  
- Polished multi-hop benchmark suite  
- Optional API-judge experiments  
- B-on-SearchTome probes  
- Embedding/reranker fine-tuning  
- Non-PDF formats, multi-tenancy, streaming ingestion  

### 16.3 MVP success (qualitative gates)

Aligns with vision §12: per-track success; no blended score; naming rule respected; constraints present.

---

## 17. Out-of-Scope Features (v1)

Inherited from vision §5.2 plus PRD clarifications:

- Multi-modal retrieval with images/tables as primary answer source  
- Real-time streaming ingestion  
- Multi-tenancy / RBAC  
- Fine-tuning embedding/reranking models (unless later approved)  
- Distributed vector DB clustering  
- Document versioning / diff retrieval  
- Non-PDF production ingestion  
- Claiming the production product “is STAIR”  
- Paper parity claims without Level 1 evidence  
- Unbounded agent loops  
- Paid API requirement for core app functionality  

---

## 18. Acceptance Criteria

### 18.1 Track A

| AC ID | Criterion |
|-------|-----------|
| AC-A-01 | Operator can declare reproduction level; level appears on all A reports. |
| AC-A-02 | SearchTome scoring uses official gold when accessible; re-parsed labels not used as primary gold. |
| AC-A-03 | R@1/R@3/nDCG@3 emitted with experiment card; paper numbers not shown as product results. |
| AC-A-04 | UI/API refuses “full/faithful” labeling unless Level 1 checklist passes. |
| AC-A-05 | Conceptual runs cannot be exported as STAIR quality evidence. |

### 18.2 Track B

| AC ID | Criterion |
|-------|-----------|
| AC-B-01 | PDF upload success path indexes content with section/page metadata when parse succeeds. |
| AC-B-02 | ToC failure yields degraded index + low confidence warning; no invented titles. |
| AC-B-03 | Hybrid retrieval returns ranked candidates; outputs not labeled STAIR. |
| AC-B-04 | Non-PDF upload rejected. |

### 18.3 Track C

| AC ID | Criterion |
|-------|-----------|
| AC-C-01 | Agent retry count is finite and configurable; no infinite loop. |
| AC-C-02 | Insufficient evidence path returns structured response without fabricated answer. |
| AC-C-03 | Successful answers include citation fields; server-side enforcement demonstrable. |
| AC-C-04 | Agent-off mode available for ablation. |

### 18.4 Cross-cutting

| AC ID | Criterion |
|-------|-----------|
| AC-X-01 | Core demo path runs without paid external API keys. |
| AC-X-02 | OOM/timeout produces structured error, not ungrounded answer. |
| AC-X-03 | No blended A+C headline score in default reports. |
| AC-X-04 | Hardware profile documented for demo/eval runs. |
| AC-X-05 | Prompt-injection sample (policy override in PDF text) does not disable citations. |

Numeric performance ACs remain **provisional** and are added only after baselines.

---

## 19. Dependencies and Constraints

### 19.1 Dependencies

| Dependency | Notes |
|------------|-------|
| `01_PROJECT_VISION.md` v1.2 | Normative product baseline |
| SearchTome official release | Required for publication-style A scores `[ASSUMPTION-V1]` |
| Local model weights (answer, embed, rerank, judge, A generative model) | Specific IDs unresolved |
| PDF parsing libraries | Candidates only |
| Optional free T4-class compute | For A training/eval `[ASSUMPTION-V9]`[ASSUMPTION-V13] |
| Future docs | Architecture, eval plan, API spec, risk register — not created in this pass |

### 19.2 Constraints (binding)

- A ≠ B ≠ C pipelines/claims  
- Official SearchTome gold for A primary eval  
- No paid APIs for core app  
- Local open-weight judge default  
- PDF-only v1 ingestion  
- Hardware profiles respected; 24 GB optional  
- Provisional metrics until baselines  
- No invented resolutions of vision §13 open decisions  

### 19.3 Directional tech (non-binding pins)

FastAPI, React+TS, Qdrant-or-equivalent, HF Transformers, LangGraph-style graphs — compatibility analysis still required `[ASSUMPTION-V11]`.

---

## 20. Open Questions and Unresolved Decisions

Carried forward from vision §13. **PRD does not resolve these.**

| # | Unresolved decision | Blocks |
|---|---------------------|--------|
| UQ-01 | Single service binary vs separate A vs B/C codepaths | Packaging, API layout |
| UQ-02 | Whether production B calls STAIR-style generative leaf selector | B architecture |
| UQ-03 | Near-term Category A delivery level (Full / Partial / Conceptual) | A MVP depth |
| UQ-04 | A base model under T4/low-VRAM for Level 1 vs Level 2 proxy | A training plan |
| UQ-05 | Constrained decoding implementation mechanism | A Level 1/2 fidelity |
| UQ-06 | Embedding model selection | B quality/VRAM |
| UQ-07 | Cross-encoder reranker selection | B quality/VRAM |
| UQ-08 | BM25 standalone vs native sparse | B indexing |
| UQ-09 | Local open-weight **answer** model class per hardware profile | C generation |
| UQ-10 | Local open-weight **judge** model class/version | Default eval |
| UQ-11 | Custom gold methodology for page + evidence-support labels | Citation ACs numeric |
| UQ-12 | Multi-hop benchmark selection and PDF-section applicability | C eval stream |
| UQ-13 | Exact default agent retry count and per-stage timeouts | C runtime config |
| UQ-14 | Upload size/page limits and malware-scanning requirement | Security hardening |
| UQ-15 | Dynamic ToC induction in any v1 milestone? | B scope creep |
| UQ-16 | Clean-room A reimplementation vs public STAIR/reference code | A engineering |
| UQ-17 | Concrete B-on-SearchTome adapter design (if probes pursued) | Optional eval |

### PRD-level working assumptions (explicit; not decisions)

| ID | Statement |
|----|-----------|
| PRD-ASSUMPTION-A1 | Scheduling may assume Partial A until UQ-03 locks — claims must still match actual declared level. |
| PRD-ASSUMPTION-SEC1 | MVP operates under single-operator/local trust (no RBAC). |
| PRD-ASSUMPTION-MVP1 | B+C production demo is the primary user-facing MVP; A is mandatory research capability but may ship at Conceptual if hardware blocks Partial/Full. |

---

## 21. Traceability Matrix (PRD ↔ Vision)

| PRD item | Vision section(s) |
|----------|-------------------|
| Product naming / naming rule | Header, §2, CL-17 |
| Problem / differentiators | §1, §6 |
| Track A four pillars + levels | §3.1–3.5, §7 |
| SearchTome official gold policy | §3.6, §11 |
| Paper results non-attribution | §3.4, §4.2, §12 |
| Track B hybrid structure-aware IR | §5.1 B, §7, §7.1 |
| Track C agentic verification | §5.1 C, §7, §10.1 |
| PDF-only v1 ingestion | §5.3, §10.2 |
| Provisional metrics + baseline-first | §4.2, §12 |
| Citation metric IDs | §4.2 citation table |
| Eval streams + no blended score | §11 |
| Judge / no-paid-API policy | §10.6, §10.7 |
| Upload security / parse failure / injection / resources | §10.2–10.5 |
| Hardware profiles | §9 |
| Out of scope | §5.2 |
| Success / acceptance alignment | §12 |
| Unresolved decisions UQ-01–17 | §13 |
| Assumptions V1–V14 | §14 |
| Directional stack | §8 |
| FR-S-006 separate pipelines | §7.1 |
| MVP vs deferred | §5.1, §12, §13 (level TBD) |

### Requirements → Vision (summary)

| Requirement family | Primary vision anchors |
|--------------------|------------------------|
| FR-A-* | §3, §4.1 A, §5.1 A, §11 A |
| FR-B-* | §5.1 B, §7 B, §10.3 |
| FR-C-* | §5.1 C, §10.1, §12.3 |
| FR-I-* | §5.3, §10.2–10.3 |
| FR-R-* | §6, §10.4–10.6 |
| FR-CIT-* | §4.2 citation metrics |
| FR-E-* | §10.7, §11 |
| FR-SEC-* | §10.2, §10.4 |
| FR-HW-* | §9 |
| NFR-* | §4.2, §10, §12 |

---

## Appendix A — Short PRD Creation Report

| Item | Detail |
|------|--------|
| **Baseline read** | `01_PROJECT_VISION.md` v1.2 (complete); `01_VISION_REVISION_REPORT.md`; `01_VISION_AUDIT_REPORT.md` |
| **Method** | Extracted binding policies (naming, A levels, gold, judge, hardware, PDF, provisional metrics); mapped to FR/NFR/AC; copied unresolved list without resolving |
| **Excluded** | Application code; dependency installs; edits to vision/reports; creation of docs beyond this file |
| **Invented architecture?** | **No.** UQ-01–17 remain open; directional stack remains non-pinned |
| **MVP stance** | B+C user-facing demo + claim-safe A harness; A level not locked (PRD-ASSUMPTION-A1/MVP1 explicit) |

---

## Appendix B — Consistency Audit (PRD vs Vision v1.2)

### B.1 Checks performed

| Check | Result |
|-------|--------|
| A/B/C not merged into one STAIR pipeline | **Pass** (FR-S-006, §§7–9) |
| STAIR vs extensions distinction | **Pass** |
| No paper parity without evidence | **Pass** (FR-A-011/012, AC-A-04) |
| Official SearchTome gold for A | **Pass** (FR-A-006–010, §13 eval) |
| No paid APIs for core app | **Pass** (FR-S-001, NFR-001) |
| Local open-weight eval default | **Pass** (FR-E-002, NFR-011) |
| Provisional performance targets | **Pass** (NFR-002/003) |
| PDF v1 only | **Pass** (FR-B-001, FR-I-001) |
| Hardware profiles | **Pass** (§15) |
| Unresolved decisions not silently closed | **Pass** (§20) |
| Naming rule | **Pass** |

### B.2 Blocking issues

**None identified** that contradict vision v1.2 binding rules.

### B.3 Non-blocking notes / residual risks

1. Vision status remains “Pending Stakeholder Review”; PRD inherits that uncertainty — freeze both together.  
2. UQ-03 (A level) and UQ-09/10 (answer/judge models) will gate implementation sequencing — tracked, not decided.  
3. Exact sufficiency algorithm for FR-C-003 left open by design (belongs in agent workflow / research foundation later).  
4. Upload numeric limits (UQ-14) needed before production hardening tests.

### B.4 Audit verdict

**PRD v1.0 is consistent with `01_PROJECT_VISION.md` v1.2** for development preparation, subject to stakeholder approval of both documents and explicit future resolution of UQ-01–17.

---

## Appendix C — Requirements Traceability Summary (Deliverable Compact View)

- **Vision policies → PRD sections 5–15, 17–19**  
- **Vision §13 open decisions → PRD §20 (UQ-01–17)**  
- **Vision §14 assumptions → `[ASSUMPTION-Vn]` tags throughout**  
- **Full matrix → §21**

---

## Appendix D — Unresolved Decisions List (Deliverable Compact View)

See **§20** (UQ-01 through UQ-17) plus PRD-ASSUMPTION-A1, SEC1, MVP1.

---

*Document Version: 1.0 | Status: Draft — Pending Stakeholder Approval | Baseline: 01_PROJECT_VISION.md v1.2*

**STOP.** Do not create `03_RESEARCH_FOUNDATION.md` until explicit approval.
