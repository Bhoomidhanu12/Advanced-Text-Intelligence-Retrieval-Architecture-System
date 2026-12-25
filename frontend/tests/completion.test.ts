// Frontend/backend completion work: delete confirmation wording and the saved-trace data the viewer needs.
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildApiError, normalizeAgentTrace } from "../src/api.ts";
import { buildTimeline } from "../src/agentView.ts";
import { deleteConfirmation } from "../src/pipelineActions.ts";
import { fixture } from "./helpers.ts";

test("delete confirmation names the file, lists what is removed and says it cannot be undone", () => {
  const c = deleteConfirmation({ original_filename: "report.pdf" });
  const text = c.lines.join(" ");
  assert.match(c.title, /Delete/);
  assert.match(text, /report\.pdf/);
  assert.match(text, /chunks/);
  assert.match(text, /indexes/);
  assert.match(text, /evidence/);
  assert.match(text, /traces/);
  assert.match(text, /cannot be undone/i);
  assert.equal(c.confirmLabel, "Delete document");
});

test("a saved trace keeps its question and sub-questions so it can be shown without re-running", () => {
  const raw = fixture<{ body: unknown }>("agent_comparative_mock_backend.json");
  // the response fixture is not a trace; build the trace shape the persisted endpoint returns
  const trace = normalizeAgentTrace({
    execution_id: "e".repeat(32),
    original_question: "Compare a and b",
    complexity: "comparative",
    final_status: "answered",
    stopping_reason: "all_claims_verified",
    warnings: ["Evidence IDs in this trace may be stale; re-validate against M8 store"],
    subquestions: [{ subquestion_id: "sq1", text: "What is a?", purpose: "compare_basis", dependency_ids: [], status: "complete" }],
    iterations: [
      {
        iteration: 1,
        actions: [
          { action_id: "a1", iteration: 1, action_type: "initial_retrieve", input_query: "What is a?", target_subquestion_id: "sq1", retrieval_mode: "hybrid", result_count: 2, evidence_ids: ["x"], reason: "r", duration_ms: 3, outcome: "ok" },
        ],
      },
    ],
  });
  assert.ok(raw.body);
  assert.equal(trace.original_question, "Compare a and b");
  assert.equal(trace.subquestions.length, 1);
  assert.match(trace.warnings[0], /stale/);
  const tl = buildTimeline(trace, trace.subquestions);
  assert.equal(tl.executedActions, 1);
  assert.match(tl.iterations[0].actions[0].facts.join(" "), /What is a\?/); // sub-question text resolved from the trace itself
});

test("the real persisted-trace fixture still normalizes with the new fields", () => {
  const fx = fixture<{ body: unknown }>("agent_trace_mock_backend.json");
  const t = normalizeAgentTrace(fx.body);
  assert.ok(t.original_question.length > 0);
  assert.ok(t.subquestions.length >= 1);
  assert.ok(t.iterations.length >= 1);
});

test("an empty 5xx from a proxy says the backend may be down; a real error envelope is left untouched", () => {
  for (const status of [500, 502, 503, 504]) {
    const e = buildApiError(status, "Internal Server Error", null);
    assert.match(e.message, new RegExp(`HTTP ${status}`));
    assert.match(e.message, /may be down or restarting/);
    assert.equal(e.status, status);
  }
  const real = buildApiError(500, "Internal Server Error", { error: { code: "internal_error", message: "Boom", details: {} } });
  assert.match(real.message, /^Boom/);
  assert.doesNotMatch(real.message, /may be down/);
  assert.equal(buildApiError(404, "Not Found", null).message, "Not Found");
});
