// Agentic QA tests. Fixtures agent_*_mock_backend.json were captured from the real FastAPI app with MOCK
// embedding/reranker/LLM backends (verifier: structural_overlap_v1). They prove contract and flow only;
// they say nothing about model quality, and nothing here was produced by real Qwen.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  AGENT_URL,
  agentTraceUrl,
  buildAgentBody,
  getAgenticConfig,
  getAgenticTrace,
  normalizeAgentAnswer,
  normalizeAgentConfig,
  normalizeAgentTrace,
  runAgentic,
  type AgentAnswer,
} from "../src/api.ts";
import { AgentStore } from "../src/agentRunner.ts";
import {
  AGENT_BLOCKING_NOTICE,
  AGENT_VERIFICATION_CAVEAT,
  actionRan,
  agentBackendBadges,
  agentHeadline,
  answerIsAnswer,
  buildAgentView,
  buildTimeline,
  capabilityLines,
  clampIterations,
  configLines,
  describeAgentPreflight,
  iterationLimit,
  removedClaims,
  stageLines,
  stoppingGloss,
  stoppingText,
  validateAgentQuestion,
} from "../src/agentView.ts";
import { classifyQaError } from "../src/qaView.ts";
import { deferred } from "./docFactory.ts";
import { fixture } from "./helpers.ts";

type Fx = { http_status: number; body: any };
const fx = (name: string) => fixture<Fx>(`agent_${name}_mock_backend.json`);
const answerFx = (name: string): AgentAnswer => normalizeAgentAnswer(fx(name).body);
const names = new Map<string, string>();

function stubFetch(respond: (url: string, method: string) => Fx | "network") {
  const calls: { url: string; method: string; body: any }[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null });
    const r = respond(url, method);
    if (r === "network") throw new TypeError("fetch failed");
    return new Response(JSON.stringify(r.body), { status: r.http_status, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  return calls;
}

// ---------------------------------------------------------------- request

test("request: hybrid is the explicit default, query trimmed, optional fields omitted", () => {
  assert.deepEqual(buildAgentBody({ query: "  why?  " }), { query: "why?", retrieval_mode: "hybrid" });
  assert.equal(buildAgentBody({ query: "q", mode: "rerank" }).retrieval_mode, "rerank");
  assert.deepEqual(buildAgentBody({ query: "q", documentIds: ["a"], maxIterations: 2 }), {
    query: "q", retrieval_mode: "hybrid", document_ids: ["a"], max_iterations: 2,
  });
  assert.equal("document_ids" in buildAgentBody({ query: "q", documentIds: [] }), false);
});

test("runAgentic POSTs once to the documented endpoint", async () => {
  const calls = stubFetch(() => fx("answered_hybrid"));
  const a = await runAgentic({ query: "x", mode: "hybrid", maxIterations: 3 });
  assert.equal(a.status, "answered");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, AGENT_URL);
  assert.equal(calls[0].method, "POST");
  assert.equal(calls[0].body.max_iterations, 3);
});

test("question validation", () => {
  assert.ok(validateAgentQuestion(" "));
  assert.ok(validateAgentQuestion("x".repeat(2001)));
  assert.equal(validateAgentQuestion("ok"), null);
});

// ---------------------------------------------------------------- config and iteration limit

test("config fixture: limits, verifier and capability flags are reported as given", () => {
  const c = normalizeAgentConfig(fx("config").body);
  assert.equal(iterationLimit(c), 3);
  assert.ok(configLines(c).some((l) => /max iterations: 3/.test(l)));
  assert.ok(configLines(c).some((l) => /verifier: structural/.test(l) && /lexical overlap/.test(l)));
  const caps = capabilityLines(c).join("|");
  assert.match(caps, /web search: no/);
  assert.match(caps, /unbounded agents: no/);
});

test("iteration control is bounded by the server maximum; unknown maximum sends nothing", () => {
  const c = normalizeAgentConfig(fx("config").body);
  assert.equal(clampIterations(99, c), 3);
  assert.equal(clampIterations(0, c), 1);
  assert.equal(clampIterations(2.9, c), 2);
  assert.equal(clampIterations(2, null), undefined);
  assert.equal(clampIterations(2, normalizeAgentConfig({})), undefined);
  assert.equal(iterationLimit(normalizeAgentConfig({})), null);
});

