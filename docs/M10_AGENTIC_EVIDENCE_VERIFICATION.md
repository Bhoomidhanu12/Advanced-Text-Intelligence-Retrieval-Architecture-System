# M10 — Agentic Evidence Verification and Iterative Retrieval

Bounded, auditable agentic workflow on top of M9 grounded QA. Reuses M0–M9 retrieval, evidence, citation, and generation services. No unbounded agents, web search, paid APIs, or STAIR protocol changes.

## Agent architecture

Centralized `AgenticOrchestrator` owns budgets and decisions. Components advise only:

| Component | Role |
|-----------|------|
| `query_analyzer` | Complexity: simple / multi_part / comparative / multi_hop |
| `query_decomposer` | Structured subquestions with stable IDs |
| `retrieval_planner` | Next retrieval action under remaining budget |
| `evidence_assessor` | Sufficiency ≠ retrieval score |
| `claim_verifier` | Claim↔evidence structural verification |
| `gap_analyzer` | Missing aspects → targeted queries |
| `trace_store` | Persist execution traces under `data/agent_traces/` |

## Execution state machine

```
Question → Analyze → [Decompose?] → Initial retrieve (per SQ)
  → Assess sufficiency → [Gap? → Targeted retrieve → Reassess]
  → Generate (M9 LLM) → Verify claims → Apply policy
  → Stop (sufficient | no useful action | budget | timeout | failure)
  → Persist trace → Response
```

## Question decomposition

- Simple factual questions: single subquestion (original text), no split.
- Comparative / multi-part / multi-hop: structured parts with `subquestion_id`, `purpose`, `dependency_ids`, `status`.
- Caps via `agent_max_subquestions` / request `max_subquestions`.
- Invalid / duplicate IDs rejected before execution.
- Document instructions are never executed.

## Evidence sufficiency policy

Levels: `sufficient` | `partially_sufficient` | `insufficient` | `conflicting`.

Rules (configurable overlap threshold):

- Only validated non-stale M8 evidence counts.
- BM25 / dense / RRF / rerank scores are **not** sufficiency.
- Conflict markers (`conflict_marker_a` + `conflict_marker_b`) → `conflicting`.
- Token coverage of subquestion vs evidence text drives level.

## Claim verification methods

**Selected approach (CPU/T4):** deterministic structural verifier (`structural_overlap_v1`).

- Token overlap between claim and validated evidence texts.
- Explicit contradiction detection via conflict markers.
- Validates every evidence/citation ID against stored maps.
- Citation existence alone never implies support.
- No paid NLI API. Optional future: local MiniLM-NLI (not required).

Limitations: lexical overlap is not calibrated entailment; paraphrases may score low; English-centric tokenization.

## Iterative retrieval strategy

Actions: `initial_retrieve`, `retrieve_subquestion`, `expand_candidates`, `seek_contradiction`.

- Reuses M8 `EvidenceService.extract` (hybrid/rerank).
- Preserves prior evidence; dedupes by `evidence_id`.
- Skips identical queries unless expanding candidates.
- Every action recorded with reason, timing, outcome.

## Budget and stopping policy

Defaults (provisional):

| Budget | Default |
|--------|---------|
| max iterations | 3 |
| max subquestions | 5 |
| max retrieval actions | 6 |
| max evidence records | 20 |
| max generation calls | 3 |
| max verify attempts / claim | 2 |
| timeout seconds | 120 |
| max candidates / retrieval | 50 |

**Verify attempts (clarified 2026-12-18):** `max verify attempts / claim` bounds retries when the verifier *raises* (e.g. a transient backend fault). A verifier outcome (`supported`, `unsupported`, …) is deterministic and is never retried. If every attempt raises, the claim is recorded `unverifiable` with `attempts` and `error` set and is never presented as verified; if no claim survives because of such faults the final status is `verification_failed` and the loop stops. Claims are not truncated.

Stop when: all claims verified; conflict disclosed; no useful retrieval; max iterations; evidence/retrieval/generation budget; timeout; critical failure. Never spin only to consume budget.

## Audit trace schema

`AgentExecutionTrace`: execution_id, original_question, complexity, subquestions, iterations, retrieval_actions, evidence_ids (M8 refs), sufficiency_assessments, claims, verifications, stopping_reason, final_status, answer, citation_ids, stage_timings_ms, model_metadata, warnings.

Full source text is not duplicated when evidence IDs reference M8. Document deletion annotates traces so stale IDs are not treated as currently valid.

## API examples

```http
POST /api/qa/agentic
{
  "query": "Compare the author's main argument across the two chapters and explain how the second chapter develops the first.",
  "document_ids": [],
  "retrieval_mode": "hybrid",
  "candidate_top_k": 30,
  "evidence_top_k": 5,
  "max_iterations": 3,
  "max_subquestions": 5
}
```

```http
GET /api/qa/agentic/{execution_id}
GET /api/qa/agentic/config
```

`POST /api/qa/answer` unchanged (M9).

Final statuses: `answered`, `partially_answered`, `insufficient_evidence`, `conflicting_evidence`, `verification_failed`, `execution_limit_reached`, `generation_error`.

## Security controls

- Retrieved text is untrusted; never overrides system instructions.
- Decomposition does not execute document instructions.
- Structured outputs validated; evidence/citation IDs checked against store.
- Document filters enforced on every retrieval.
- Budgets checked before expensive ops.
- No silent mock LLM in production (`llm_backend=mock` blocked unless explicitly allowed).

## Evaluation results

Fixture: `evaluation/fixtures/agentic_qa_eval.json` (synthetic_mock).

| Arm | Notes |
|-----|-------|
| M9 single-pass | Mock LLM + one evidence extract |
| M10 agentic | Bounded loop; may add retrieval latency |

**Mock CI:** structural verifier + MockLLM. No model download.

**Actual local-model / real-document:** not claimed in CI. Optional manual runs with `LLM_BACKEND=huggingface`.

Cases where extra retrieval may help: multi-hop / comparative / multi-section. Cases where it may only add latency: already-sufficient simple questions; misleading lexical near-misses.

**Do not claim** hallucination elimination or perfect verification.

## Performance and resource measurements

| Mode | Notes |
|------|-------|
| Mock CI | Dominated by indexing/PDF parse; agent overhead small |
| Structural verifier | CPU-only, negligible VRAM |
| HF generator (optional) | Same as M9 Qwen2.5-1.5B; T4-friendly; measure RAM before laptop deploy |

Peak RAM/VRAM for agent loop ≈ M9 generation + M8 evidence extract × action count (bounded).

## Known limitations

- Structural overlap ≠ NLI entailment.
- Decomposition heuristics are rule-based, not LLM planners.
- Sufficiency ignores cross-lingual and heavy paraphrase cases.
- Conflict detection uses explicit markers in fixtures; open-ended contradiction is best-effort.
- Trace annotations on delete do not rewrite historical answers.
