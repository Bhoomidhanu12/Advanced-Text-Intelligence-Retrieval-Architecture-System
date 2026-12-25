// Grounded QA tests. Fixtures qa_*_mock_backend.json were captured from the real FastAPI app running
// with MOCK embedding/reranker/LLM backends. They prove contract and flow only; they say nothing about
// model quality, and nothing here was produced by real Qwen.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ApiError,
  QA_ANSWER_URL,
  httpStatusOf,
  buildQaBody,
  evidenceCitationUrl,
  evidenceUrl,
  getEvidence,
  getEvidenceCitation,
  getSourceChunk,
  normalizeQaAnswer,
  normalizeQaModelStatus,
  answerQuestion,
  type QaAnswer,
  type QaParams,
} from "../src/api.ts";
import { QaStore } from "../src/qaRunner.ts";
import {
  FIRST_REQUEST_NOTICE,
  STRUCTURAL_CAVEAT,
  buildAnswerView,
  classifyQaError,
  compareSource,
  describeModelPreflight,
  describeQaModel,
  describeStepError,
  showFirstRequestNotice,
  evidenceHealth,
  headlineFor,
  qaBackendBadges,
  qaEligibleDocuments,
  removedClaimsNotice,
  sanitizeMessage,
  validateQuestion,
} from "../src/qaView.ts";
import { pageText } from "../src/searchView.ts";
import { deferred, makeDoc } from "./docFactory.ts";
import { fixture } from "./helpers.ts";

type Fx = { http_status: number; body: any };
const fx = (name: string) => fixture<Fx>(`qa_${name}_mock_backend.json`);
const answerFx = (name: string): QaAnswer => normalizeQaAnswer(fx(name).body);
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

// ---------------------------------------------------------------- request construction

test("request defaults: rerank mode is sent explicitly, query trimmed, optional fields omitted", () => {
  assert.deepEqual(buildQaBody({ query: "  why?  " }), { query: "why?", retrieval_mode: "rerank" });
});

test("both retrieval modes are sent as chosen; scope and evidence count only when set", () => {
  assert.equal(buildQaBody({ query: "q", mode: "hybrid" }).retrieval_mode, "hybrid");
  assert.equal(buildQaBody({ query: "q", mode: "rerank" }).retrieval_mode, "rerank");
  assert.deepEqual(buildQaBody({ query: "q", documentIds: ["a"], evidenceTopK: 3 }), {
    query: "q", retrieval_mode: "rerank", document_ids: ["a"], evidence_top_k: 3,
  });
  assert.equal("document_ids" in buildQaBody({ query: "q", documentIds: [] }), false);
});

test("answerQuestion POSTs to the documented endpoint with a JSON body", async () => {
  const calls = stubFetch(() => fx("answered_hybrid"));
  const a = await answerQuestion({ query: "lexical", mode: "hybrid" });
  assert.equal(a.status, "answered");
  assert.equal(calls[0].url, QA_ANSWER_URL);
  assert.equal(calls[0].method, "POST");
  assert.equal(calls[0].body.retrieval_mode, "hybrid");
});

test("question validation", () => {
  assert.ok(validateQuestion("  "));
  assert.ok(validateQuestion("x".repeat(2001)));
  assert.equal(validateQuestion("ok"), null);
});

test("only documents with both BM25 and dense indexes are offered", () => {
  const a = makeDoc("a", { bm25: "recorded", dense: "recorded" });
  const b = makeDoc("b", { bm25: "recorded" });
  assert.deepEqual(qaEligibleDocuments([a, b]).map((d) => d.document_id), ["a"]);
});

// ---------------------------------------------------------------- response states

test("answered: headline, claims with resolved citations, caveat shown, never 'verified'", () => {
  const v = buildAnswerView(answerFx("answered_rerank"), names);
  assert.equal(v.headline.kind, "answered");
  assert.ok(v.claims.length >= 1);
  assert.ok(v.claims[0].citations.length >= 1);
  assert.equal(v.claims[0].unresolvedCitationIds.length, 0);
  assert.equal(v.showCaveat, true);
  assert.match(STRUCTURAL_CAVEAT, /does not check that the evidence actually supports/);
  const text = JSON.stringify([v.headline, v.answerText, v.badges]) + STRUCTURAL_CAVEAT;
  assert.doesNotMatch(text, /\bverified\b/i);
});

