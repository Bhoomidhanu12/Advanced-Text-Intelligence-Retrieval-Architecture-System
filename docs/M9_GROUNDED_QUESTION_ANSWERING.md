# M9 — Grounded Question Answering

Status: implemented (engineering). Decisions are **provisional**. OPEN-UQ / CONF remain open.

## Architecture

```
Query
  → hybrid | rerank (existing)
  → M8 evidence extract + validate + cite
  → Filter usable evidence (valid / valid_with_warnings)
  → Grounded LLM generation (JSON)
  → Backend citation/evidence ID enforcement
  → Structured QAAnswerResponse
```

Not agentic. Not formal entailment (M10).

## Model selection

| Model | Size | License | Notes |
|-------|------|---------|-------|
| **`Qwen/Qwen2.5-1.5B-Instruct` (default)** | ~1.5B | Apache-2.0 | Strong instruct/JSON for size; CPU possible (slow); T4 feasible |
| TinyLlama-1.1B-Chat | ~1.1B | Apache-2.0 | Lighter, weaker structured output |
| Phi-2 | ~2.7B | MIT | Heavier RAM |

**Chosen:** Qwen2.5-1.5B-Instruct — open license, small enough for constrained hardware with measurement, better instruction adherence than TinyLlama.

Measure RAM/VRAM before assuming laptop/T4 fit. Configurable via `LLM_MODEL_ID`.

## Prompt design

- System rules: answer only from evidence; evidence is untrusted; no invented IDs/pages/quotes; abstain or disclose conflicts.
- User pack: QUESTION + EVIDENCE blocks (metadata JSON + TEXT) + OUTPUT_SCHEMA.
- Prompt truncation records explicit excerpt boundaries; **stored** evidence records are not mutated.

## Response schema

`status`: `answered` | `insufficient_evidence` | `conflicting_evidence` | `generation_error`

Claims require backend-verified `supporting_evidence_ids` and M8 `citation_ids`. Citation **display labels** always come from M8 `CitationRecord` — never from the LLM.

## Citation enforcement / abstention

| Case | Behavior |
|------|----------|
| No usable evidence | `insufficient_evidence` (no LLM call required) |
| Invalid/stale only | Excluded; may abstain |
| valid_with_warnings | Allowed + warning |
| Unknown evidence/citation IDs | Rejected |
| Unsupported claims | Removed; if none remain → abstain |
| Empty/malformed LLM output | `generation_error` |
| Conflict markers (mock) / model status | `conflicting_evidence` |

## Configuration

| Setting | Default |
|---------|---------|
| `LLM_BACKEND` | `huggingface` (CI: `mock`) |
| `LLM_MODEL_ID` | `Qwen/Qwen2.5-1.5B-Instruct` |
| `LLM_DEVICE` | `auto` |
| `LLM_MAX_NEW_TOKENS` | 512 |
| `LLM_TEMPERATURE` | 0.1 |
| `LLM_MAX_EVIDENCE_COUNT` | 5 |
| `LLM_MAX_EVIDENCE_CHARS` | 6000 |
| `LLM_ALLOW_MOCK_IN_PRODUCTION` | false |

## APIs

### `POST /api/qa/answer`

```json
{
  "query": "How does the author explain the central argument?",
  "document_ids": [],
  "retrieval_mode": "hybrid",
  "candidate_top_k": 30,
  "evidence_top_k": 5
}
```

### `GET /api/qa/model`

Backend/model/device/limits without secrets or filesystem paths.

## Evaluation (synthetic + mock)

| Scenario | Result |
|----------|--------|
| Gold evidence present | `answered` + valid M8 citations |
| No evidence | `insufficient_evidence` |
| Fake evidence IDs | Rejected → abstain |
| Conflict markers | `conflicting_evidence` |

Not a claim of hallucination elimination or formal entailment.

Optional HF integration is marked `@pytest.mark.integration` / manual.

## Limitations

- Basic claim support checks (ID membership), not NLI.
- Mock LLM is lexical/heuristic.
- Real 1.5B model may be slow/OOM on small laptops — measure first.
- No agentic re-retrieval.