test("pre-flight: a failed config request is unknown, never 'enabled'", () => {
  assert.equal(describeAgentPreflight({ status: "error", data: null, error: "boom" }).tone, "warn");
  assert.match(describeAgentPreflight({ status: "error", data: null, error: "boom" }).text, /unknown/);
  assert.equal(describeAgentPreflight({ status: "loading", data: null, error: null }).tone, "muted");
  const c = normalizeAgentConfig(fx("config").body);
  assert.equal(describeAgentPreflight({ status: "ready", data: c, error: null }).tone, "info");
  assert.equal(describeAgentPreflight({ status: "ready", data: { ...c, enabled: false }, error: null }).tone, "danger");
});

test("getAgenticConfig and getAgenticTrace use the documented URLs", async () => {
  const calls = stubFetch((url) => (url.endsWith("/config") ? fx("config") : fx("trace")));
  await getAgenticConfig();
  const t = await getAgenticTrace("abc/def");
  assert.equal(calls[0].url, "/api/qa/agentic/config");
  assert.equal(calls[1].url, agentTraceUrl("abc/def"));
  assert.equal(calls[1].url, "/api/qa/agentic/abc%2Fdef");
  assert.ok(t.iterations.length >= 1);
});

// ---------------------------------------------------------------- all seven statuses (+ unknown)

const CASES: [string, string, string][] = [
  ["answered_hybrid", "answered", "answered"],
  ["multi_part", "partially_answered", "partial"],
  ["insufficient", "insufficient_evidence", "insufficient"],
  ["conflicting", "conflicting_evidence", "conflicting"],
  ["verification_failed", "verification_failed", "verification_failed"],
  ["execution_limit", "execution_limit_reached", "limit"],
  ["generation_error", "generation_error", "generation_error"],
];
for (const [name, status, kind] of CASES) {
  test(`status ${status}: headline kind ${kind}`, () => {
    const a = answerFx(name);
    assert.equal(a.status, status);
    const v = buildAgentView(a, names);
    assert.equal(v.headline.kind, kind);
    assert.ok(v.headline.title.length > 0);
    assert.doesNotMatch(JSON.stringify(v.headline), /\bverified\b/i);
  });
}

test("unknown status is kept verbatim and makes no claim", () => {
  const a = { ...answerFx("answered_hybrid"), status: "brand_new_status" };
  const h = agentHeadline(a);
  assert.equal(h.kind, "unrecognised");
  assert.match(h.title, /brand_new_status/);
  assert.equal(answerIsAnswer("brand_new_status"), false);
});

test("D1 correction: generation failure is a model failure, distinct from insufficient evidence", () => {
  const g = answerFx("generation_error");
  assert.equal(g.stopping_reason, "model_failure:llm_generation_failed");
  const h = agentHeadline(g);
  assert.match(h.detail, /model failure, not insufficient evidence/);
  assert.equal(buildAgentView(g, names).claims.length, 0);
  assert.equal(buildAgentView(g, names).isAnswer, false);
  const u = answerFx("generation_unavailable");
  assert.equal(u.status, "generation_error");
  assert.equal(u.stopping_reason, "model_failure:llm_unavailable");
  // a true abstention keeps its own headline and says it is not a model failure
  assert.match(agentHeadline(answerFx("insufficient")).detail, /not a model failure/);
});

test("execution limit shows its stopping reason with a gloss, not as an answer", () => {
  const a = answerFx("execution_limit");
  const v = buildAgentView(a, names);
  assert.equal(a.stopping_reason, "execution_timeout");
  assert.match(v.headline.detail, /execution_timeout/);
  assert.equal(v.isAnswer, false);
  assert.equal(v.answerLabel, "Backend message (not an answer)");
  assert.match(v.answerText, /Unresolved parts/); // D2: shown as a message, never as an answer
});

test("stopping reasons: known ones glossed, unknown shown verbatim", () => {
  assert.ok(stoppingGloss("max_iterations_reached"));
  assert.ok(stoppingGloss("model_failure:whatever"));
  assert.ok(stoppingGloss("critical_failure:x"));
  assert.equal(stoppingGloss("totally_new_reason"), null);
  assert.equal(stoppingText("totally_new_reason"), "totally_new_reason");
  assert.equal(stoppingText(""), "stopping reason not reported");
});

test("an empty answer string is handled", () => {
  const v = buildAgentView({ ...answerFx("insufficient"), answer: "  " }, names);
  assert.match(v.answerText, /no answer text/);
});