test("hybrid answer reports hybrid retrieval and no reranker backend", () => {
  const a = answerFx("answered_hybrid");
  assert.equal(a.retrieval_mode, "hybrid");
  assert.equal(a.backends.some((b) => b.component === "reranker"), false);
});

test("insufficient evidence without LLM: model not invoked, no claims, no caveat", () => {
  const a = answerFx("insufficient_no_evidence");
  assert.equal(a.llm_invoked, false);
  const v = buildAnswerView(a, names);
  assert.equal(v.headline.kind, "insufficient");
  assert.match(v.headline.detail, /model was not invoked/);
  assert.equal(v.claims.length, 0);
  assert.equal(v.showCaveat, false);
  assert.ok(v.badges.some((b) => /not invoked/.test(b.text)));
  assert.ok(!v.badges.some((b) => /^LLM: (real|MOCK)/.test(b.text)));
});

test("insufficient evidence after the model ran (citation enforcement downgrade)", () => {
  const a = answerFx("insufficient_downgraded");
  assert.equal(a.llm_invoked, true);
  const v = buildAnswerView(a, names);
  assert.equal(v.headline.kind, "insufficient");
  assert.doesNotMatch(v.headline.detail, /not invoked/);
  assert.equal(v.claims.length, 0);
});

test("removed-claims notice is neutral; the removed claim text is not surfaced", () => {
  const a = answerFx("insufficient_downgraded");
  assert.equal(removedClaimsNotice(a.warnings), true);
  const v = buildAnswerView(a, names);
  assert.equal(v.removedClaims, true);
  assert.ok(v.warnings.every((w) => !/^Removed (unsupported|claim)/.test(w)));
  assert.ok(!v.warnings.some((w) => /Unsupported invented claim/.test(w)));
  assert.equal(removedClaimsNotice(["Evidence list truncated"]), false);
});

test("conflicting evidence has its own state and keeps both citations", () => {
  const v = buildAnswerView(answerFx("conflicting"), names);
  assert.equal(v.headline.kind, "conflicting");
  assert.ok(v.claims[0].citations.length >= 2);
});

test("generation_error (HTTP 200) is its own state; evidence stays inspectable; no claims", () => {
  const a = answerFx("generation_error");
  assert.equal(a.error_code, "llm_generation_failed");
  const v = buildAnswerView(a, names);
  assert.equal(v.headline.kind, "generation_error");
  assert.equal(v.claims.length, 0);
  assert.ok(v.uncited.length > 0, "retrieved evidence is shown, but as not cited");
  assert.equal(v.cited.length, 0);
});

test("unknown status is shown as unrecognised, never mapped to answered; no 'partial' state exists", () => {
  const raw = { ...fx("answered_rerank").body, status: "partially_answered" };
  const a = normalizeQaAnswer(raw);
  assert.equal(headlineFor(a).kind, "unrecognised");
  assert.equal(a.status, "partially_answered");
});

// ---------------------------------------------------------------- HTTP errors vs generation_error

test("HTTP error fixtures classify distinctly", () => {
  const kind = (name: string) => {
    const f = fx(name);
    return classifyQaError(new ApiError(f.body.error.message, f.http_status, f.body.error.code, null));
  };
  assert.equal(kind("err_blank_400").kind, "invalid");
  assert.equal(kind("err_unknown_doc_404").kind, "not_found");
  assert.equal(kind("err_bad_mode_422").kind, "invalid");
  assert.equal(kind("err_no_dense_index_409").kind, "not_ready");
  assert.equal(kind("err_no_dense_index_409").retryable, false);
  assert.equal(kind("err_llm_disabled_403").kind, "disabled");
  assert.equal(kind("err_reranker_disabled_403").kind, "disabled");
  assert.equal(kind("err_reranker_unavailable_503").kind, "model_unavailable");
  assert.equal(kind("err_reranker_unavailable_503").retryable, true);
  assert.equal(classifyQaError(new ApiError("x", 500, null, null)).kind, "server");
  assert.equal(classifyQaError(new ApiError("down", 0, "network_error", null)).kind, "unreachable");
});

