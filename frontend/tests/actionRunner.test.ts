import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError, normalizeChunkSummary, normalizeDenseBuild, normalizeIndexBuild } from "../src/api.ts";
import { ActionStore, isRunnable, shouldRefreshAfterFailure, type ActionApi, type RunnableOffer } from "../src/actionRunner.ts";
import { summarizeResult } from "../src/actionView.ts";
import { planActions, type EmbeddingAvailability } from "../src/pipelineActions.ts";
import { deferred, makeDoc, type Stages } from "./docFactory.ts";
import { fixture } from "./helpers.ts";

const MOCK: EmbeddingAvailability = { kind: "mock", state: "not_loaded", errorCode: null };
const REAL: EmbeddingAvailability = { kind: "real", state: "not_loaded", errorCode: null };
const UNAVAIL: EmbeddingAvailability = { kind: "unavailable", state: "unavailable", errorCode: "embedding_backend_unavailable" };

function offer(stages: Stages, id: string, emb = MOCK): RunnableOffer {
  const o = planActions(makeDoc("d", stages), emb).offers.find((x) => x.id === id);
  assert.ok(o && isRunnable(o), `offer ${id}`);
  return o as RunnableOffer;
}

const chunkS = () => normalizeChunkSummary(fixture("action_chunk_ok.json"));
const bm25S = () => normalizeIndexBuild(fixture("action_bm25_rebuilt.json"));
const denseS = () => normalizeDenseBuild(fixture("action_dense_built_mock.json"));

type Calls = { op: string; id: string; force: boolean }[];
function stubApi(over: Partial<ActionApi> = {}): { api: ActionApi; calls: Calls } {
  const calls: Calls = [];
  const api: ActionApi = {
    chunk: async (id, force) => { calls.push({ op: "chunk", id, force }); return chunkS(); },
    bm25: async (id, force) => { calls.push({ op: "bm25", id, force }); return bm25S(); },
    dense: async (id, force) => { calls.push({ op: "dense", id, force }); return denseS(); },
    ...over,
  };
  return { api, calls };
}

const PARSED: Stages = { parse: "recorded" };
const CHUNKED: Stages = { parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4] };

test("ordinary Chunk calls the api with force=false; forced rechunk (no downstream, no confirm) with force=true", async () => {
  const { api, calls } = stubApi();
  const s = new ActionStore(api);
  assert.equal(await s.run("a", offer(PARSED, "chunk"), () => {}), "succeeded");
  assert.equal(await s.run("b", offer({ parse: "recorded", chunks: ["recorded", 4] }, "rechunk"), () => {}), "succeeded");
  assert.deepEqual(calls, [{ op: "chunk", id: "a", force: false }, { op: "chunk", id: "b", force: true }]);
});

test("run: success stores a narrow summary, clears in-flight, and refreshes the list once", async () => {
  const { api } = stubApi();
  const s = new ActionStore(api);
  let refreshed = 0;
  assert.equal(await s.run("a", offer(PARSED, "chunk"), () => refreshed++), "succeeded");
  const st = s.stateOf("a");
  assert.equal(st.inFlight, null);
  assert.equal(st.failure, null);
  assert.equal(st.result?.result.kind, "chunk");
  assert.equal(refreshed, 1);
});

test("lock: same-tick double submission starts only one request for that document", async () => {
  const d = deferred<ReturnType<typeof chunkS>>();
  const { api, calls } = stubApi({ chunk: (id, force) => { calls.push({ op: "chunk", id, force }); return d.promise; } });
  const s = new ActionStore(api);
  const o = offer(PARSED, "chunk");
  const first = s.run("a", o, () => {});
  const second = await s.run("a", o, () => {}); // same tick, before any await resolved
  const third = await s.run("a", offer(CHUNKED, "dense_build"), () => {}); // a different action, same doc
  assert.equal(second, "busy");
  assert.equal(third, "busy");
  assert.equal(calls.length, 1);
  assert.equal(s.isBusy("a"), true);
  d.resolve(chunkS());
  assert.equal(await first, "succeeded");
  assert.equal(s.isBusy("a"), false);
  assert.equal(calls.length, 1);
});