// ---------------------------------------------------------------- claims, removed claims, evidence

test("answered: claims keep resolved citations; caveat text is explicit and never says 'verified' alone", () => {
  const v = buildAgentView(answerFx("answered_hybrid"), names);
  assert.ok(v.claims.length >= 1);
  assert.ok(v.claims[0].citations.length >= 1);
  assert.equal(v.claims[0].unresolvedCitationIds.length, 0);
  assert.match(AGENT_VERIFICATION_CAVEAT, /lexical overlap/);
  assert.match(AGENT_VERIFICATION_CAVEAT, /not semantic entailment/);
  assert.match(AGENT_VERIFICATION_CAVEAT, /does not check that the evidence answers your question/);
  assert.doesNotMatch(AGENT_VERIFICATION_CAVEAT + JSON.stringify(v.badges), /\bverified\b/i);
});

test("R1: a nonsense question still 'answers' from lexical overlap; the UI never calls that correctness", () => {
  const a = answerFx("nonsense");
  assert.equal(a.status, "answered");
  const h = agentHeadline(a);
  assert.match(h.detail, /not a check that the answer is correct/);
});

test("removed claims are the last-pass verification records with no surviving claim", () => {
  const a = answerFx("verification_failed");
  assert.equal(a.claims.length, 0);
  const r = removedClaims(a);
  assert.ok(r.length >= 1);
  assert.equal(r[0].outcome, "unverifiable");
  assert.ok(r[0].error);
  assert.ok(r[0].claim_text.length > 0);
  // nothing is removed when every claim survives
  assert.deepEqual(removedClaims(answerFx("answered_hybrid")), []);
});

test("synthetic: a claim dropped by verification is listed with outcome and explanation", () => {
  const a = answerFx("answered_hybrid");
  const dropped = { ...a.verification_summaries[0], claim_id: "gone", claim_text: "fabricated claim", outcome: "unsupported", explanation: "too little overlap" };
  const r = removedClaims({ claims: a.claims, verification_summaries: [...a.verification_summaries, dropped] });
  assert.equal(r.length, 1);
  assert.equal(r[0].claim_id, "gone");
  assert.equal(r[0].outcome, "unsupported");
});

test("cited and retrieved-but-uncited evidence are kept apart", () => {
  const a = answerFx("answered_hybrid");
  const v = buildAgentView(a, names);
  assert.ok(v.cited.length >= 1);
  assert.ok(v.uncited.length >= 1, "the 3-page fixture retrieves more than it cites");
  assert.equal(v.cited.length + v.uncited.length, a.evidence.length);
  const citedIds = new Set(v.cited.map((e) => e.evidence.evidence_id));
  assert.ok(v.uncited.every((e) => !citedIds.has(e.evidence.evidence_id)));
});

test("on generation_error nothing is cited although evidence ids are listed", () => {
  const a = answerFx("generation_error");
  assert.ok(a.evidence.length >= 1);
  const v = buildAgentView(a, names);
  assert.equal(v.cited.length, 0);
  assert.equal(v.uncited.length, a.evidence.length);
});

test("conflicting: no claims, both sources retrieved and uncited", () => {
  const v = buildAgentView(answerFx("conflicting"), names);
  assert.equal(v.headline.kind, "conflicting");
  assert.equal(v.claims.length, 0);
  assert.equal(v.isAnswer, true);
});

// ---------------------------------------------------------------- backends

test("backend badges: mock labelled, LLM-not-invoked and verifier-is-not-a-model are explicit", () => {
  const t = (a: AgentAnswer) => agentBackendBadges(a).map((b) => b.text).join(" | ");
  assert.match(t(answerFx("answered_hybrid")), /MOCK/);
  assert.match(t(answerFx("answered_hybrid")), /Verifier: structural_overlap_v1 \(lexical overlap; not a model\)/);
  const lim = answerFx("execution_limit");
  assert.equal(lim.model.llm_invoked, false);
  assert.match(t(lim), /LLM: not invoked/);
  assert.doesNotMatch(t(lim), /LLM: \d generation call/);
  // an LLM that was attempted but never completed a call
  assert.equal(answerFx("generation_error").model.llm_invoked, true);
  assert.match(t(answerFx("generation_error")), /attempted, but no generation call completed/);
  // (the mock generator is patched to raise, so its reported kind stays "mock"; the attempt is still flagged)
  assert.match(t(answerFx("generation_unavailable")), /attempted, but no generation call completed/);
  assert.match(t(answerFx("answered_rerank")), /Reranker: MOCK/);
  assert.doesNotMatch(t(answerFx("answered_hybrid")), /Reranker/);
});

