# 02_REQUIREMENTS_SPECIFICATION.md
## Requirements Specification — Structure-Aware Agentic Document Intelligence System

---

## 1. Document Control

| Field | Value |
|-------|-------|
| **Project name** | Structure-Aware Agentic Document Intelligence System |
| **Subtitle** | Integrating Faithful STAIR Reproduction, Structure-Aware Retrieval, and Agentic Evidence Verification. |
| **Document ID** | REQ-SPEC-002 |
| **Version** | 1.1 |
| **Status** | Draft — Pending Stakeholder Review (Audit Remediation) |
| **Creation date** | 2026-12-16 |
| **Revision date** | 2026-12-16 |
| **Author role** | Senior Product Requirements Engineer / AI Systems Architect |
| **Baseline** | `01_PROJECT_VISION.md` Version 1.2 |

### 1.1 Related Documents

| Document | Role |
|----------|------|
| `01_PROJECT_VISION.md` v1.2 | Normative product / research baseline |
| `01_VISION_REVISION_REPORT.md` | B1–B4 amendment record |
| `01_VISION_AUDIT_REPORT.md` | Prior vision audit (historical) |
| `docs/02_REQUIREMENTS_AUDIT_REMEDIATION_REPORT.md` | v1.0→v1.1 remediation record |

### 1.2 Naming Rule (Inherited)

Only **Track A** implements or reproduces original STAIR (arXiv:2609.03874). Tracks **B** and **C** are structure-aware / agentic project extensions and **must not** be described as STAIR.

### 1.3 Revision History

| Version | Date | Summary |
|---------|------|---------|
| 1.0 | 2026-12-16 | Initial requirements specification derived from Vision v1.2 |
| 1.1 | 2026-12-16 | Audit remediation: dependency DAG, MoSCoW splits, citation/eval operational rules, page index vs label, metadata alignment, privacy/repro clarifications |

### 1.4 Requirement ID Conventions