test("error messages never expose filesystem paths or stack traces", () => {
  assert.doesNotMatch(sanitizeMessage("failed at C:\\Users\\me\\data\\x.json now"), /Users/);
  assert.doesNotMatch(sanitizeMessage("open /home/app/data/documents/x.pdf failed"), /home\/app/);
  assert.doesNotMatch(sanitizeMessage("boom\nTraceback (most recent call last):\n  File x"), /Traceback/);
  assert.ok(sanitizeMessage("x".repeat(1000)).length <= 301);
  const f = classifyQaError(new ApiError("bad C:\\secret\\p.txt", 400, null, null));
  assert.doesNotMatch(f.message, /secret/);
});

test("store: a 4xx/5xx envelope becomes an error state; generation_error becomes done", async () => {
  stubFetch(() => fx("err_no_dense_index_409"));
  const s = new QaStore();
  await s.submit({ query: "bm25" });
  let st = s.getSnapshot();
  assert.ok(st.phase === "error" && st.failure.kind === "not_ready");

  stubFetch(() => fx("generation_error"));
  const s2 = new QaStore();
  await s2.submit({ query: "lexical" });
  st = s2.getSnapshot();
  assert.ok(st.phase === "done" && st.answer.status === "generation_error");
});

test("store: network failure -> unreachable, then retry succeeds", async () => {
  let down = true;
  stubFetch(() => (down ? "network" : fx("answered_rerank")));
  const s = new QaStore();
  await s.submit({ query: "q" });
  let st = s.getSnapshot();
  assert.ok(st.phase === "error" && st.failure.kind === "unreachable");
  down = false;
  assert.equal(await s.retry(), true);
  st = s.getSnapshot();
  assert.equal(st.phase, "done");
});

test("invalid API response (not a QA answer) is a bad_response error, not a fabricated answer", async () => {
  stubFetch(() => ({ http_status: 200, body: { hello: "world" } }));
  const s = new QaStore();
  await s.submit({ query: "q" });
  const st = s.getSnapshot();
  assert.ok(st.phase === "error" && st.failure.kind === "bad_response");
  for (const bad of [null, { status: "answered" }]) {
    let thrown: unknown = null;
    try { normalizeQaAnswer(bad); } catch (e) { thrown = e; }
    assert.ok(thrown instanceof ApiError);
  }
});

// ---------------------------------------------------------------- store: duplicates, reset, stale

const answered = (): QaAnswer => answerFx("answered_rerank");
const params: QaParams = { query: "q" };

test("empty question is rejected without calling the API", async () => {
  let calls = 0;
  const s = new QaStore(async () => { calls++; return answered(); });
  assert.equal(await s.submit({ query: "   " }), false);
  assert.equal(calls, 0);
  assert.equal(s.getSnapshot().phase, "invalid");
});

test("duplicate submit while loading is ignored", async () => {
  const d = deferred<QaAnswer>();
  let calls = 0;
  const s = new QaStore(() => { calls++; return d.promise; });
  const first = s.submit(params);
  assert.equal(s.getSnapshot().phase, "loading");
  assert.equal(await s.submit(params), false);
  assert.equal(await s.retry(), false);
  assert.equal(calls, 1);
  d.resolve(answered());
  await first;
  assert.equal(s.getSnapshot().phase, "done");
});

test("reset discards an in-flight response (stale result protection) and aborts the request", async () => {
  const d = deferred<QaAnswer>();
  let signal: AbortSignal | undefined;
  const s = new QaStore((_p, sig) => { signal = sig; return d.promise; });
  const p = s.submit(params);
  s.reset();
  assert.equal(signal?.aborted, true);
  d.resolve(answered());
  await p;
  assert.equal(s.getSnapshot().phase, "idle");
});