test("independent documents: one in flight does not block or affect another", async () => {
  const da = deferred<ReturnType<typeof chunkS>>();
  const { api, calls } = stubApi({ chunk: (id, force) => { calls.push({ op: "chunk", id, force }); return id === "a" ? da.promise : Promise.resolve(chunkS()); } });
  const s = new ActionStore(api);
  const pa = s.run("a", offer(PARSED, "chunk"), () => {});
  assert.equal(await s.run("b", offer(PARSED, "chunk"), () => {}), "succeeded");
  assert.equal(s.isBusy("a"), true);
  assert.equal(s.isBusy("b"), false);
  assert.equal(s.stateOf("b").result?.result.kind, "chunk");
  assert.equal(s.stateOf("a").result, null);
  da.resolve(chunkS());
  await pa;
  assert.deepEqual(calls.map((c) => c.id).sort(), ["a", "b"]);
});

test("failure is scoped to its document and action; retry succeeds and clears it", async () => {
  let fail = true;
  const { api } = stubApi({
    dense: async () => { if (fail) throw new ApiError("Embedding backend is not available (ref abc)", 503, "embedding_backend_unavailable", "abc"); return denseS(); },
  });
  const s = new ActionStore(api);
  const o = offer(CHUNKED, "dense_build");
  let refreshed = 0;
  assert.equal(await s.run("a", o, () => refreshed++), "failed");
  const f = s.stateOf("a").failure;
  assert.equal(f?.code, "embedding_backend_unavailable");
  assert.equal(f?.status, 503);
  assert.equal(f?.actionId, "dense_build");
  assert.match(f?.message ?? "", /ref abc/);
  assert.equal(s.isBusy("a"), false, "lock released after failure");
  assert.equal(s.stateOf("other").failure, null, "other documents untouched");
  assert.equal(refreshed, 1, "503 may follow earlier server-side work, so the list is refreshed");
  fail = false;
  assert.equal(await s.run("a", o, () => refreshed++), "succeeded");
  assert.equal(s.stateOf("a").failure, null);
  assert.equal(s.stateOf("a").result?.result.kind, "dense");
  assert.equal(refreshed, 2);
});

test("a failure does not erase another operation's earlier result on a different document", async () => {
  const { api } = stubApi({ bm25: async () => { throw new ApiError("x", 500, "internal_error", "r1"); } });
  const s = new ActionStore(api);
  await s.run("a", offer(PARSED, "chunk"), () => {});
  await s.run("b", offer({ parse: "recorded", chunks: ["recorded", 4], bm25: "unknown" }, "bm25_rebuild"), () => {});
  assert.equal(s.stateOf("a").result?.result.kind, "chunk");
  assert.equal(s.stateOf("b").failure?.status, 500);
});

test("refresh policy: skipped only when the request cannot have changed anything", () => {
  const e = (status: number) => new ApiError("m", status, null, null);
  for (const [status, expected] of [[0, false], [400, false], [422, false], [404, true], [409, true], [500, true], [503, true]] as const) {
    assert.equal(shouldRefreshAfterFailure(e(status)), expected, String(status));
  }
  assert.equal(shouldRefreshAfterFailure(new Error("boom")), true);
});

test("failed requests that cannot have changed state do not trigger a refresh", async () => {
  const { api } = stubApi({ chunk: async () => { throw new ApiError("bad", 422, "validation_error", null); } });
  const s = new ActionStore(api);
  let refreshed = 0;
  await s.run("a", offer(PARSED, "chunk"), () => refreshed++);
  assert.equal(refreshed, 0);
  assert.equal(s.stateOf("a").failure?.code, "validation_error");
});

test("a throwing refresh callback never masks the outcome or leaks the lock", async () => {
  const { api } = stubApi();
  const s = new ActionStore(api);
  assert.equal(await s.run("a", offer(PARSED, "chunk"), () => { throw new Error("reload broke"); }), "succeeded");
  assert.equal(s.isBusy("a"), false);
});