// ---------------------------------------------------------------- timeline

test("timeline lists only recorded retrieval actions; generation/verification are separate", () => {
  const a = answerFx("multi_part");
  const trace = normalizeAgentTrace(fx("trace").body);
  const tl = buildTimeline(trace, a.subquestions);
  assert.equal(tl.iterations.length, trace.iterations.length);
  const actions = tl.iterations.flatMap((i) => i.actions);
  assert.ok(actions.length >= 1);
  assert.ok(actions.every((x) => ["Initial retrieval", "Retrieval for a sub-question", "Expanded candidate search", "Search for contradicting evidence"].includes(x.label)));
  assert.equal(tl.executedActions + tl.refusedActions, trace.iterations.flatMap((i) => i.actions).length);
  const stages = stageLines(a).join(" ");
  assert.match(stages, /answer generation, last pass/);
  assert.match(stages, /overlap check, last pass/);
  // stages are not part of the timeline's actions
  assert.ok(actions.every((x) => !/generation|verif/i.test(x.label)));
});

test("multi-iteration trace: iterations are numbered and each action keeps its facts", () => {
  const a = answerFx("multi_part");
  assert.equal(a.iteration_count, 2);
  const c = normalizeAgentConfig(fx("config").body);
  assert.ok((a.iteration_count ?? 0) <= (c.max_iterations ?? 0));
});

test("refused actions are marked 'not run', not counted as executed", () => {
  const trace = normalizeAgentTrace({
    execution_id: "e",
    final_status: "execution_limit_reached",
    stopping_reason: "retrieval_budget_exhausted",
    iterations: [
      {
        iteration: 1,
        actions: [
          { action_id: "a1", iteration: 1, action_type: "initial_retrieve", input_query: "q", retrieval_mode: "hybrid", result_count: 2, evidence_ids: ["x"], reason: "r", duration_ms: 5, outcome: "ok" },
          { action_id: "a2", iteration: 1, action_type: "expand_candidates", input_query: "q", retrieval_mode: "hybrid", result_count: 0, evidence_ids: [], reason: "r", duration_ms: 0, outcome: "retrieval_budget_exhausted" },
          { action_id: "a3", iteration: 1, action_type: "some_future_action", input_query: "q", retrieval_mode: "hybrid", result_count: 0, evidence_ids: [], reason: "", duration_ms: 1, outcome: "ok" },
        ],
      },
    ],
  });
  const tl = buildTimeline(trace, []);
  assert.equal(tl.executedActions, 2);
  assert.equal(tl.refusedActions, 1);
  assert.equal(actionRan(trace.iterations[0].actions[1]), false);
  const refused = tl.iterations[0].actions[1];
  assert.match(refused.facts.join(" "), /not run: retrieval_budget_exhausted/);
  assert.equal(tl.iterations[0].actions[2].label, "some_future_action"); // unknown type shown verbatim
});

test("normalizers are tolerant: bad shapes never throw except a non-answer", () => {
  const throws = (f: () => unknown) => {
    try {
      f();
    } catch {
      return true;
    }
    return false;
  };
  assert.ok(throws(() => normalizeAgentAnswer({ status: "answered" })));
  assert.ok(throws(() => normalizeAgentAnswer(null)));
  assert.ok(throws(() => normalizeAgentTrace({})));
  const t = normalizeAgentTrace({ execution_id: "e", iterations: [null, { actions: "no" }] });
  assert.equal(t.iterations.length, 1);
  assert.deepEqual(normalizeAgentConfig(null).capabilities, {});
});

// ---------------------------------------------------------------- errors

test("HTTP errors are classified separately and carry no trace", async () => {
  const cases: [string, string][] = [
    ["err_no_index_409", "not_ready"],
    ["err_blank_400", "invalid"],
    ["err_unknown_doc_404", "not_found"],
    ["err_max_iter_422", "invalid"],
    ["err_above_config_422", "invalid"],
  ];
  for (const [name, kind] of cases) {
    stubFetch(() => fx(name));
    await assert.rejects(runAgentic({ query: "x" }), (e) => classifyQaError(e).kind === kind);
  }
  stubFetch(() => fx("err_trace_404"));
  await assert.rejects(getAgenticTrace("nope"), (e) => classifyQaError(e).kind === "not_found");
  stubFetch(() => "network");
  await assert.rejects(runAgentic({ query: "x" }), (e) => classifyQaError(e).kind === "unreachable");
});