test("a late response from a reset run cannot overwrite a newer run", async () => {
  const first = deferred<QaAnswer>();
  const second = deferred<QaAnswer>();
  let n = 0;
  const s = new QaStore(() => (++n === 1 ? first.promise : second.promise));
  const p1 = s.submit({ query: "one" });
  s.reset();
  const p2 = s.submit({ query: "two" });
  second.resolve(answerFx("answered_hybrid"));
  await p2;
  first.resolve(answerFx("conflicting"));
  await p1;
  const st = s.getSnapshot();
  assert.ok(st.phase === "done" && st.answer.status === "answered" && st.params.query === "two");
});

test("clear after a finished answer returns to idle and allows a new question", async () => {
  const s = new QaStore(async () => answered());
  await s.submit(params);
  s.reset();
  assert.equal(s.getSnapshot().phase, "idle");
  assert.equal(await s.submit(params), true);
});

// ---------------------------------------------------------------- cited vs uncited evidence

function withExtraEvidence(a: QaAnswer): QaAnswer {
  const base = a.evidence[0];
  return { ...a, evidence: [...a.evidence, { ...base, evidence_id: "extra-uncited", source_text: "Unrelated passage." }] };
}

test("cited evidence is separated from retrieved-but-uncited evidence", () => {
  const v = buildAnswerView(withExtraEvidence(answered()), names);
  assert.deepEqual(v.cited.map((e) => e.evidence.evidence_id), answered().evidence_ids);
  assert.deepEqual(v.uncited.map((e) => e.evidence.evidence_id), ["extra-uncited"]);
});

test("cited ids with no record in the response are listed, not fabricated", () => {
  const a = answered();
  const v = buildAnswerView({ ...a, evidence: [] }, names);
  assert.deepEqual(v.citedWithoutRecord.sort(), [...a.evidence_ids].sort());
  assert.equal(v.cited.length, 0);
  assert.ok(v.claims[0].citations[0].evidence === null);
});

test("a claim citing a citation id the response did not return reports it as unresolved", () => {
  const a = answered();
  const claims = [{ ...a.claims[0], citation_ids: [...a.claims[0].citation_ids, "ghost"] }];
  const v = buildAnswerView({ ...a, claims }, names);
  assert.deepEqual(v.claims[0].unresolvedCitationIds, ["ghost"]);
});

// ---------------------------------------------------------------- citation -> evidence -> chunk

test("citation → evidence → chunk path resolves through the real endpoints' shapes", async () => {
  const a = answered();
  const eid = a.evidence_ids[0];
  const cit = a.citations[0];
  const calls = stubFetch((url) => {
    if (url === evidenceCitationUrl(eid)) return fx("evidence_citation");
    if (url === evidenceUrl(eid)) return fx("evidence_record");
    return fx("chunk");
  });
  const [c, e, ch] = await Promise.all([getEvidenceCitation(eid), getEvidence(eid), getSourceChunk(cit.document_id, cit.chunk_id)]);
  assert.equal(c.evidence_id, eid);
  assert.equal(e.chunk_id, ch.chunk_id);
  assert.equal(compareSource(e.source_text, ch.text), "identical");
  assert.equal(calls.length, 3);
  assert.ok(calls.every((x) => x.method === "GET"));
});

test("missing evidence record (404) surfaces as an error; nothing is substituted", async () => {
  stubFetch(() => fx("err_evidence_404"));
  await assert.rejects(getEvidence("doesnotexist"), (e: unknown) => e instanceof ApiError && e.status === 404 && e.code === "evidence_not_found");
});

test("source comparison never guesses: missing side → unavailable; changed text → differs", () => {
  assert.equal(compareSource(null, "x"), "unavailable");
  assert.equal(compareSource("x", null), "unavailable");
  assert.equal(compareSource("a", "b"), "differs");
});

