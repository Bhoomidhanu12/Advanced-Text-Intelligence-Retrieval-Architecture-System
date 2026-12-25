# STAIR answer reliability: implementation report

Status 2026-12-25. Implemented and tested; replayed once with the real models. **No false statement was displayed in that replay, but the application now withholds most of what the model writes, including many accurate statements.** Not committed.

## Result on the six validation questions

| | Before (commit `d6c7292`) | After |
|---|---|---|
| Statements generated | 52 | 75 |
| Displayed | 52 | 15 |
| Displayed and accurate | 40 | 15 |
| Displayed and false | 4 | 0 |
| Displayed formula that misleads | 3 (2 labelled verified) | 0 |
| Displayed, other defect | 5 | 0 |
| Accurate but withheld | 0 | 38 |
| `fully_supported` / `partially_supported` / `unverified` | 20 / 0 / 32 | 15 / 0 / 60 |
| `unsupported` / `contradicted` | 0 / 0 | 0 / 0 |
| Cases that abstained | 1 (off-topic) | 3 (off-topic, q3, q5) |
| Model calls | 22 | 31 |
| Total time, six cases | 492 s | 971 s |
| Server peak working set / private | 5.9 / 8.5 GB | 6.2 / 9.7 GB |

The 60 withheld statements: 38 accurate, 7 false, 3 garbled formulas, 9 overstated or empty, 3 fragments. All 15 displayed statements are quotations. The latency increase comes from more calls and, probably, less free memory during the second run (about 1.4 GB against 4.1 GB); the two were not separated.

Coverage of the 16 requested parts after the change: 1 answered, 6 partially answered, 8 support not established, 1 not answered (the energy question, correctly).

## Original failures and root causes

| Failure | Root cause |
|---|---|
| False statements shown | `unverified` statements were kept in the answer with a suffix |
| Wrong formula labelled verified | Claim and evidence shared the same flattened extraction |
| Recurrent-network comparison missing | All six calls used by first attempts; the part's search text was prefixed with part 1, ranking an unrelated passage first |
| Decoder stack missing | "encoder and decoder stacks" was one part with one call |
| Real quotations rejected | Line-break de-hyphenation turned `position-wise` into `positionwise` |
| Withheld text visible | Warnings repeated the text of withheld statements |

## What changed

- **Display policy (backend).** Only `fully_supported` and `partially_supported` statements enter `claims` and the answer. A partial one shows the quoted text and lists the rest under "Not confirmed by the source". Everything else goes to `withheld_claims` with a reason and source pages. If nothing survives, the answer abstains and names the pages to check.
- **Formulas** (`services/formula_check.py`). A formula is never verified from text alone. PyMuPDF span size and baseline identify raised and lowered characters; a claim containing a flattened superscript, a root, an exponent pattern, a multi-line formula or unbalanced brackets is `unverified`. Nothing is reconstructed. Stored text, chunks and indexes are unchanged.
- **Opposites.** A source sentence with one word swapped for its opposite (causes/counteracts, encoder/decoder, more/fewer and similar) is `contradicted`. Reworded reversals are not detected; they stay `unverified`.
- **Parts.** "the X and Y stacks/layers/…" becomes two parts. A part that names what it compares against is searched on its own. Parts where the model found nothing get the first retry. Coverage records the passages given to each part.
- **Calls.** `llm_max_generation_calls` default raised from 6 to 8.
- **Traceability.** Claims carry `verification`, `supported_text`, `unsupported_text`; withheld statements carry document ids and pages.
- **Parsing.** `-Text` bullets are stripped.
- **UI.** "Partial answer" headline, "Quoted evidence found" coverage label, a "Left out of the answer" list with page links.
- **Agentic QA.** Same display policy; withheld statements are in `metadata.withheld_claims`.

## Files

- Backend: `app/services/{formula_check (new), claim_support, answer_compose, answer_generation, qa_service, qa_validate, question_parts, llm}.py`, `app/services/agent/orchestrator.py`, `app/models/qa.py`, `app/config.py`.
- Frontend: `src/{api,reliabilityView,workspaceView}.ts`, `src/components/ConversationMessages.tsx`.
- Tests: `test_reliability_remediation.py` (new), `test_answer_quality_audit.py`, `test_answer_reliability.py`, `test_document_selection.py`, `frontend/tests/reliability.test.ts`.
- `experiments/answer_reliability_validation/validate.py`: optional output folder.

Some existing tests asserted the old policy (unverified statements visible) and were changed to assert the new one. The test mock now quotes a whole sentence instead of a truncated snippet, and the document-selection test text starts with a capital letter.

## Tests

| Check | Result |
|---|---|
| Backend `pytest` (mock models) | 483 passed, 7 skipped, 1 xfailed |
| Frontend tests | 278 passed |
| Type check and build | clean |
| `frontend/e2e/workspace-e2e.mjs` | all steps passed |
| `frontend/e2e/run-e2e.mjs` | not run |

The expected failure still records that the agentic lexical verifier accepts a negated claim; the display policy now withholds such a claim unless it is a quotation.

## Real-model runs

- `experiments/answer_reliability_validation/`: the original run, left as it was.
- `experiments/answer_reliability_validation_v2/`: first replay; q1 and the other five ran in two sessions. Superseded by v3 after the comparison fix.
- `experiments/answer_reliability_validation_v3/`: final code, with `review.json` holding a verdict for all 75 statements.

## Remaining limitations

- **Low usefulness.** Qwen 1.5B often rewords instead of copying. Rewordings cannot be verified, so q3 and q5 now return nothing although the paper answers them.
- **The comparison is still unanswered.** The right passage is now sent, but the model replied with its own prose, some of it invented. All of it was withheld.
- **A quotation can be off-topic.** q2 shows a true sentence about additive attention under "What is scaled dot-product attention?". Relevance is not checked.
- **"Quoted evidence found" does not mean complete.** The decoder part has that label but omits masking.
- Subscripts in ordinary prose are still flattened (`PEpos+k`).
- Exact quotation is the only support test; semantic verification is not solved.
- Conversations saved earlier still contain unverified statements; the UI marks them, but stored data was not rewritten.
- Agentic QA has no per-part coverage, was not run with real models, and may now take more iterations before stopping.
- One run per case, one document, one AI reviewer. These numbers do not estimate general accuracy.
- `experiments/answer_strategy_ab/run.py` imports the live prompt, so a rerun would not reproduce its recorded results.
- `docs/IMPLEMENTATION_DECISIONS.md` and `docs/audit/PROJECT_API_INVENTORY.md` do not yet describe these changes.

## Running on a new machine

- Evidence limits used in validation: `LLM_MAX_EVIDENCE_COUNT=3`, `LLM_MAX_EVIDENCE_CHARS=3600` (code defaults are 5 and 6000).
- `backend/data/` (uploads, indexes, conversations) is not in Git.
