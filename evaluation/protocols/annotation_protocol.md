# M11 Annotation Protocol

## Scope

Human-reviewed gold labels for the project-authored pilot corpus under `evaluation/datasets/corpus/`.

**Do not** generate gold from the system under test. Automatically proposed labels must be marked `annotation_status: unverified` until reviewed.

## Question record fields

| Field | Required | Description |
|-------|----------|-------------|
| question_id | yes | Stable ID (`q_pilot_###`) |
| question_text | yes | Exact question string |
| document_scope | yes | `single` or `multi` |
| question_category | yes | factual / multi_section / comparative / multi_hop / unanswerable / misleading / conflicting |
| gold_answer | yes | Concise gold answer or abstention instruction |
| relevant_document_keys | yes | Corpus `doc_key` list |
| relevant_section_titles | recommended | Section headings when known |
| relevant_unique_tokens | recommended | Corpus unique tokens for chunk matching |
| supporting_pages | recommended | 1-based page hints |
| gold_evidence_excerpts | yes | Verbatim or near-verbatim spans |
| answerability | yes | `answerable` / `unanswerable` / `conflicting` |
| split | yes | `dev` or `test` |
| annotation_status | yes | `human_reviewed` / `unverified` |
| annotation_notes | optional | Free text |

## Relevance criteria (Track B)

- **Relevant chunk**: contains a gold evidence excerpt or the designated unique token for that question.
- Multiple relevant chunks allowed; metrics use set relevance (binary).
- Unanswerable queries: empty relevant set; retrieval should not be scored as success for answerability.
- Macro average: mean of per-query metrics. Micro: pooled where defined.

## Near-duplicate leakage

Questions that differ only by trivial paraphrase must share the same split. Hold-out `test` must not contain near-duplicates of `dev`.

## Track separation

- Track A (STAIR/SearchTome): separate protocol; not this corpus.
- Track B: retrieval rankings only.
- Track C: grounded / agentic QA on the same questions.