test("disabled and confirmation-gated offers never reach the api", async () => {
  const { api, calls } = stubApi();
  const s = new ActionStore(api);
  const dense = offer(CHUNKED, "dense_build", UNAVAIL);
  assert.equal(dense.enabled, false);
  assert.equal(await s.run("a", dense, () => {}), "disabled");
  const rechunk = offer({ ...CHUNKED, dense: "recorded" }, "rechunk");
  assert.ok(rechunk.confirm);
  assert.equal(await s.run("a", rechunk, () => {}), "needs_confirmation");
  assert.equal(calls.length, 0);
  assert.equal(s.isBusy("a"), false);
  assert.equal(s.stateOf("a").failure, null);
});

test("dense indexing with real/unknown backend carries long-running busy state while in flight", async () => {
  const d = deferred<ReturnType<typeof denseS>>();
  const { api } = stubApi({ dense: () => d.promise });
  const s = new ActionStore(api);
  const p = s.run("a", offer(CHUNKED, "dense_build", REAL), () => {});
  const inflight = s.stateOf("a").inFlight;
  assert.equal(inflight?.longRunning, true);
  assert.match(inflight?.busyText ?? "", /embedding model may be loaded/);
  d.resolve(denseS());
  await p;
});

test("subscribers are notified on start and finish, and getSnapshot changes identity", async () => {
  const { api } = stubApi();
  const s = new ActionStore(api);
  let n = 0;
  const unsub = s.subscribe(() => n++);
  const before = s.getSnapshot();
  await s.run("a", offer(PARSED, "chunk"), () => {});
  assert.equal(n, 2);
  assert.notEqual(s.getSnapshot(), before);
  unsub();
  s.forget("a");
  assert.equal(n, 2);
  assert.equal(s.stateOf("a").result, null);
});

// ---------------------------------------------------------------- with the real api functions (fetch stubbed)