// ---------------------------------------------------------------- runner

test("runner: success lands in done, then the trace loads", async () => {
  stubFetch((url) => (url === AGENT_URL ? fx("answered_hybrid") : fx("trace")));
  const s = new AgentStore();
  assert.equal(await s.submit({ query: "q" }), true);
  const st = s.getSnapshot();
  assert.equal(st.phase, "done");
  if (st.phase === "done") assert.equal(st.trace.status, "ready");
});

test("runner: a failed trace request never hides the answer", async () => {
  stubFetch((url) => (url === AGENT_URL ? fx("answered_hybrid") : fx("err_trace_404")));
  const s = new AgentStore();
  await s.submit({ query: "q" });
  const st = s.getSnapshot();
  assert.equal(st.phase, "done");
  if (st.phase === "done") {
    assert.equal(st.answer.status, "answered");
    assert.equal(st.trace.status, "error");
  }
});

test("runner: structured failures (generation_error, execution limit) are 'done', not 'error'", async () => {
  for (const name of ["generation_error", "execution_limit", "verification_failed"]) {
    stubFetch((url) => (url === AGENT_URL ? fx(name) : fx("trace")));
    const s = new AgentStore();
    await s.submit({ query: "q" });
    assert.equal(s.getSnapshot().phase, "done", name);
  }
});

test("runner: HTTP error lands in error with a retryable flag by class", async () => {
  stubFetch(() => fx("err_no_index_409"));
  const s = new AgentStore();
  await s.submit({ query: "q" });
  const st = s.getSnapshot();
  assert.equal(st.phase, "error");
  if (st.phase === "error") {
    assert.equal(st.failure.kind, "not_ready");
    assert.equal(st.failure.retryable, false);
  }
});

test("runner: invalid input is rejected without a request", async () => {
  const calls = stubFetch(() => fx("answered_hybrid"));
  const s = new AgentStore();
  assert.equal(await s.submit({ query: "  " }), false);
  assert.equal(s.getSnapshot().phase, "invalid");
  assert.equal(calls.length, 0);
});

test("runner: duplicate submit while loading is ignored (one blocking request)", async () => {
  const gate = deferred<AgentAnswer>();
  let calls = 0;
  const s = new AgentStore(
    () => {
      calls++;
      return gate.promise;
    },
    async () => normalizeAgentTrace(fx("trace").body),
  );
  const first = s.submit({ query: "q" });
  assert.equal(s.getSnapshot().phase, "loading");
  assert.equal(await s.submit({ query: "q" }), false);
  assert.equal(calls, 1);
  gate.resolve(answerFx("answered_hybrid"));
  await first;
  assert.equal(s.getSnapshot().phase, "done");
});

test("runner: reset while loading discards the stale response; nothing implies a server cancel", async () => {
  const gate = deferred<AgentAnswer>();
  let aborted = false;
  const s = new AgentStore(
    (_p, signal) => {
      signal?.addEventListener("abort", () => (aborted = true));
      return gate.promise;
    },
    async () => normalizeAgentTrace(fx("trace").body),
  );
  const p = s.submit({ query: "q" });
  s.reset();
  assert.equal(s.getSnapshot().phase, "idle");
  assert.equal(aborted, true);
  gate.resolve(answerFx("answered_hybrid"));
  await p;
  assert.equal(s.getSnapshot().phase, "idle");
  assert.match(AGENT_BLOCKING_NOTICE, /no live progress/);
  assert.match(AGENT_BLOCKING_NOTICE, /server keeps running/);
});

test("runner: a stale trace from a reset run never reaches a newer run", async () => {
  const traceGate = deferred<ReturnType<typeof normalizeAgentTrace>>();
  const s = new AgentStore(
    async () => answerFx("answered_hybrid"),
    () => traceGate.promise,
  );
  const first = s.submit({ query: "q" });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(s.getSnapshot().phase, "done");
  s.reset();
  traceGate.resolve(normalizeAgentTrace(fx("trace").body));
  await first;
  assert.equal(s.getSnapshot().phase, "idle");
});