test("stale and invalid evidence are flagged, never shown as support", () => {
  const base = { stale: false, validation_status: "valid", warnings: [] as string[] };
  assert.equal(evidenceHealth(base), "ok");
  assert.equal(evidenceHealth({ ...base, warnings: ["w"] }), "warnings");
  assert.equal(evidenceHealth({ ...base, validation_status: "valid_with_warnings" }), "warnings");
  assert.equal(evidenceHealth({ ...base, stale: true }), "stale");
  assert.equal(evidenceHealth({ ...base, validation_status: "stale" }), "stale");
  assert.equal(evidenceHealth({ ...base, validation_status: "invalid" }), "invalid");
  assert.equal(evidenceHealth({ ...base, validation_status: "???" }), "unknown");
  const a = answered();
  const staleCit = { ...a.citations[0], stale: true };
  const v = buildAnswerView({ ...a, citations: [staleCit] }, names);
  assert.equal(v.claims[0].citations[0].health, "stale");
});

// ---------------------------------------------------------------- pages are 1-based

test("pages: 0-based physical index is converted; backend display_label is not used as the page", () => {
  const a = answered();
  const cit = a.citations[0];
  assert.deepEqual(cit.physical_page_indices.slice(0, 1).length, 1);
  assert.match(cit.display_label ?? "", /physical p\. \d/); // the backend label (kept, not rendered)
  const v = buildAnswerView(a, names);
  const idx = cit.physical_page_indices[0];
  assert.ok(v.claims[0].citations[0].location.includes(`physical page ${idx + 1}`));
  assert.ok(v.cited[0].location.includes(`physical page ${v.cited[0].evidence.physical_page_indices[0] + 1}`));
  assert.equal(pageText({ physical_page_indices: [0], page_labels: [null] }), "physical page 1");
  assert.equal(pageText({ physical_page_indices: [], page_labels: [] }), "page not reported");
});

test("document names come from the library when known, else the id (nothing invented)", () => {
  const a = answered();
  const id = a.citations[0].document_id;
  assert.equal(buildAnswerView(a, new Map([[id, "handbook.pdf"]])).claims[0].citations[0].documentName, "handbook.pdf");
  assert.equal(buildAnswerView(a, new Map()).claims[0].citations[0].documentName, id);
});

// ---------------------------------------------------------------- backend indicators

test("captured mock backends are labelled MOCK, never real", () => {
  const badges = qaBackendBadges(answered());
  assert.equal(badges.length, 3);
  assert.ok(badges.every((b) => /MOCK/.test(b.text) && b.tone === "warn"));
});

test("real and unavailable backends are labelled as such; missing LLM info is stated", () => {
  const mk = (kind: string, component = "llm") => ({
    backends: [{ component, kind, model_id: "m", device: "cuda" }] as any, llm_invoked: true as boolean | null,
  });
  assert.match(qaBackendBadges(mk("real"))[0].text, /^LLM: real · m · cuda/);
  assert.match(qaBackendBadges(mk("unavailable"))[0].text, /UNAVAILABLE/);
  assert.ok(qaBackendBadges(mk("real", "embedding")).some((b) => /LLM backend not reported/.test(b.text)));
});

test("QA model status: mock / real / unavailable / disabled are distinct and never say validated", () => {
  const m = normalizeQaModelStatus(fx("model_status").body);
  assert.equal(describeQaModel(m).tone, "warn");
  assert.match(describeQaModel(m).text, /MOCK/);
  const real = describeQaModel({ ...m, backend_kind: "real", loaded: false });
  assert.match(real.text, /not loaded yet/);
  assert.doesNotMatch(real.text, /validated\b(?!\.)/);
  assert.match(describeQaModel({ ...m, backend_kind: "real", loaded: true }).text, /Loaded does not mean validated/);
  assert.equal(describeQaModel({ ...m, backend_kind: "unavailable", backend_error: "no torch" }).tone, "danger");
  assert.equal(describeQaModel({ ...m, enabled: false }).tone, "danger");
  assert.match(FIRST_REQUEST_NOTICE, /first question/);
});

test("model status with missing fields stays unknown rather than assumed", () => {
  const m = normalizeQaModelStatus({});
  assert.equal(m.loaded, null);
  assert.equal(describeQaModel(m).tone, "muted");
});

// ---------------------------------------------------------------- warnings & timings