function stubFetch(handler: (url: string, method: string) => { status: number; body: unknown }) {
  const calls: { url: string; method: string }[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input); const method = init?.method ?? "GET";
    calls.push({ url, method });
    const r = handler(url, method);
    return new Response(JSON.stringify(r.body), { status: r.status, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  return calls;
}

test("end to end through the real client: chunk -> bm25 -> dense issue only POSTs, never GET dense-index", async () => {
  const calls = stubFetch((url) =>
    url.includes("/dense-index") ? { status: 200, body: fixture("action_dense_built_mock.json") }
      : url.includes("/index") ? { status: 200, body: fixture("action_bm25_rebuilt.json") }
        : { status: 200, body: fixture("action_chunk_ok.json") });
  const s = new ActionStore();
  await s.run("d", offer(PARSED, "chunk"), () => {});
  await s.run("d", offer({ parse: "recorded", chunks: "recorded", bm25: "unknown" }, "bm25_rebuild"), () => {});
  await s.run("d", offer(CHUNKED, "dense_build"), () => {});
  assert.deepEqual(calls.map((c) => c.method), ["POST", "POST", "POST"]);
  assert.deepEqual(calls.map((c) => c.url), ["/api/documents/d/chunks", "/api/documents/d/index?force=true", "/api/documents/d/dense-index"]);
  assert.ok(!calls.some((c) => c.method === "GET"));
});

test("no chunk text is retained: not in the store snapshot and not in the rendered summary", async () => {
  const raw = fixture<{ chunks: { text: string }[] }>("action_chunk_ok.json");
  const needle = raw.chunks[0].text.slice(0, 30);
  assert.ok(needle.length > 10);
  stubFetch(() => ({ status: 200, body: raw }));
  const s = new ActionStore();
  await s.run("d", offer(PARSED, "chunk"), () => {});
  const dump = JSON.stringify([...s.getSnapshot().entries()]);
  assert.ok(!dump.includes(needle), "snapshot must not contain chunk text");
  assert.ok(!dump.includes('"chunks":['), "snapshot has no chunks array");
  const result = s.stateOf("d").result;
  if (!result) throw new Error("expected a stored result");
  assert.ok(!JSON.stringify(summarizeResult(result.result)).includes(needle));
});

test("a failing real request surfaces the backend code/message scoped to the document", async () => {
  stubFetch(() => ({ status: 503, body: fixture("action_error_dense_unavailable.json") }));
  const s = new ActionStore();
  assert.equal(await s.run("d", offer(CHUNKED, "dense_build"), () => {}), "failed");
  assert.equal(s.stateOf("d").failure?.code, "embedding_backend_unavailable");
});

// ---------------------------------------------------------------- summaries

test("chunk summary shows count, config and warnings only", () => {
  const v = summarizeResult({ kind: "chunk", forced: false, summary: { ...chunkS(), warnings: ["page 3 is empty"] } });
  assert.match(v.headline, /^Chunks: \d+$/);
  assert.match(v.details.join(" "), /section_aware_v1/);
  assert.deepEqual(v.warnings, ["page 3 is empty"]);
  assert.equal(v.banner, null);
});

test("BM25 summary: indexed count, duration, warnings; up-to-date reports no rebuild and no duration", () => {
  const b = bm25S();
  const v = summarizeResult({ kind: "bm25", summary: { ...b, warnings: ["w1"] } });
  assert.match(v.headline, new RegExp(`indexed ${b.chunk_count} chunks`));
  assert.match(v.details.join(" "), /Build time \d+ ms/);
  assert.deepEqual(v.warnings, ["w1"]);
  const up = summarizeResult({ kind: "bm25", summary: normalizeIndexBuild(fixture("action_bm25_up_to_date.json")) });
  assert.match(up.headline, /already up to date .* nothing was rebuilt/);
  assert.equal(up.details.length, 0);
});

test("dense summary with MOCK backend: model, dimension, kind, duration and a prominent no-semantics banner", () => {
  const s = denseS();
  const v = summarizeResult({ kind: "dense", summary: { ...s, warnings: ["dw"] } });
  assert.match(v.headline, /Dense index: indexed \d+ chunks/);
  const d = v.details.join(" | ");
  assert.match(d, /Embedding backend: MOCK \(mock\//);
  assert.match(d, /Model mock\//);
  assert.match(d, /Dimension 32/);
  assert.match(d, /Build time/);
  assert.equal(v.banner?.tone, "warn");
  assert.match(v.banner?.text ?? "", /MOCK vectors.*no semantics.*not model output/);
  assert.deepEqual(v.warnings, ["dw"]);
});

test("dense summary: real backend labelled real without a mock banner; null backend is 'not reported', never guessed", () => {
  const s = denseS();
  const real = summarizeResult({ kind: "dense", summary: { ...s, embedding_backend: { kind: "real", state: "loaded", model_id: "sentence-transformers/all-MiniLM-L6-v2" } } });
  assert.match(real.details.join(" "), /Embedding backend: real \(sentence-transformers\/all-MiniLM-L6-v2\), state loaded/);
  assert.equal(real.banner, null);
  const up = summarizeResult({ kind: "dense", summary: normalizeDenseBuild(fixture("action_dense_up_to_date.json")) });
  assert.match(up.headline, /already up to date/);
  assert.match(up.details.join(" "), /not reported \(the index was already up to date/);
  assert.equal(up.banner, null);
  const unk = summarizeResult({ kind: "dense", summary: { ...s, embedding_backend: { kind: "unknown", state: null, model_id: null } } });
  assert.match(unk.details.join(" "), /kind not recognised/);
  assert.equal(unk.banner, null);
});

test("summaries never claim freshness, validation or semantic quality", () => {
  const all = [
    summarizeResult({ kind: "chunk", forced: true, summary: chunkS() }),
    summarizeResult({ kind: "bm25", summary: bm25S() }),
    summarizeResult({ kind: "dense", summary: { ...denseS(), embedding_backend: { kind: "real", state: "loaded", model_id: "m" } } }),
  ];
  for (const v of all) assert.doesNotMatch(JSON.stringify(v), /\b(fresh|validated|verified|accurate|semantic quality)\b/i);
});