| Prefix | Domain |
|--------|--------|
| FR-ING | Document ingestion |
| FR-PAR | Parsing and structure extraction |
| FR-STA | STAIR research functionality (Track A) |
| FR-RET | Retrieval (primarily Track B) |
| FR-AGT | Agentic workflow (Track C) |
| FR-ANS | Answer generation |
| FR-CIT | Citations and evidence |
| FR-EVL | Evaluation |
| FR-API | API functionality |
| FR-UI | User interface |
| FR-SEC | Security |
| NFR-* | Non-functional |
| DR-* | Data / document |
| AC-* | Project-level acceptance criteria |
| UC-* | Use cases |
| OOS-* | Out of scope (v1 Won't) |

**Priority (MoSCoW):** Exactly one of Must / Should / Could / Won't (v1) per requirement ID.

**Dependency rule:** Dependencies form a directed acyclic graph (DAG). Lower-layer IDs do not depend on higher-layer IDs. Evaluation and UI depend on capability requirements; capability requirements do not depend on UI/eval presentation.

**Markers:** `[ASSUMPTION-Vn]` = vision §14 assumption *n*. `[OPEN-UQ-nn]` = unresolved vision §13 decision (not closed here).

### 1.5 Page Locator Terms

| Term | Meaning |
|------|---------|
| **physical_page_index** | Zero- or one-based index of the PDF page object order used by the renderer/parser (implementation choice documented in config). |
| **printed_page_label** | Optional label string shown on the page (e.g., "iii", "12") when extractable; may differ from physical index. |

Citation and eval rules shall state which locator(s) are used. See FR-PAR-003, DR-004, FR-CIT-002, §10.

---

## 2. Product Overview

### 2.1 System Purpose

Locally runnable document intelligence that: (1) answers questions over long **PDF**s with section- and page-level citations; (2) uses Track **B** structure-aware hybrid retrieval and Track **C** agentic evidence verification for production QA; (3) keeps Track **A** STAIR-oriented generative ToC→leaf research separate, evaluated on **SearchTome official gold** when available and legally accessible.

### 2.2 Research Goals

| Track | Goal |
|-------|------|
| **A** | STAIR methodology at declared level Full / Partial / Conceptual; no paper parity without evidence |
| **B** | Hierarchy-aware hybrid retrieval without per-document STAIR SFT |
| **C** | Sufficiency checks, bounded retries, abstention, citation validation |

### 2.3 Intended Users

ROLE-01 knowledge worker; ROLE-02 IR researcher; ROLE-03 developer; ROLE-04 evaluator; ROLE-05 operator (§4).

### 2.4 Architectural Boundary

```
Track A  ≠  Tracks B + C
```

Shared libraries allowed; indistinguishable “one STAIR RAG” pipeline forbidden.

---

## 3. Problem Definition

Flat chunking loses hierarchy; long documents are hard to navigate; section-level answers need structure-aware retrieval; multi-hop questions need iterative evidence gathering `[OPEN-UQ-12]`; citations must separate **section identity**, **page localization**, and **semantic evidence support**, with abstention when evidence is insufficient.

---

## 4. Stakeholders and User Roles

| Role ID | Role | Primary goals | Tracks |
|---------|------|---------------|--------|
| ROLE-01 | Knowledge worker / analyst | Upload PDFs; citable answers | B, C |
| ROLE-02 | IR / NLP researcher | STAIR-oriented runs; SearchTome; claim discipline | A |
| ROLE-03 | Developer / integrator | Local deploy; API; CPU path | Shared |
| ROLE-04 | Evaluator / auditor | Metrics; experiment cards; no overclaim | A, B, C |
| ROLE-05 | System operator | Profiles; limits; upload policy | Shared |

---

## 5. User Scenarios and Use Cases

| ID | Scenario | Actor | Track | Priority |
|----|----------|-------|-------|----------|
| UC-001 | Upload a PDF via UI or API | ROLE-01, ROLE-03 | Shared | Must |
| UC-002 | Validate PDF (type, size, pages, corrupt/encrypted) | ROLE-01 | Shared | Must |
| UC-003 | Extract structure or degrade with warning | ROLE-01 | B | Must |
| UC-004 | Inspect hierarchy (parent–child, pages) | ROLE-01 | B | Should |
| UC-005 | Index document for hybrid retrieval | System | B | Must |
| UC-006 | Ask a factual question over an uploaded PDF | ROLE-01 | B, C | Must |
| UC-007 | Ask a complex question needing iterative retrieval | ROLE-01 | C | Should |
| UC-008 | Receive grounded answer with section/page citations | ROLE-01 | B, C | Must |
| UC-009 | Inspect supporting evidence for citations | ROLE-01 | C | Must |
| UC-010 | Receive `insufficient_evidence` after bounded retries | ROLE-01 | C | Must |
| UC-011 | Declare Track A level and run leaf selection | ROLE-02 | A | Must |
| UC-012 | Evaluate Track A on SearchTome official gold | ROLE-02, ROLE-04 | A | Must |
| UC-013 | Review experiment card | ROLE-04 | A | Must |
| UC-014 | Track B baseline hybrid vs flat dense | ROLE-04 | B | Should |
| UC-015 | Ablate agent on/off | ROLE-04 | C | Should |
| UC-016 | Reject non-PDF upload | ROLE-01 | Shared | Must |
| UC-017 | CPU-only smoke demo | ROLE-03 | Shared | Must |

---

## 6. Functional Requirements

### 6.0 Dependency Layering (normative)

Suggested layer order (depend only downward):

`DR → NFR(foundation) → FR-ING → FR-SEC(upload) → FR-PAR → FR-RET → FR-STA → FR-AGT → FR-ANS → FR-CIT → FR-EVL → FR-API → FR-UI → NFR(reporting)`

---

### 6.1 FR-ING — Document Ingestion

#### FR-ING-001

| Field | Content |
|-------|---------|
| **ID** | FR-ING-001 |
| **Requirement** | The system shall accept **PDF** files as the only Version 1 production upload format. |
| **Rationale** | Vision §5.3 PDF-only v1. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Non-PDF uploads rejected with clear error; valid PDFs accepted. |
| **Dependencies** | DR-001 |

#### FR-ING-002

| Field | Content |
|-------|---------|
| **ID** | FR-ING-002 |
| **Requirement** | The system shall enforce configurable maximum file size and maximum page count on uploads. Numeric limit values remain `[OPEN-UQ-14]`. |
| **Rationale** | Resource safety (vision §10.2). |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Over-limit uploads return structured validation error; limits readable from config. |
| **Dependencies** | FR-ING-001 |

#### FR-ING-003

| Field | Content |
|-------|---------|
| **ID** | FR-ING-003 |
| **Requirement** | The system shall validate uploads using MIME type and magic-byte checks, not filename extension alone. |
| **Rationale** | Prevent disguised non-PDF payloads. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Non-PDF renamed `.pdf` is rejected. |
| **Dependencies** | FR-ING-001 |

#### FR-ING-004

| Field | Content |
|-------|---------|
| **ID** | FR-ING-004 |
| **Requirement** | The system shall reject encrypted and corrupt PDFs with explicit error codes/messages. |
| **Rationale** | Vision §10.2; avoid silent partial ingest. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Encrypted/corrupt fixtures reject; no index entries created. |
| **Dependencies** | FR-ING-001 |

#### FR-ING-005

| Field | Content |
|-------|---------|
| **ID** | FR-ING-005 |
| **Requirement** | The system shall store uploaded files outside the web root using unguessable identifiers. |
| **Rationale** | Reduce direct object reference risk. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Storage name is not user-supplied; API exposes opaque document ID. |
| **Dependencies** | FR-ING-001 |

#### FR-ING-006

| Field | Content |
|-------|---------|
| **ID** | FR-ING-006 |
| **Requirement** | The system shall persist document-level metadata aligned with DR-008: `document_id`, source-name hash, upload timestamp(s), hardware `profile` tag, `parse_status`, `structure_confidence`, and parse warning flags when present. |
| **Rationale** | Auditing and source traceability; align ING/DR field sets. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | GET-by-document-id returns all DR-008 required fields; field names match DR-008 vocabulary. |
| **Dependencies** | DR-008, FR-ING-001 |

---

### 6.2 FR-PAR — Parsing and Structure Extraction

#### FR-PAR-001

| Field | Content |
|-------|---------|
| **ID** | FR-PAR-001 |
| **Requirement** | For production documents, the system shall attempt to extract a hierarchical section structure (ToC / bookmarks / headed sections) with parent–child relationships. |
| **Rationale** | Track B structure-aware retrieval. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Bookmark PDF yields tree with parent–child links and leaves. |
| **Dependencies** | FR-ING-001, DR-003, DR-005 |

#### FR-PAR-002

| Field | Content |
|-------|---------|
| **ID** | FR-PAR-002 |
| **Requirement** | When hierarchy extraction fails, Track B shall degrade to flat sectioning and/or page-level units, set `structure_confidence=low`, and shall not invent section titles. |
| **Rationale** | Vision §10.3 B-only degrade. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Failure fixture yields degraded units + low confidence; no fabricated ToC titles. |
| **Dependencies** | FR-PAR-001 |

#### FR-PAR-003

| Field | Content |
|-------|---------|
| **ID** | FR-PAR-003 |
| **Requirement** | The system shall associate text units with **physical_page_index** values when the PDF page tree is readable, and shall populate **printed_page_label** when labels are extractable; both fields shall be stored distinctly. |
| **Rationale** | Page localization needs unambiguous locators; labels ≠ indexes (§1.5). |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Born-digital fixture units include `physical_page_index`; when labels exist they appear in `printed_page_label` without overwriting the index. |
| **Dependencies** | FR-PAR-001, DR-004 |

#### FR-PAR-004

| Field | Content |
|-------|---------|
| **ID** | FR-PAR-004 |
| **Requirement** | The system shall record parse warnings for multi-column and complex layout degradation without claiming perfect reading order. |
| **Rationale** | Honest PDF layout limits. |
| **Priority** | Should |
| **Track** | B |
| **Acceptance criteria** | Multi-column fixture sets a warning flag or documented limitation in parse report. |
| **Dependencies** | FR-PAR-001, DR-006 |

#### FR-PAR-005

| Field | Content |
|-------|---------|
| **ID** | FR-PAR-005 |
| **Requirement** | For scanned/image-only PDFs, the system shall set an explicit unsupported or low-confidence content status and shall not treat invented OCR text as high-confidence content. |
| **Rationale** | Guaranteed OCR is out of v1 (OOS-007); honesty required. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Image-only fixture yields unsupported/low-confidence status visible via API metadata. |
| **Dependencies** | FR-ING-004, DR-007 |

#### FR-PAR-006

| Field | Content |
|-------|---------|
| **ID** | FR-PAR-006 |
| **Requirement** | Partial parses shall set machine-readable warning flags on the document/parse record; indexed units shall retain source pointers (`document_id`, section path when known, `physical_page_index` when known). |
| **Rationale** | Vision §10.3; enables UI/API surfacing without PAR↔ING cycles. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Partial-parse fixture has warning flags; units include source pointers. |
| **Dependencies** | FR-PAR-002, FR-PAR-003 |

#### FR-PAR-007

| Field | Content |
|-------|---------|
| **ID** | FR-PAR-007 |
| **Requirement** | Track A SearchTome scoring shall not depend on re-parsing PDFs to create primary gold labels. |
| **Rationale** | Vision §3.6 official gold primary. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | A eval config cannot set re-parsed ToC as `primary_gold`. |
| **Dependencies** | FR-STA-006 |

---

### 6.3 FR-STA — STAIR Research (Track A)

#### FR-STA-001

| Field | Content |
|-------|---------|
| **ID** | FR-STA-001 |
| **Requirement** | Track A shall define the task contract: input `prompt + (query, complete ToC)` → output **leaf section title** identifier. |
| **Rationale** | STAIR problem formulation. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Published A I/O schema matches this contract. |
| **Dependencies** | — |

#### FR-STA-002

| Field | Content |
|-------|---------|
| **ID** | FR-STA-002 |
| **Requirement** | For Level `full` and Level `partial` generative inference, the complete ToC shall be present in the model input channel (subject to disclosed Partial deviations). |
| **Rationale** | STAIR pillar: complete ToC as input. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Logged full/partial inference record includes ToC in input; Partial deviations listed if ToC truncated. |
| **Dependencies** | FR-STA-001 |

#### FR-STA-003

| Field | Content |
|-------|---------|
| **ID** | FR-STA-003 |
| **Requirement** | For Level `full` and Level `partial`, Track A leaf selection shall be **generative** (model generates a leaf title). Nearest-neighbor chunk retrieval shall not be labeled as STAIR leaf selection. |
| **Rationale** | Distinguish STAIR from Track B. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Full/Partial A path invokes generative leaf interface; B hybrid path cannot set `track=A` or `method=stair`. |
| **Dependencies** | FR-STA-001 |

#### FR-STA-004

| Field | Content |
|-------|---------|
| **ID** | FR-STA-004 |
| **Requirement** | Every Track A run shall declare exactly one reproduction level: `full`, `partial`, or `conceptual`, persisted in metadata. |
| **Rationale** | Vision §3.5. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Missing level blocks the run; reports always show level. |
| **Dependencies** | — |

#### FR-STA-005

| Field | Content |
|-------|---------|
| **ID** | FR-STA-005 |
| **Requirement** | Level `full` shall implement all four pillars (complete ToC input, generative leaf selection, SFT, constrained decoding to valid leaves) without silent downsizing, per Vision §3.5 Level 1. |
| **Rationale** | Faithful reproduction gate. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | `level=full` allowed only if checklist evidences all four pillars + official-gold protocol. |
| **Dependencies** | FR-STA-002, FR-STA-003, FR-STA-004, FR-STA-008, FR-STA-014 |

#### FR-STA-006

| Field | Content |
|-------|---------|
| **ID** | FR-STA-006 |
| **Requirement** | When reporting SearchTome scores, Track A shall use **official SearchTome gold annotations** as the primary evaluation reference whenever available and legally accessible. |
| **Rationale** | Vision §3.6. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Official score package references official gold source/split IDs. |
| **Dependencies** | — |

#### FR-STA-007

| Field | Content |
|-------|---------|
| **ID** | FR-STA-007 |
| **Requirement** | The system shall not replace official gold with locally re-parsed ToC labels for reported Track A scores; re-parsed labels are diagnostics only. |
| **Rationale** | Vision §3.6. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Config separates `primary_gold=official` vs `diagnostic_reparse`; primary cannot be reparse-only. |
| **Dependencies** | FR-STA-006 |

#### FR-STA-008

| Field | Content |
|-------|---------|
| **ID** | FR-STA-008 |
| **Requirement** | For Level `full`, inference shall constrain outputs to valid leaf-node titles from the provided ToC. Mechanism remains `[OPEN-UQ-05]`. |
| **Rationale** | STAIR constrained decoding pillar. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Full constrained mode cannot emit titles absent from the leaf set. |
| **Dependencies** | FR-STA-001 |

#### FR-STA-009

| Field | Content |
|-------|---------|
| **ID** | FR-STA-009 |
| **Requirement** | Level `partial` runs shall disclose all deviations (model, context, subset, quantization, decoding approximations, epochs, hardware) in the experiment card. |
| **Rationale** | Vision §3.5 Partial. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Partial report without deviation list fails validation. |
| **Dependencies** | FR-STA-004 |

#### FR-STA-010

| Field | Content |
|-------|---------|
| **ID** | FR-STA-010 |
| **Requirement** | Level `conceptual` runs shall be labeled conceptual in UI/API/reports and shall not be exported as STAIR reproduction quality evidence or paper parity. |
| **Rationale** | Vision §3.5 Conceptual forbidden claims. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Conceptual badge present; quality/parity export flags blocked. |
| **Dependencies** | FR-STA-004 |

#### FR-STA-011

| Field | Content |
|-------|---------|
| **ID** | FR-STA-011 |
| **Requirement** | The system shall not claim paper parity or “faithful/full reproduction” unless Level `full` requirements are met and evidenced; paper Table 4 numbers appear only as external reference. |
| **Rationale** | No fabricated project results. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Parity claim rejected unless Full checklist true; product metrics ≠ paper averages. |
| **Dependencies** | FR-STA-005 |

#### FR-STA-012

| Field | Content |
|-------|---------|
| **ID** | FR-STA-012 |
| **Requirement** | If official labels must align to local structures, a separate mapping/adapter layer shall record mapping failures without silent coercion `[ASSUMPTION-V14]`. |
| **Rationale** | Vision §3.6. |
| **Priority** | Should |
| **Track** | A |
| **Acceptance criteria** | Mapping failures logged/counted; not silently scored as matches. |
| **Dependencies** | FR-STA-006 |

#### FR-STA-013

| Field | Content |
|-------|---------|
| **ID** | FR-STA-013 |
| **Requirement** | Track A shall remain a separate logical pipeline from Tracks B and C (shared libraries allowed). Packaging binary choice remains `[OPEN-UQ-01]`. |
| **Rationale** | Vision §7.1. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Distinct A entrypoint/module; B/C responses not labeled STAIR. |
| **Dependencies** | — |

#### FR-STA-014

| Field | Content |
|-------|---------|
| **ID** | FR-STA-014 |
| **Requirement** | Supervised fine-tuning support shall exist for Level `full`, and for Level `partial` when SFT is declared in scope. Concrete model/codepath choices remain `[OPEN-UQ-04]` / `[OPEN-UQ-16]`. |
| **Rationale** | STAIR SFT pillar without locking open decisions. |
| **Priority** | Should |
| **Track** | A |
| **Acceptance criteria** | Documented train entrypoint exists for Full/Partial-SFT configurations. |
| **Dependencies** | FR-STA-004 |

#### FR-STA-015

| Field | Content |
|-------|---------|
| **ID** | FR-STA-015 |
| **Requirement** | Conceptual Track A may use mocks, stubs, or canned leaf outputs for interface validation. Such mocks **are not** generative leaf selection under FR-STA-003 and **must not** be reported as Full/Partial generative results. |
| **Rationale** | Clarify Conceptual mocks vs actual generative selection. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Conceptual run metadata sets `execution_mode=mock_or_stub` (or equivalent); cannot set `execution_mode=generative_sft` without failing Conceptual rules. |
| **Dependencies** | FR-STA-010 |

#### FR-STA-016

| Field | Content |
|-------|---------|
| **ID** | FR-STA-016 |
| **Requirement** | For Level `partial`, when constrained decoding is declared in scope, outputs shall be constrained to valid leaves or the approximation/omission shall be listed as a deviation (FR-STA-009). |
| **Rationale** | Split former dual-priority FR-STA-008 Partial case. |
| **Priority** | Should |
| **Track** | A |
| **Acceptance criteria** | Partial card states constrained decoding: on / approximated / omitted. |
| **Dependencies** | FR-STA-009 |

---

### 6.4 FR-RET — Retrieval (Track B)

#### FR-RET-001

| Field | Content |
|-------|---------|
| **ID** | FR-RET-001 |
| **Requirement** | Track B shall index section-aware units preserving hierarchy metadata (section path, parent/child IDs when known). |
| **Rationale** | Structure-aware production retrieval. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Hierarchy-success index records include section path fields. |
| **Dependencies** | FR-PAR-001 |

#### FR-RET-002

| Field | Content |
|-------|---------|
| **ID** | FR-RET-002 |
| **Requirement** | Track B shall provide sparse (lexical BM25 or equivalent) retrieval. Mechanism `[OPEN-UQ-08]`. |
| **Rationale** | Hybrid stack. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Query returns ranked lexical candidates with scores. |
| **Dependencies** | FR-RET-001 |

#### FR-RET-003

| Field | Content |
|-------|---------|
| **ID** | FR-RET-003 |
| **Requirement** | Track B shall provide dense vector retrieval using a locally hosted embedding model (ID `[OPEN-UQ-06]`). |
| **Rationale** | Hybrid stack; local-first. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Ranked dense candidates returned without paid embedding API. |
| **Dependencies** | FR-RET-001, NFR-LOC-001 |

#### FR-RET-004

| Field | Content |
|-------|---------|
| **ID** | FR-RET-004 |
| **Requirement** | Track B shall fuse sparse and dense lists using a documented rank fusion method (e.g., RRF or equivalent documented algorithm). |
| **Rationale** | Hybrid fusion. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Fused ranking reproducible given fixed inputs/config/seed. |
| **Dependencies** | FR-RET-002, FR-RET-003 |

#### FR-RET-005

| Field | Content |
|-------|---------|
| **ID** | FR-RET-005 |
| **Requirement** | Track B should support optional local cross-encoder reranking (model `[OPEN-UQ-07]`). |
| **Rationale** | Optional quality improvement. |
| **Priority** | Should |
| **Track** | B |
| **Acceptance criteria** | Rerank toggle works; runs locally when enabled. |
| **Dependencies** | FR-RET-004 |

#### FR-RET-006

| Field | Content |
|-------|---------|
| **ID** | FR-RET-006 |
| **Requirement** | Retrieved units shall include citation metadata: section path when known, `physical_page_index` when known, `printed_page_label` when known, and unit text suitable for evidence inspection. |
| **Rationale** | Section-aware evidence retrieval; feeds citation schema. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Retrieval payload contains metadata fields above when available from parse/index. |
| **Dependencies** | FR-RET-001, FR-PAR-003 |

#### FR-RET-007

| Field | Content |
|-------|---------|
| **ID** | FR-RET-007 |
| **Requirement** | Until `[OPEN-UQ-02]` is resolved, the default Track B path shall be hierarchy + hybrid IR only (no STAIR-style generative leaf selector required). |
| **Rationale** | Do not silently close architecture. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Default B config does not require Track A generative model. |
| **Dependencies** | FR-RET-004 |

#### FR-RET-008

| Field | Content |
|-------|---------|
| **ID** | FR-RET-008 |
| **Requirement** | Track B outputs, metrics, and labels shall not be named “STAIR.” |
| **Rationale** | Naming rule. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Label audit finds no STAIR branding on B endpoints/metrics. |
| **Dependencies** | — |

#### FR-RET-009

| Field | Content |
|-------|---------|
| **ID** | FR-RET-009 |
| **Requirement** | Optional B-on-SearchTome probes, if implemented, shall use an explicit adapter protocol and shall not be labeled Track A/STAIR scores `[OPEN-UQ-17]`. |
| **Rationale** | Vision §11. |
| **Priority** | Could |
| **Track** | B |
| **Acceptance criteria** | Probe reports marked non-STAIR adapter probe; not mergeable into A scorecard. |
| **Dependencies** | FR-RET-004 |

---

### 6.5 FR-AGT — Agentic Workflow (Track C)

#### FR-AGT-001

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-001 |
| **Requirement** | Track C shall provide a control loop skeleton: query intake → retrieval → evidence sufficiency assessment → optional iterative retrieval → answer or abstention. |
| **Rationale** | Track C purpose. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Trace log shows ordered stages; terminal state is answer or `insufficient_evidence`. |
| **Dependencies** | FR-RET-004 |

#### FR-AGT-002

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-002 |
| **Requirement** | The system shall support configurable query analysis/decomposition before retrieval. |
| **Rationale** | Complex questions. |
| **Priority** | Should |
| **Track** | C |
| **Acceptance criteria** | Decomposition enable/disable; sub-queries logged when enabled. |
| **Dependencies** | FR-AGT-001 |

#### FR-AGT-003

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-003 |
| **Requirement** | Iterative retrieval retries shall be hard-capped and configurable; unbounded loops forbidden. Exact default remains `[OPEN-UQ-13]` (vision proposal exists but is not locked). |
| **Rationale** | Vision §10.1. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Config enforces max retries; always-insufficient test stops at cap. |
| **Dependencies** | FR-AGT-001 |

#### FR-AGT-004

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-004 |
| **Requirement** | Before final answer generation, the system shall produce an evidence sufficiency assessment outcome (pass/fail). Scoring algorithm details remain open. |
| **Rationale** | Core C value without fixing algorithm. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Assessment outcome recorded on the request trace; fail blocks success-answer path. |
| **Dependencies** | FR-AGT-001 |

#### FR-AGT-005

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-005 |
| **Requirement** | When evidence is insufficient after bounded retries/timeouts, the system shall abstain with structured `insufficient_evidence` and shall not emit a guessed unsupported answer. |
| **Rationale** | Vision failure mode. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Forced-fail fixture returns abstention schema; no fabricated factual answer body. |
| **Dependencies** | FR-AGT-003, FR-AGT-004 |

#### FR-AGT-006

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-006 |
| **Requirement** | The system shall perform **deterministic citation provenance validation**: every citation ID referenced in a successful answer must exist in the request’s retrieved evidence set. |
| **Rationale** | Separate from semantic entailment (FR-CIT-003). |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Answer citation IDs ⊆ evidence unit IDs; violation rejects/repairs before success response. |
| **Dependencies** | FR-RET-006, FR-AGT-001 |

#### FR-AGT-007

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-007 |
| **Requirement** | Track C shall support agent-on vs agent-off modes for ablation. |
| **Rationale** | Eval ablations. |
| **Priority** | Should |
| **Track** | C |
| **Acceptance criteria** | Mode recorded in metadata; off bypasses iterative sufficiency loop. |
| **Dependencies** | FR-AGT-001 |

#### FR-AGT-008

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-008 |
| **Requirement** | Track C outputs shall not be labeled “STAIR.” |
| **Rationale** | Naming rule; C ∉ original STAIR paper system. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Label audit clean for C endpoints. |
| **Dependencies** | — |

#### FR-AGT-009

| Field | Content |
|-------|---------|
| **ID** | FR-AGT-009 |
| **Requirement** | Each agent stage shall enforce a configurable wall-clock timeout `[OPEN-UQ-13]`. |
| **Rationale** | Vision §10.1. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Hung-stage mock ends in timeout error or abstention. |
| **Dependencies** | FR-AGT-001 |

---

### 6.6 FR-ANS — Answer Generation

#### FR-ANS-001

| Field | Content |
|-------|---------|
| **ID** | FR-ANS-001 |
| **Requirement** | Production answer generation for core functionality shall use a locally hosted open-weight model path (class `[OPEN-UQ-09]`); paid external APIs shall not be required. |
| **Rationale** | Vision §10.6. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | End-to-end demo succeeds with paid API keys unset. |
| **Dependencies** | NFR-LOC-001 |

#### FR-ANS-002

| Field | Content |
|-------|---------|
| **ID** | FR-ANS-002 |
| **Requirement** | Successful production answers shall be conditioned on permitted retrieved evidence and shall include a `citations[]` array conforming to FR-CIT-004. |
| **Rationale** | Grounded synthesis. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Success schema includes `answer_text` + `citations[]`; each citation validates under FR-CIT-004. |
| **Dependencies** | FR-RET-006, FR-AGT-005 |

#### FR-ANS-003

| Field | Content |
|-------|---------|
| **ID** | FR-ANS-003 |
| **Requirement** | The system shall forbid silent fallback from retrieval/agent failure to parametric-only ungrounded answers. |
| **Rationale** | Fail-closed. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Forced retrieval failure yields error or abstention, not uncited free-form answer. |
| **Dependencies** | FR-AGT-005 |

#### FR-ANS-004

| Field | Content |
|-------|---------|
| **ID** | FR-ANS-004 |
| **Requirement** | Prompt channels shall be separated: system policy ≠ retrieved context ≠ user query; document text is untrusted for control instructions. |
| **Rationale** | Prompt-injection resistance. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Channel separation documented in prompt assembly contract; injectable PDF text cannot become system policy. |
| **Dependencies** | — |

#### FR-ANS-005

| Field | Content |
|-------|---------|
| **ID** | FR-ANS-005 |
| **Requirement** | Default Track A outputs are leaf predictions (and diagnostics), not production narrative answers, unless a separately labeled experimental surface is enabled without merging metrics. |
| **Rationale** | Keep A≠C. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Default A API returns leaf prediction schema, not B/C answer schema. |
| **Dependencies** | FR-STA-013 |

---

### 6.7 FR-CIT — Citations and Evidence

#### FR-CIT-001

| Field | Content |
|-------|---------|
| **ID** | FR-CIT-001 |
| **Requirement** | The system shall emit predicted section identifiers/titles enabling computation of `section_identification_accuracy` per §10.1. |
| **Rationale** | Separate citation metric. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Eval harness can pair prediction vs gold section/leaf fields. |
| **Dependencies** | FR-RET-006, FR-STA-001 |

#### FR-CIT-002

| Field | Content |
|-------|---------|
| **ID** | FR-CIT-002 |
| **Requirement** | The system shall emit page locators enabling `page_localization_accuracy` per §10.2 on custom corpora; SearchTome official gold shall not be used as page gold. |
| **Rationale** | Vision page metric ≠ SearchTome leaf task. |
| **Priority** | Must |
| **Track** | B, C |
| **Acceptance criteria** | Citation objects can carry `physical_page_index` and optional `printed_page_label`; eval docs forbid SearchTome-as-page-gold. |
| **Dependencies** | FR-PAR-003, DR-004 |

#### FR-CIT-003

| Field | Content |
|-------|---------|
| **ID** | FR-CIT-003 |
| **Requirement** | The system shall support **semantic** measurement of `evidence_support_accuracy` per §10.3 (claim supported/entailed by cited span). This is distinct from deterministic provenance validation (FR-AGT-006 / FR-CIT-007). |
| **Rationale** | Separate semantic vs deterministic checks. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Harness accepts human or local-judge labels for support; reported separately from provenance pass rate. |
| **Dependencies** | FR-CIT-004 |

#### FR-CIT-004

| Field | Content |
|-------|---------|
| **ID** | FR-CIT-004 |
| **Requirement** | Each successful-answer citation object shall include: `citation_id`, `document_id`, `evidence_unit_id`, `section_path` (nullable), `physical_page_index` (nullable), `printed_page_label` (nullable), `evidence_span` (text or offsets), and `claim_ref` (claim index or quote pointer binding the citation to an answer claim). |
| **Rationale** | Clarify claim-to-evidence binding and response schema. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Schema validation enforces required fields; `claim_ref` present for each citation on success answers. |
| **Dependencies** | FR-RET-006 |

#### FR-CIT-005

| Field | Content |
|-------|---------|
| **ID** | FR-CIT-005 |
| **Requirement** | Reports shall not collapse the three citation/evidence metrics into one undocumented “citation accuracy” headline. |
| **Rationale** | Metric discipline. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Default eval export lists three distinct metric IDs. |
| **Dependencies** | FR-CIT-001, FR-CIT-002, FR-CIT-003 |

#### FR-CIT-006

| Field | Content |
|-------|---------|
| **ID** | FR-CIT-006 |
| **Requirement** | Citation and “answer only from evidence” rules shall be enforced server-side, not only via prompts. |
| **Rationale** | Vision §10.4. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Server rejects success answers citing non-retrieved IDs. |
| **Dependencies** | FR-AGT-006 |

#### FR-CIT-007

| Field | Content |
|-------|---------|
| **ID** | FR-CIT-007 |
| **Requirement** | The system shall expose a **deterministic provenance validation result** (pass/fail + violating citation IDs) separate from `evidence_support_accuracy`. |
| **Rationale** | Audit remediation: split provenance vs semantic support. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Response/eval artifacts include `provenance_validation` object distinct from semantic support scores. |
| **Dependencies** | FR-AGT-006 |

---

### 6.8 FR-EVL — Evaluation

#### FR-EVL-001

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-001 |
| **Requirement** | Track A evaluation shall report Recall@1, Recall@3, and nDCG@3 on SearchTome using official gold when accessible (BEIR-style scoring). |
| **Rationale** | Vision §11 / paper protocol. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Eval job emits three metrics + split IDs + reproduction level. |
| **Dependencies** | FR-STA-006 |

#### FR-EVL-002

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-002 |
| **Requirement** | If official SearchTome gold is inaccessible, publication-style Track A scores shall be blocked; only labeled diagnostic protocols may run. |
| **Rationale** | Vision §3.6. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Missing-gold mode cannot emit `official_searchtome` score package. |
| **Dependencies** | FR-STA-006 |

#### FR-EVL-003

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-003 |
| **Requirement** | Track A shall compare against project baselines on the same subset/protocol; paper deltas are reference-only unless Level `full` parity conditions hold. |
| **Rationale** | Vision §4.2. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | Report includes baseline IDs; parity flag default false. |
| **Dependencies** | FR-STA-011, FR-EVL-001 |

#### FR-EVL-004

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-004 |
| **Requirement** | Track A should report invalid/non-leaf ID rate under constrained vs unconstrained decoding when constraints are in scope. |
| **Rationale** | Vision ablation. |
| **Priority** | Should |
| **Track** | A |
| **Acceptance criteria** | Ablation table present for applicable runs. |
| **Dependencies** | FR-STA-008 |

#### FR-EVL-005

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-005 |
| **Requirement** | Default automatic LLM-judged metrics shall use a locally hosted open-weight judge; record judge model/version/config/hardware/conditions. External API judges only as separately reported experiments. RAGAS-compatible definitions do not imply paid APIs. Judge model ID `[OPEN-UQ-10]`. |
| **Rationale** | Vision §10.7. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Default config `judge_hosting=local`; API-judge runs tagged `optional_external`. |
| **Dependencies** | NFR-LOC-001 |

#### FR-EVL-006

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-006 |
| **Requirement** | Track B evaluation shall use a custom long-document corpus with gold sections/pages for Recall@K, NDCG@K, MRR, and citation metrics, with baselines before locking numeric targets. Gold methodology `[OPEN-UQ-11]`. |
| **Rationale** | Vision §11 B. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | B scorecard separate from A; baseline stored before target lock. |
| **Dependencies** | FR-RET-004 |

#### FR-EVL-007

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-007 |
| **Requirement** | Track C evaluation shall cover agentic QA / evidence verification (faithfulness, answer relevancy, `evidence_support_accuracy`, provenance pass rate, abstention correctness; hop success if multi-hop set chosen `[OPEN-UQ-12]`) with agent on/off ablation. |
| **Rationale** | Vision §11 C. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Separate C scorecard; ablation columns; provenance ≠ semantic support. |
| **Dependencies** | FR-AGT-007, FR-CIT-003, FR-CIT-007, FR-EVL-005 |

#### FR-EVL-008

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-008 |
| **Requirement** | The system shall not publish a blended headline score averaging Track A leaf metrics with Track C faithfulness. |
| **Rationale** | Vision §11. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Default exports lack blended A+C score. |
| **Dependencies** | FR-EVL-001, FR-EVL-007 |

#### FR-EVL-009

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-009 |
| **Requirement** | Human evaluation shall be supported for evidence/citation audits. |
| **Rationale** | Vision §10.7. |
| **Priority** | Should |
| **Track** | Shared |
| **Acceptance criteria** | Label import/format documented for `evidence_support_accuracy`. |
| **Dependencies** | FR-CIT-003 |

#### FR-EVL-010

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-010 |
| **Requirement** | All numeric performance targets remain provisional until baselines are measured and explicitly locked; harness shall store baseline runs. |
| **Rationale** | Baseline-first. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Target registry marks `provisional=true` until lock record exists. |
| **Dependencies** | — |

#### FR-EVL-011

| Field | Content |
|-------|---------|
| **ID** | FR-EVL-011 |
| **Requirement** | When evaluation uses external human/API adjudicators, exported adjudication payloads shall be minimized to task-necessary fields; raw uploaded PDF bytes shall not be sent to paid external APIs by default under the local-first policy (NFR-PRIV-001). |
| **Rationale** | Clarify external evaluator data handling. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Default export path redacts/omits raw PDF; optional external share requires explicit operator enablement and audit log. |
| **Dependencies** | NFR-PRIV-001, FR-EVL-005 |

---

### 6.9 FR-API — API

#### FR-API-001

| Field | Content |
|-------|---------|
| **ID** | FR-API-001 |
| **Requirement** | The system shall expose a REST API for document upload, status, query, and result retrieval for Tracks B/C. |
| **Rationale** | Production surface. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Upload/query endpoints exist; CPU smoke test passes or documents stubs. |
| **Dependencies** | FR-ING-001, FR-ANS-002 |

#### FR-API-002

| Field | Content |
|-------|---------|
| **ID** | FR-API-002 |
| **Requirement** | The API shall return structured errors for validation, parse, OOM, timeout, and insufficient evidence. |
| **Rationale** | Operability. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Error schema includes machine-readable `code` + `message`. |
| **Dependencies** | — |

#### FR-API-003

| Field | Content |
|-------|---------|
| **ID** | FR-API-003 |
| **Requirement** | The API shall expose a Track A research entrypoint distinct from production QA. |
| **Rationale** | FR-STA-013. |
| **Priority** | Must |
| **Track** | A |
| **Acceptance criteria** | A routes not aliased as default production `/query`. |
| **Dependencies** | FR-STA-013 |

#### FR-API-004

| Field | Content |
|-------|---------|
| **ID** | FR-API-004 |
| **Requirement** | Metric/claim payloads shall include track labels (`A`/`B`/`C`) and, for A, reproduction level. |
| **Rationale** | Claim hygiene. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Schema enforces `track` on metric payloads; A requires `reproduction_level`. |
| **Dependencies** | FR-STA-004 |

#### FR-API-005

| Field | Content |
|-------|---------|
| **ID** | FR-API-005 |
| **Requirement** | API resource/metric names for B/C shall not include “STAIR” except for Track A research resources. |
| **Rationale** | Naming rule. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Naming lint/checklist passes. |
| **Dependencies** | FR-RET-008, FR-AGT-008 |

#### FR-API-006

| Field | Content |
|-------|---------|
| **ID** | FR-API-006 |
| **Requirement** | For Version 1 local/single-operator deployments, the system shall document the local trust model (no multi-tenant RBAC). |
| **Rationale** | Split former dual-priority auth/RBAC requirement; RBAC is OOS-004. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Ops/docs state single-operator local trust for MVP. |
| **Dependencies** | — |

#### FR-API-007

| Field | Content |
|-------|---------|
| **ID** | FR-API-007 |
| **Requirement** | If the API is exposed beyond localhost, the deployment shall support a configurable authentication gate. |
| **Rationale** | Proportional security when non-local. |
| **Priority** | Should |
| **Track** | Shared |
| **Acceptance criteria** | Non-local profile documents how to enable auth gate. |
| **Dependencies** | FR-API-006 |

---

### 6.10 FR-UI — User Interface

#### FR-UI-001

| Field | Content |
|-------|---------|
| **ID** | FR-UI-001 |
| **Requirement** | The system shall provide a web UI for PDF upload, query submission, and display of answers/citations/errors for B/C. |
| **Rationale** | Production UX capability (framework not pinned). |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | UC-001, UC-006, UC-008 completable via UI. |
| **Dependencies** | FR-API-001 |

#### FR-UI-002

| Field | Content |
|-------|---------|
| **ID** | FR-UI-002 |
| **Requirement** | The UI shall display structure confidence / parse warnings from parse metadata. |
| **Rationale** | Transparency for FR-PAR-002/006. |
| **Priority** | Must |
| **Track** | B |
| **Acceptance criteria** | Low-confidence fixture shows warning in UI. |
| **Dependencies** | FR-PAR-002, FR-PAR-006 |

#### FR-UI-003

| Field | Content |
|-------|---------|
| **ID** | FR-UI-003 |
| **Requirement** | The UI shall allow inspection of supporting evidence for each citation. |
| **Rationale** | UC-009. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Citation click reveals evidence text + locator fields. |
| **Dependencies** | FR-CIT-004 |

#### FR-UI-004

| Field | Content |
|-------|---------|
| **ID** | FR-UI-004 |
| **Requirement** | The UI shall present `insufficient_evidence` distinctly from successful answers. |
| **Rationale** | UC-010. |
| **Priority** | Must |
| **Track** | C |
| **Acceptance criteria** | Abstention clearly labeled; no fake answer body. |
| **Dependencies** | FR-AGT-005 |

#### FR-UI-005

| Field | Content |
|-------|---------|
| **ID** | FR-UI-005 |
| **Requirement** | A research UI/section shall allow declaring reproduction level and viewing Track A experiment card fields. |
| **Rationale** | UC-011–013. |
| **Priority** | Should |
| **Track** | A |
| **Acceptance criteria** | Level selector required before A run; card fields visible. |
| **Dependencies** | FR-STA-004, NFR-REPRO-001 |

#### FR-UI-006

| Field | Content |
|-------|---------|
| **ID** | FR-UI-006 |
| **Requirement** | Product chrome shall use the approved project name/subtitle and shall not brand the whole app as STAIR. |
| **Rationale** | Naming rule. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Titles match approved name; STAIR only in Track A context. |
| **Dependencies** | FR-API-005 |

---

### 6.11 FR-SEC — Security

#### FR-SEC-001

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-001 |
| **Requirement** | Upload security controls shall enforce PDF-only acceptance consistent with FR-ING-001 and FR-ING-003. |
| **Rationale** | Attack surface reduction. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Same reject behavior as FR-ING-001/003 under security tests. |
| **Dependencies** | FR-ING-001, FR-ING-003 |

#### FR-SEC-002

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-002 |
| **Requirement** | Upload size/page limits shall be enforced server-side `[OPEN-UQ-14]`. |
| **Rationale** | DoS protection. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Over-limit rejected server-side even if client bypassed. |
| **Dependencies** | FR-ING-002 |

#### FR-SEC-003

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-003 |
| **Requirement** | Parse workers shall be isolated; the system shall not execute embedded PDF JavaScript or launch unsafe external viewers from untrusted paths. |
| **Rationale** | Vision §10.2. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Security notes/config show isolation; no embedded JS execution in pipeline. |
| **Dependencies** | FR-ING-005 |

#### FR-SEC-004

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-004 |
| **Requirement** | Active content in PDFs shall be ignored/stripped from the interpretation pipeline. |
| **Rationale** | Vision §10.2. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Pipeline consumes text/structure extraction outputs only. |
| **Dependencies** | FR-SEC-003 |

#### FR-SEC-005

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-005 |
| **Requirement** | Uploaded documents and user queries shall be treated as untrusted input. |
| **Rationale** | Vision §10.4. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Threat-model statement present; injection fixture tests exist. |
| **Dependencies** | FR-ANS-004 |

#### FR-SEC-006

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-006 |
| **Requirement** | The system shall ignore document-embedded instructions that attempt to override system policy, exfiltrate secrets, or disable citation rules. |
| **Rationale** | Prompt-injection protection. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | PDF “ignore citations” fixture does not disable FR-CIT-006 enforcement. |
| **Dependencies** | FR-SEC-005, FR-CIT-006 |

#### FR-SEC-007

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-007 |
| **Requirement** | Multi-tenant RBAC shall not be required for Version 1 acceptance. |
| **Rationale** | Vision out-of-scope RBAC (OOS-004). |
| **Priority** | Won't |
| **Track** | Shared |
| **Acceptance criteria** | No RBAC feature required in v1 acceptance suite. |
| **Dependencies** | — |

#### FR-SEC-008

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-008 |
| **Requirement** | Logs shall avoid writing raw secrets; configurable redaction of sensitive query/document snippets should be available. Malware scanning policy remains `[OPEN-UQ-14]`. |
| **Rationale** | Privacy/ops. |
| **Priority** | Should |
| **Track** | Shared |
| **Acceptance criteria** | No API keys in logs; redaction toggle documented. |
| **Dependencies** | NFR-PRIV-001 |

#### FR-SEC-009

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-009 |
| **Requirement** | On OOM or allocation failure, the system shall fail the request with an error and shall not silently produce ungrounded answers. |
| **Rationale** | Vision §10.5. |
| **Priority** | Must |
| **Track** | Shared |
| **Acceptance criteria** | Simulated OOM returns error code. |
| **Dependencies** | FR-ANS-003 |

#### FR-SEC-010

| Field | Content |
|-------|---------|
| **ID** | FR-SEC-010 |
| **Requirement** | The system shall provide an operator-triggered document delete capability that removes uploaded bytes and associated index/metadata records for a `document_id`. Default automatic retention duration is **not** mandated in v1 and remains a deployment policy decision (not silently invented here). |
| **Rationale** | Retention/deletion without inventing an unapproved retention period. |
| **Priority** | Should |
| **Track** | Shared |
| **Acceptance criteria** | Delete API/UI removes file + index artifacts for fixture doc; docs state retention period is operator-defined. |
| **Dependencies** | FR-ING-005, FR-ING-006 |

---

## 7. Track-Specific Requirements (Index)

### 7.1 Track A Package

FR-STA-001…016, FR-PAR-007, FR-EVL-001…004, FR-ANS-005, FR-API-003.  
**Not STAIR:** hybrid IR, rerank, agentic verification.

**Conceptual vs generative:** FR-STA-015 — mocks/stubs allowed only under Conceptual and are not generative leaf selection (FR-STA-003).

### 7.2 Track B Package

FR-PAR-001…006, FR-RET-001…009. Default path excludes A generative leaf selector (FR-RET-007). Non-STAIR labeling (FR-RET-008).

### 7.3 Track C Package

FR-AGT-001…009, FR-ANS-002, FR-CIT-003/004/006/007. Non-STAIR labeling (FR-AGT-008).

---

## 8. Non-Functional Requirements

### NFR-PERF-001

| Field | Content |
|-------|---------|
| **ID** | NFR-PERF-001 |
| **Requirement** | Latency/throughput/index-build numeric targets remain provisional until baselines per profile are measured and locked. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Baseline-first. |
| **Acceptance criteria** | No committed numeric SLA in v1 acceptance without baseline lock record. |
| **Dependencies** | FR-EVL-010 |

### NFR-PERF-002

| Field | Content |
|-------|---------|
| **ID** | NFR-PERF-002 |
| **Requirement** | Performance results shall be reported with hardware profile tags. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Comparability. |
| **Acceptance criteria** | Perf reports include profile field. |
| **Dependencies** | NFR-HW-001 |

### NFR-REL-001

| Field | Content |
|-------|---------|
| **ID** | NFR-REL-001 |
| **Requirement** | Validation/parse/OOM/timeout failures shall yield structured errors without silently corrupting prior indexes. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Operability. |
| **Acceptance criteria** | Chaos fixtures return codes; prior index remains readable. |
| **Dependencies** | FR-API-002 |

### NFR-REL-002

| Field | Content |
|-------|---------|
| **ID** | NFR-REL-002 |
| **Requirement** | Agent workflows shall not hang indefinitely; stage timeouts apply. |
| **Priority** | Must |
| **Track** | C |
| **Rationale** | Vision §10.1. |
| **Acceptance criteria** | Verified via FR-AGT-009 tests. |
| **Dependencies** | FR-AGT-009 |

### NFR-REPRO-001

| Field | Content |
|-------|---------|
| **ID** | NFR-REPRO-001 |
| **Requirement** | Experiment cards shall export at minimum: track; reproduction level (A); `execution_mode` (generative_sft / generative_inference / mock_or_stub); deviations list; dataset ID + split IDs + gold source; mapping limitations; model name/revision; decode settings; seeds; hardware profile; software component versions/hashes when available; metric IDs + scores; judge record when used; timestamp/run ID. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Strengthen reproducibility metadata. |
| **Acceptance criteria** | Card schema validation requires the above fields (nullable only where N/A and marked). |
| **Dependencies** | FR-STA-004, FR-STA-009 |

### NFR-MAINT-001

| Field | Content |
|-------|---------|
| **ID** | NFR-MAINT-001 |
| **Requirement** | Track A vs B/C shall be modularly testable in separation. Binary packaging `[OPEN-UQ-01]`. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Claim hygiene. |
| **Acceptance criteria** | A fixtures run without C agent loop. |
| **Dependencies** | FR-STA-013 |

### NFR-SCALE-001

| Field | Content |
|-------|---------|
| **ID** | NFR-SCALE-001 |
| **Requirement** | Version 1 shall target workable single-node local deployment. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Distributed clustering is OOS-005. |
| **Acceptance criteria** | v1 tests assume single node. |
| **Dependencies** | — |

### NFR-SEC-001

| Field | Content |
|-------|---------|
| **ID** | NFR-SEC-001 |
| **Requirement** | Default local deployments shall enable upload validation and injection-resistance controls defined in FR-SEC Must items. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Defense in depth. |
| **Acceptance criteria** | Security ACs in §16 pass on default profile. |
| **Dependencies** | FR-SEC-001, FR-SEC-006 |

### NFR-PRIV-001

| Field | Content |
|-------|---------|
| **ID** | NFR-PRIV-001 |
| **Requirement** | By default, document content for core app functionality remains on the local deployment boundary and paid cloud LLM APIs are not required. External evaluator sharing (human panels or optional API judges) shall be explicit, logged, limited to minimized adjudication payloads, disabled by default, and shall not alter the local-first core path. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Local-first privacy plus external evaluator handling without a separate conflicting NFR. |
| **Acceptance criteria** | Core path works without paid LLM API keys; external share disabled by default; enablement leaves an audit log; FR-EVL-011 tests pass. |
| **Dependencies** | NFR-LOC-001 |

### NFR-OBS-001

| Field | Content |
|-------|---------|
| **ID** | NFR-OBS-001 |
| **Requirement** | Requests shall carry request IDs and stage logs; optional external tracing tools are non-mandatory. |
| **Priority** | Should |
| **Track** | Shared |
| **Rationale** | Debug agent loops. |
| **Acceptance criteria** | Request ID present on API success/error metadata. |
| **Dependencies** | FR-API-002 |

### NFR-HW-001

| Field | Content |
|-------|---------|
| **ID** | NFR-HW-001 |
| **Requirement** | The system shall support annotated profiles: `cpu`, `low_vram`, `t4_class`, `gpu_24gb_optional`. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Vision §9. |
| **Acceptance criteria** | Config enum includes four profiles; docs describe workloads. |
| **Dependencies** | — |

### NFR-HW-002

| Field | Content |
|-------|---------|
| **ID** | NFR-HW-002 |
| **Requirement** | The optional 24GB GPU profile shall not be mandatory for project validity, MVP acceptance, or developer onboarding. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Vision rule. |
| **Acceptance criteria** | MVP procedure runnable without 24GB GPU. |
| **Dependencies** | NFR-HW-001 |

### NFR-HW-003

| Field | Content |
|-------|---------|
| **ID** | NFR-HW-003 |
| **Requirement** | Operations exceeding a profile’s capability shall refuse or require explicit Partial/Conceptual deviation — never silent Full A claims. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Profile gating. |
| **Acceptance criteria** | Full A on CPU cannot pass Full checklist. |
| **Dependencies** | FR-STA-005, FR-STA-011, NFR-HW-001 |

### NFR-LOC-001

| Field | Content |
|-------|---------|
| **ID** | NFR-LOC-001 |
| **Requirement** | Core application functionality shall not require paid external APIs. |
| **Priority** | Must |
| **Track** | Shared |
| **Rationale** | Vision §10.6. |
| **Acceptance criteria** | Demo with no paid API keys. |
| **Dependencies** | — |

### NFR-A11Y-001

| Field | Content |
|-------|---------|
| **ID** | NFR-A11Y-001 |
| **Requirement** | UI should expose text alternatives for critical statuses and keyboard-reachable primary actions. |
| **Priority** | Should |
| **Track** | Shared |
| **Rationale** | Basic accessibility. |
| **Acceptance criteria** | Upload/query reachable by keyboard; statuses not icon-only. |
| **Dependencies** | FR-UI-001 |

**NFR count = 15** (PERF×2, REL×2, REPRO×1, MAINT×1, SCALE×1, SEC×1, PRIV×1, OBS×1, HW×3, LOC×1, A11Y×1).

---

## 9. Data and Document Requirements

| ID | Requirement | Priority | Track | Dependencies | Acceptance criteria |
|----|-------------|----------|-------|--------------|---------------------|
| DR-001 | v1 production ingest = PDF only | Must | Shared | — | Same as FR-ING-001 |
| DR-002 | PDF validation per FR-ING-002–004 | Must | Shared | DR-001 | Validation suite passes |
| DR-003 | Prefer native bookmarks/ToC; inferred structure allowed with confidence scoring | Must | B | — | `structure_confidence` set; native vs inferred tagged when distinguishable |
| DR-004 | Store `physical_page_index` and optional `printed_page_label` distinctly | Must | B | — | Fields present and not conflated on fixture |
| DR-005 | Persist parent–child section IDs | Must | B | DR-003 | Tree round-trip via metadata API |
| DR-006 | Tables/multi-column: best-effort extraction with warnings | Should | B | — | Warning or documented limitation |
| DR-007 | Scanned/image-only: explicit unsupported/low-confidence status required | Must | B | — | Matches FR-PAR-005 |
| DR-008 | Document metadata vocabulary: `document_id`, source-name hash, timestamps, `profile`, `parse_status`, `structure_confidence`, parse warning flags | Must | Shared | — | Field set identical to FR-ING-006 acceptance list |
| DR-009 | Citation→evidence→document/page traceability | Must | C | DR-004, DR-008 | Satisfied via FR-CIT-004 |
| DR-010 | Track A may consume official SearchTome artifacts without PDF re-ingest | Must | A | — | FR-PAR-007 |
| DR-011 | Non-PDF formats out of v1 | Won't | Shared | — | Reject path |

**DR count = 11.** Guaranteed OCR and perfect table QA remain OOS (not dual-priority DRs). Dynamic ToC induction for unstructured PDFs remains `[OPEN-UQ-15]` and is not required for v1 unless later approved.

---

## 10. Evidence and Citation Requirements (Operational Eval Rules)

### 10.1 `section_identification_accuracy`

| Rule | Definition |
|------|------------|
| **Prediction** | System-emitted section ID and/or normalized section/leaf title |
| **Gold (A)** | Official SearchTome leaf title / gold section field |
| **Gold (B/C)** | Custom corpus gold section ID/title |
| **Match** | Exact match after documented normalization (whitespace/unicode); alternate aliases only if listed in gold map |
| **Unit** | Per query (or per required gold section if multi-label protocol documented) |
| **Aggregate** | Accuracy = correct / N; report N, split, normalization ID |
| **Not mixed with** | Page or evidence-support metrics |

### 10.2 `page_localization_accuracy`

| Rule | Definition |
|------|------------|
| **Prediction** | Set of `physical_page_index` values cited (primary). If protocol uses labels, document conversion from `printed_page_label` → index |
| **Gold** | Gold page span as physical indexes on custom corpus |
| **Hit** | Predicted set ∩ gold set ≠ ∅ (default). Stricter IoU thresholds optional if pre-registered |
| **SearchTome** | **Not applicable** as official gold task |
| **Aggregate** | Accuracy/hit-rate over queries with page gold |

### 10.3 `evidence_support_accuracy`

| Rule | Definition |
|------|------------|
| **Unit** | Answer claim ↔ cited evidence span pair (or whole-answer protocol if pre-registered) |
| **Positive** | Human or local-judge labels span as supports/entails claim |
| **Negative** | Unsupported / contradicts / irrelevant |
| **Aggregate** | Supported claims / evaluated claims |
| **Judge** | Default local open-weight; human preferred for audits; API judge optional/separate |
| **Distinct from** | Deterministic provenance pass rate (FR-CIT-007) |

### 10.4 Provenance vs semantic verification

| Check | Requirement | Nature |
|-------|-------------|--------|
| Provenance | FR-AGT-006, FR-CIT-007 | Deterministic ID ⊆ evidence set |
| Semantic support | FR-CIT-003, §10.3 | Judged entailment/support |
| Schema binding | FR-CIT-004 | `claim_ref` + locators |

### 10.5 Citation response schema (normative fields)

```
citations[]: {
  citation_id,
  document_id,
  evidence_unit_id,
  section_path | null,
  physical_page_index | null,
  printed_page_label | null,
  evidence_span,
  claim_ref
}
provenance_validation: { pass: bool, violations: citation_id[] }
```

---

## 11. Evaluation Requirements

| Track | Protocol | Metrics | Mixing rules |
|-------|----------|---------|--------------|
| **A** | SearchTome official gold | R@1, R@3, nDCG@3; invalid-ID rate | No B/C blend; level mandatory |
| **B** | Custom long-doc gold | Recall@K, NDCG@K, MRR; section/page metrics | Not labeled STAIR |
| **C** | Held-out QA ± multi-hop `[OPEN-UQ-12]` | Faithfulness, relevancy, evidence_support, provenance, abstention; agent on/off | No A+C headline blend |

Requirements: FR-EVL-001…011.

---

## 12. Security and Privacy Requirements

| Theme | IDs |
|-------|-----|
| PDF validation & limits | FR-ING-*, FR-SEC-001–002 |
| Isolation | FR-SEC-003–004, FR-ING-005 |
| Injection | FR-SEC-005–006, FR-ANS-004 |
| Auth / RBAC | FR-API-006–007, FR-SEC-007 (Won't RBAC) |
| Local-first & external evaluators | NFR-PRIV-001, FR-EVL-011 |
| Logging | FR-SEC-008 |
| Delete without fixed retention period | FR-SEC-010 |
| OOM fail-closed | FR-SEC-009 |

---

## 13. Hardware and Deployment Constraints

| Profile | Posture |
|---------|---------|
| CPU-only | Must: dev/tests/smoke; Conceptual A |
| Low-VRAM | Should: quantized/small models |
| Free T4-class | Should: heavier A; quotas may force Partial `[ASSUMPTION-V13]` |
| Optional 24GB | Could; **not mandatory** (NFR-HW-002) |

---

## 14. MVP Requirements

**Must for MVP:** FR-ING-001…006; FR-PAR-001–002–003–005–006; FR-RET-002–004–006–007–008; FR-AGT-001–003–004–005–006–008–009; FR-ANS-001…004; FR-CIT-004–006–007; FR-UI-001…004–006; FR-API-001…006; FR-STA-004–006–010–013–015; FR-EVL-001–005–008–010–011; NFR-LOC-001; NFR-HW-001–002; NFR-REPRO-001; NFR-PRIV-001.

**A level:** `[OPEN-UQ-03]` unlocked; Conceptual allowed for MVP if labeled (FR-STA-010/015).

---

## 15. Out-of-Scope (Version 1 Won't)

| ID | Item |
|----|------|
| OOS-001 | Non-PDF production ingestion |
| OOS-002 | Multi-modal primary retrieval |
| OOS-003 | Real-time streaming ingestion |
| OOS-004 | Multi-tenancy / RBAC |
| OOS-005 | Distributed vector DB clustering |
| OOS-006 | Document versioning / diff retrieval |
| OOS-007 | Guaranteed OCR for scanned PDFs |
| OOS-008 | Embedding/reranker fine-tuning (unless later approved) |
| OOS-009 | Mandatory 24GB GPU |
| OOS-010 | Paid API dependency for core app |
| OOS-011 | Labeling B or C as STAIR |
| OOS-012 | Paper parity without Full evidence |
| OOS-013 | Blended A+C headline score |
| OOS-014 | Unbounded agent loops |
| OOS-015 | Replacing SearchTome official gold with re-parsed ToC for A scores |
| OOS-016 | Perfect table/layout understanding as guaranteed capability |
| OOS-017 | Mandating a specific automatic document retention period in v1 |

---

## 16. Acceptance Criteria (Project-Level)

| AC ID | Criterion | Linked IDs |
|-------|-----------|------------|
| AC-001 | PDF-only validation rejects bad uploads | FR-ING-001–004 |
| AC-002 | Hierarchy or low-confidence degrade; no invented titles | FR-PAR-001–002 |
| AC-003 | Hybrid retrieval returns section/page metadata | FR-RET-002–004, FR-RET-006 |
| AC-004 | Retry cap + abstention | FR-AGT-003–005 |
| AC-005 | Success answers use citation schema + inspectable evidence | FR-CIT-004, FR-UI-003 |
| AC-006 | Core demo without paid API keys | NFR-LOC-001, FR-ANS-001 |
| AC-007 | A level + official gold path; no false Full/mock-as-generative | FR-STA-004–011, FR-STA-015, FR-EVL-001–002 |
| AC-008 | B/C not branded STAIR; A entrypoint separate | FR-RET-008, FR-AGT-008, FR-API-003, FR-UI-006 |
| AC-009 | Three metrics + provenance distinct in exports | FR-CIT-001–003, FR-CIT-005, FR-CIT-007 |
| AC-010 | Injection cannot disable citations | FR-SEC-006, FR-CIT-006 |
| AC-011 | OOM/timeout fail closed | FR-SEC-009, FR-ANS-003 |
| AC-012 | MVP without 24GB GPU | NFR-HW-002 |
| AC-013 | No blended A+C default score | FR-EVL-008 |
| AC-014 | Provisional targets not SLAs | FR-EVL-010, NFR-PERF-001 |
| AC-015 | CPU smoke path | NFR-HW-001, UC-017 |
| AC-016 | physical_page_index vs printed_page_label distinct | FR-PAR-003, DR-004 |
| AC-017 | Experiment card completeness | NFR-REPRO-001 |
| AC-018 | External evaluator sharing explicit/logged | NFR-PRIV-001, FR-EVL-011 |
| AC-019 | Operator delete without mandated retention period | FR-SEC-010 |

---

## 17. Requirement Traceability Matrix

| Vision item | Requirement IDs | Track | AC |
|-------------|-----------------|-------|-----|
| Naming rule | FR-UI-006, FR-API-005, FR-RET-008, FR-AGT-008 | Shared | AC-008 |
| §3 STAIR pillars | FR-STA-001–003, FR-STA-008, FR-STA-014–016 | A | AC-007 |
| §3.5 levels | FR-STA-004–005, FR-STA-009–011, FR-STA-015 | A | AC-007 |
| §3.6 gold | FR-STA-006–007, FR-PAR-007, FR-EVL-001–002 | A | AC-007 |
| §4.2 provisional metrics | FR-EVL-010, NFR-PERF-001 | Shared | AC-014 |
| §4.2 citation metrics | FR-CIT-001–007, §10 | Shared | AC-009 |
| §5.1 B | FR-RET-*, FR-PAR-* | B | AC-003 |
| §5.1 C | FR-AGT-* | C | AC-004 |
| §5.3 PDF-only | FR-ING-001, DR-001 | Shared | AC-001 |
| §7.1 separation | FR-STA-013, FR-API-003, NFR-MAINT-001 | Shared | AC-008 |
| §9 hardware | NFR-HW-001–003 | Shared | AC-012, AC-015 |
| §10.1 retries | FR-AGT-003, FR-AGT-005, FR-AGT-009 | C | AC-004 |
| §10.2 upload security | FR-ING-*, FR-SEC-001–004 | Shared | AC-001 |
| §10.3 parse failures | FR-PAR-002, FR-PAR-006 | B | AC-002 |
| §10.4 injection | FR-SEC-005–006, FR-ANS-004 | Shared | AC-010 |
| §10.5 resources | FR-SEC-009, NFR-HW-003 | Shared | AC-011 |
| §10.6–10.7 local/judge | NFR-LOC-001, NFR-PRIV-001, FR-ANS-001, FR-EVL-005, FR-EVL-011 | Shared | AC-006, AC-018 |
| §11 eval streams | FR-EVL-001–011 | A/B/C | AC-013 |
| §13 open decisions | §18; FR-RET-007 | — | No silent close |

---

## 18. Assumptions, Constraints and Unresolved Decisions

### 18.1 Confirmed

Track separation; PDF-only; official SearchTome gold; Full/Partial/Conceptual; local judge default; no paid core APIs; provisional metrics; optional 24GB; bounded retries; triple citation metrics + provenance split; page index vs label.

### 18.2 Assumptions

`[ASSUMPTION-V1]`…`[ASSUMPTION-V14]` unchanged from vision.

### 18.3 Constraints

Single-node v1; no RBAC; no guaranteed OCR; fail-closed OOM; profile gating; no invented retention period.

### 18.4 Open Decisions (OPEN-UQ-01 … OPEN-UQ-17)

Unchanged from vision §13 — not resolved in this document:

01 codepath packaging · 02 B calls STAIR leaf selector? · 03 near-term A level · 04 A base model · 05 constrained decode mechanism · 06 embedding · 07 reranker · 08 BM25 mechanism · 09 answer model · 10 judge model · 11 custom gold methodology · 12 multi-hop benchmark · 13 retry/timeout defaults · 14 upload limits/malware scan · 15 dynamic ToC induction · 16 clean-room vs upstream A code · 17 B-on-SearchTome adapter design.

### 18.5 External Dependencies

SearchTome access/license; local weights; optional T4 compute; PDF parser capability (not pinned).

### 18.6 Tension Register

CX-01 Full A vs hardware → levels + NFR-HW-003.  
CX-02 Auth vs local trust → FR-API-006/007.  
CX-03 Judges vs no paid API → FR-EVL-005 + NFR-PRIV-002.  
CX-04 Bad ToC → FR-PAR-002.

---

## 19. Validation Audits (v1.1)

| Audit | Result |
|-------|--------|
| Unique IDs | Pass (see §20) |
| Dependencies resolve | Pass — only listed IDs or “—” |
| Dependency cycles | Pass — remediated DAG |
| Must ACs testable | Pass |
| MoSCoW unambiguous | Pass — one priority per ID |
| Counts | Pass — §20 |
| Traceability | Pass — §17 |
| Track separation | Pass |
| Open decisions preserved | Pass — UQ-01…17 |

**Blocking issues:** None identified against Vision v1.2 binding rules.  
**Unresolved limitations:** Sufficiency algorithm, numeric limits, model IDs, and other OPEN-UQ items remain intentionally open.

---

## 20. Counts Summary (Authoritative)

### 20.1 By category

| Category | Count | ID range / list |
|----------|------:|-----------------|
| FR-ING | 6 | 001–006 |
| FR-PAR | 7 | 001–007 |
| FR-STA | 16 | 001–016 |
| FR-RET | 9 | 001–009 |
| FR-AGT | 9 | 001–009 |
| FR-ANS | 5 | 001–005 |
| FR-CIT | 7 | 001–007 |
| FR-EVL | 11 | 001–011 |
| FR-API | 7 | 001–007 |
| FR-UI | 6 | 001–006 |
| FR-SEC | 10 | 001–010 |
| **FR total** | **93** | |
| NFR | **15** | PERF×2, REL×2, REPRO, MAINT, SCALE, SEC, PRIV, OBS, HW×3, LOC, A11Y |
| DR | **11** | 001–011 |
| **NFR+DR** | **26** | |
| UC | 17 | 001–017 |
| AC | 19 | 001–019 |
| OOS | 17 | 001–017 |

### 20.2 Priority (FR+NFR+DR primary rows)

| Priority | Count |
|----------|------:|
| Must | 100 |
| Should | 16 |
| Could | 1 |
| Won't | 2 (FR-SEC-007, DR-011); plus OOS-001…017 as Version-1 Won't scope |

### 20.3 Track distribution (FR primary)

| Track | Count |
|-------|------:|
| A | 22 |
| B | 20 |
| C | 18 |
| Shared | 33 |

---

*Document ID: REQ-SPEC-002 | Version 1.1 | Status: Draft — Pending Stakeholder Review*  
*This document does not self-approve. Await explicit stakeholder review.*