test("generic warnings are shown (sanitised); timings omit generation when the LLM was not invoked", () => {
  const v = buildAnswerView(answerFx("insufficient_no_evidence"), names);
  assert.ok(v.warnings.length > 0);
  assert.ok(!v.timings.some((t) => /generation/.test(t)));
  const w = buildAnswerView(answered(), names);
  assert.ok(w.timings.some((t) => /generation/.test(t)));
});

// ---------------------------------------------------------------- resource errors keep the HTTP status

test("httpStatusOf returns the real status; non-API errors give null", () => {
  assert.equal(httpStatusOf(new ApiError("x", 404, "evidence_not_found", null)), 404);
  assert.equal(httpStatusOf(new ApiError("x", 0, "network_error", null)), 0);
  assert.equal(httpStatusOf(new Error("not found")), null);
  assert.equal(httpStatusOf("404"), null);
});

test("source-path steps: only a real 404 means 'not found'; message text never decides", () => {
  assert.match(describeStepError(404, "Evidence not found"), /^not found; the record may have been removed or invalidated \(Evidence not found\)$/);
  assert.match(describeStepError(404, "anything at all"), /^not found;/);
  // a 500/network error whose message merely contains the words must NOT be treated as 404
  assert.doesNotMatch(describeStepError(500, "document not found in cache layer"), /^not found;/);
  assert.doesNotMatch(describeStepError(0, "Cannot reach the API"), /^not found;/);
  assert.doesNotMatch(describeStepError(null, "Not found"), /^not found;/);
  // sanitisation is preserved
  assert.doesNotMatch(describeStepError(404, "x C:\\secret\\f.json"), /secret/);
  assert.doesNotMatch(describeStepError(500, "boom C:\\secret\\f.json"), /secret/);
});

// ---------------------------------------------------------------- model status pre-flight

test("failed model-status request is 'unknown', not loading, and not loaded/not-loaded", () => {
  const b = describeModelPreflight({ status: "error", data: null, error: "Cannot reach the API (is the backend running?)" });
  assert.equal(b.tone, "warn");
  assert.match(b.text, /unknown/);
  assert.doesNotMatch(b.text, /Checking|not loaded|loaded:/);
});

test("a failed refresh ignores stale earlier data instead of repeating it", () => {
  const stale = normalizeQaModelStatus({ ...fx("model_status").body, backend_kind: "real", loaded: true });
  const b = describeModelPreflight({ status: "error", data: stale, error: "HTTP 500" });
  assert.match(b.text, /unknown/);
  assert.doesNotMatch(b.text, /real and loaded/);
});

test("pending status says checking; ready status delegates to the model description", () => {
  assert.match(describeModelPreflight({ status: "loading", data: null, error: null }).text, /Checking/);
  const m = normalizeQaModelStatus(fx("model_status").body);
  assert.deepEqual(describeModelPreflight({ status: "ready", data: m, error: null }), describeQaModel(m));
});

test("status error text is sanitised", () => {
  const b = describeModelPreflight({ status: "error", data: null, error: "failed at C:\\Users\\me\\x" });
  assert.doesNotMatch(b.text, /Users/);
});

test("first-request notice is independent of the status request and is not stuck", () => {
  assert.equal(showFirstRequestNotice(null, false), true); // status unknown/failed: latency still possible
  assert.equal(showFirstRequestNotice({ loaded: null }, false), true);
  assert.equal(showFirstRequestNotice({ loaded: false }, false), true);
  assert.equal(showFirstRequestNotice({ loaded: true }, false), false);
  assert.equal(showFirstRequestNotice(null, true), false); // the LLM already ran this session
  assert.equal(showFirstRequestNotice({ loaded: false }, true), false);
});

test("a loaded model is described as loaded, never as validated or verified", () => {
  const m = normalizeQaModelStatus({ ...fx("model_status").body, backend_kind: "real", loaded: true });
  const t = describeModelPreflight({ status: "ready", data: m, error: null }).text;
  assert.match(t, /Loaded does not mean validated/);
  assert.doesNotMatch(t, /\bverified\b/i);
});
