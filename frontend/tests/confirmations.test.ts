import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError, normalizeChunkSummary, normalizeDenseBuild, normalizeIndexBuild } from "../src/api.ts";
import { ActionStore, isParseConfirmation, isRunnable, isStaleChunkConfirmation, type ActionApi, type RunnableOffer } from "../src/actionRunner.ts";
import { parseOffer, planActions, type EmbeddingAvailability } from "../src/pipelineActions.ts";
import { deferred, makeDoc, type Stages } from "./docFactory.ts";
import { fixture } from "./helpers.ts";

const REAL: EmbeddingAvailability = { kind: "real", state: "not_loaded", errorCode: null };
const MOCK: EmbeddingAvailability = { kind: "mock", state: "not_loaded", errorCode: null };
const UNAVAIL: EmbeddingAvailability = { kind: "unavailable", state: "unavailable", errorCode: "embedding_backend_unavailable" };
const UNKNOWN: EmbeddingAvailability = { kind: "unknown", state: null, errorCode: null };
const ALL = [REAL, MOCK, UNAVAIL, UNKNOWN];

const text = (c: { lines: string[] } | null | undefined) => (c ? c.lines.join(" ") : "");

// ---------------------------------------------------------------- when a confirmation is required

test("Parse with no downstream state: plain Parse / Re-parse, no confirmation (all backend kinds)", () => {
  for (const e of ALL) {
    assert.equal(parseOffer(planActions(makeDoc("d", {}), e))?.confirm, null, `fresh ${e.kind}`);
    assert.equal(parseOffer(planActions(makeDoc("d", { parse: "recorded" }), e))?.confirm, null, `parsed-only ${e.kind}`);
  }
  assert.equal(parseOffer(planActions(makeDoc("d", {}), MOCK))?.id, "parse");
});

test("Re-parse with any recorded downstream stage requires confirmation, in every backend kind", () => {
  for (const downstream of [{ chunks: "recorded" }, { bm25: "recorded" }, { dense: "recorded" }, { chunks: "missing_artifact" }] as Stages[]) {
    for (const e of ALL) {
      const o = parseOffer(planActions(makeDoc("d", { parse: "recorded", ...downstream }), e));
      assert.equal(o?.id, "reparse");
      assert.ok(o?.confirm, `${JSON.stringify(downstream)} ${e.kind}`);
    }
  }
});

test("Re-parse confirmation states the consequences accurately", () => {
  const o = parseOffer(planActions(makeDoc("d", { parse: "recorded", chunks: ["recorded", 7], bm25: ["recorded", 7], dense: ["recorded", 7] }), MOCK));
  const c = o?.confirm;
  const t = text(c);
  assert.match(c?.title ?? "", /Re-parse/);
  assert.match(t, /resets: Chunks \(7\), BM25 index \(7\), Dense index \(7\)/);
  assert.match(t, /evidence and citations .* stale/i);
  assert.match(t, /chunk \(and index\) again/);
  assert.equal(c?.confirmLabel, "Re-parse and reset");
  // only the stages that exist are named
  const only = text(parseOffer(planActions(makeDoc("d", { parse: "recorded", chunks: ["recorded", 2] }), MOCK))?.confirm);
  assert.doesNotMatch(only, /BM25|Dense/);
});

test("forced re-chunk: no confirmation when nothing downstream is recorded; required once BM25 or dense is", () => {
  const find = (stages: Stages, e = MOCK) => planActions(makeDoc("d", stages), e).offers.find((o) => o.id === "rechunk");
  for (const e of ALL) assert.equal(find({ parse: "recorded", chunks: "recorded" }, e)?.confirm, null, e.kind);
  for (const e of ALL) assert.ok(find({ parse: "recorded", chunks: "recorded", bm25: "recorded" }, e)?.confirm, e.kind);
  for (const e of ALL) assert.ok(find({ parse: "recorded", chunks: "recorded", dense: "recorded" }, e)?.confirm, e.kind);
  assert.ok(find({ parse: "recorded", chunks: "unknown" })?.confirm);
});

test("forced re-chunk confirmation per embedding kind (dense recorded)", () => {
  const stages: Stages = { parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4], dense: ["recorded", 4] };
  const t = (e: EmbeddingAvailability) => text(planActions(makeDoc("d", stages), e).offers.find((o) => o.id === "rechunk")?.confirm);
  for (const e of ALL) {
    assert.match(t(e), /regenerates the chunks and marks stored evidence for this document stale/, e.kind);
    assert.match(t(e), /BM25 index is rebuilt automatically/, e.kind);
  }
  assert.match(t(REAL), /rebuilt automatically \(this can take a while\)/);
  assert.match(t(MOCK), /MOCK test vectors, which have no semantic value and are not model output/);
  assert.match(t(UNAVAIL), /cannot be rebuilt and its recorded status will be cleared/);
  assert.match(t(UNKNOWN), /only if the embedding backend is available/);
  // unknown makes no promise that it works, and does not call it mock or real
  assert.doesNotMatch(t(UNKNOWN), /MOCK|will be rebuilt automatically/);
  // real/unavailable never mention mock
  assert.doesNotMatch(t(REAL), /MOCK/);
  assert.doesNotMatch(t(UNAVAIL), /MOCK/);
});

test("the dense sentence is absent when no dense index is recorded", () => {
  const t = text(planActions(makeDoc("d", { parse: "recorded", chunks: "recorded", bm25: "recorded" }), MOCK).offers.find((o) => o.id === "rechunk")?.confirm);
  assert.doesNotMatch(t, /dense/i);
});

// ---------------------------------------------------------------- the confirm / cancel flow (store)

type Calls = { op: string; id: string; force: boolean }[];
function stub(over: Partial<ActionApi> = {}): { api: ActionApi; calls: Calls } {
  const calls: Calls = [];
  return {
    calls,
    api: {
      chunk: async (id, force) => { calls.push({ op: "chunk", id, force }); return normalizeChunkSummary(fixture("action_chunk_ok.json")); },
      bm25: async (id, force) => { calls.push({ op: "bm25", id, force }); return normalizeIndexBuild(fixture("action_bm25_rebuilt.json")); },
      dense: async (id, force) => { calls.push({ op: "dense", id, force }); return normalizeDenseBuild(fixture("action_dense_built_mock.json")); },
      ...over,
    },
  };
}
const REPLAN: Stages = { parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4], dense: ["recorded", 4] };
function rechunk(stages: Stages = REPLAN, e = MOCK): RunnableOffer {
  const o = planActions(makeDoc("a", stages), e).offers.find((x) => x.id === "rechunk");
  assert.ok(o && isRunnable(o));
  return o as RunnableOffer;
}

test("asking for confirmation sends nothing; Cancel leaves the server untouched and clears the dialog", async () => {
  const { api, calls } = stub();
  const s = new ActionStore(api);
  assert.equal(s.askConfirm("a", "rechunk"), true);
  assert.equal(s.stateOf("a").confirming, "rechunk");
  s.cancelConfirm("a");
  assert.equal(s.stateOf("a").confirming, null);
  assert.equal(s.takeConfirm("a", "rechunk"), false, "a cancelled confirmation cannot be consumed");
  assert.equal(calls.length, 0);
  assert.equal(s.isBusy("a"), false);
  assert.equal(s.stateOf("a").result, null);
  assert.equal(s.stateOf("a").failure, null);
});

test("Confirm executes exactly once with force=true; a duplicate Confirm click does nothing", async () => {
  const d = deferred<ReturnType<typeof normalizeChunkSummary>>();
  const { api, calls } = stub({ chunk: (id, force) => { calls.push({ op: "chunk", id, force }); return d.promise; } });
  const s = new ActionStore(api);
  const o = rechunk();
  s.askConfirm("a", o.id);
  let started: Promise<string>[] = [];
  for (let i = 0; i < 3; i++) {
    // what the dialog's onConfirm does, clicked three times in a row
    if (s.takeConfirm("a", o.id)) started.push(s.run("a", o, () => {}, { confirmed: true }));
  }
  assert.equal(started.length, 1);
  assert.deepEqual(calls, [{ op: "chunk", id: "a", force: true }]);
  assert.equal(s.stateOf("a").confirming, null);
  assert.equal(s.isBusy("a"), true);
  d.resolve(normalizeChunkSummary(fixture("action_chunk_ok.json")));
  assert.deepEqual(await Promise.all(started), ["succeeded"]);
  assert.equal(calls.length, 1);
});

test("even if the dialog gate were bypassed, run() refuses an unconfirmed destructive offer and a second concurrent run", async () => {
  const d = deferred<ReturnType<typeof normalizeChunkSummary>>();
  const { api, calls } = stub({ chunk: (id, force) => { calls.push({ op: "chunk", id, force }); return d.promise; } });
  const s = new ActionStore(api);
  const o = rechunk();
  assert.equal(await s.run("a", o, () => {}), "needs_confirmation");
  const first = s.run("a", o, () => {}, { confirmed: true });
  assert.equal(await s.run("a", o, () => {}, { confirmed: true }), "busy");
  assert.equal(calls.length, 1);
  d.resolve(normalizeChunkSummary(fixture("action_chunk_ok.json")));
  await first;
});

test("a confirmation cannot be opened while the document is busy, and opening one for A does not affect B", async () => {
  const d = deferred<ReturnType<typeof normalizeChunkSummary>>();
  const { api } = stub({ chunk: () => d.promise });
  const s = new ActionStore(api);
  const plain = planActions(makeDoc("a", { parse: "recorded" }), MOCK).offers.find((o) => o.id === "chunk") as RunnableOffer;
  const running = s.run("a", plain, () => {});
  assert.equal(s.askConfirm("a", "rechunk"), false);
  assert.equal(s.askConfirm("b", "rechunk"), true);
  assert.equal(s.stateOf("a").confirming, null);
  assert.equal(s.stateOf("b").confirming, "rechunk");
  assert.equal(s.takeConfirm("a", "rechunk"), false);
  d.resolve(normalizeChunkSummary(fixture("action_chunk_ok.json")));
  await running;
});

test("takeConfirm only matches the offer that was asked", () => {
  const s = new ActionStore(stub().api);
  s.askConfirm("a", "reparse");
  assert.equal(s.takeConfirm("a", "rechunk"), false);
  assert.equal(s.stateOf("a").confirming, "reparse");
  assert.equal(s.takeConfirm("a", "reparse"), true);
  assert.equal(s.takeConfirm("a", "reparse"), false);
});

test("after Confirm: loading state while running, then a scoped error on failure, and the lock is released", async () => {
  const d = deferred<ReturnType<typeof normalizeChunkSummary>>();
  const { api } = stub({ chunk: () => d.promise });
  const s = new ActionStore(api);
  let refreshed = 0;
  const o = rechunk(REPLAN, REAL);
  s.askConfirm("a", o.id);
  assert.ok(s.takeConfirm("a", o.id));
  const run = s.run("a", o, () => refreshed++, { confirmed: true });
  const st = s.stateOf("a");
  assert.equal(st.inFlight?.actionId, "rechunk");
  assert.equal(st.inFlight?.longRunning, true);
  assert.match(st.inFlight?.busyText ?? "", /Re-chunking… \(the embedding model may be loaded/);
  d.reject(new ApiError("Chunk generation failed (ref z9)", 500, "internal_error", "z9"));
  assert.equal(await run, "failed");
  const after = s.stateOf("a");
  assert.equal(after.inFlight, null);
  assert.equal(after.failure?.code, "internal_error");
  assert.match(after.failure?.message ?? "", /ref z9/);
  assert.equal(after.confirming, null);
  assert.equal(refreshed, 1, "list refreshed so earlier recorded stages show the server truth");
  assert.equal(s.stateOf("other").failure, null);
});

test("snapshot/confirm bookkeeping: forget() drops a pending confirmation; dismiss() keeps it", () => {
  const s = new ActionStore(stub().api);
  s.askConfirm("a", "rechunk");
  s.dismiss("a");
  assert.equal(s.stateOf("a").confirming, "rechunk");
  s.forget("a");
  assert.equal(s.stateOf("a").confirming, null);
});

test("ordinary Chunk stays non-forced and never needs a confirmation", async () => {
  const { api, calls } = stub();
  const s = new ActionStore(api);
  const o = planActions(makeDoc("a", { parse: "recorded" }), MOCK).offers.find((x) => x.id === "chunk") as RunnableOffer;
  assert.equal(o.confirm, null);
  assert.equal(await s.run("a", o, () => {}), "succeeded");
  assert.deepEqual(calls, [{ op: "chunk", id: "a", force: false }]);
});

test("button click (activate): confirmation-bearing offers only open the dialog; others run at once", async () => {
  const { api, calls } = stub();
  const s = new ActionStore(api);
  const destructive = rechunk();
  assert.ok(destructive.confirm);
  assert.equal(await s.activate("a", destructive, () => {}), "asked");
  assert.equal(calls.length, 0, "nothing is sent until Confirm");
  assert.equal(s.stateOf("a").confirming, "rechunk");
  assert.equal(await s.activate("a", destructive, () => {}), "asked", "a second click re-asks, never runs");
  assert.equal(calls.length, 0);
  s.cancelConfirm("a");
  const safe = rechunk({ parse: "recorded", chunks: ["recorded", 4] });
  assert.equal(safe.confirm, null);
  assert.equal(await s.activate("a", safe, () => {}), "succeeded");
  assert.deepEqual(calls, [{ op: "chunk", id: "a", force: true }]);
  const plain = planActions(makeDoc("b", { parse: "recorded" }), MOCK).offers.find((x) => x.id === "chunk") as RunnableOffer;
  assert.equal(await s.activate("b", plain, () => {}), "succeeded");
  assert.deepEqual(calls[1], { op: "chunk", id: "b", force: false });
});

test("activate refuses disabled offers and busy documents without sending anything", async () => {
  const { api, calls } = stub();
  const s = new ActionStore(api);
  const dense = planActions(makeDoc("a", { parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4] }), UNAVAIL).offers.find((o) => o.id === "dense_build") as RunnableOffer;
  assert.equal(await s.activate("a", dense, () => {}), "disabled");
  assert.equal(calls.length, 0);
});

// Regression (found by browser validation): DocumentActions' stale-confirmation effect used to cancel the
// Re-parse confirmation that App had opened, because it did not recognise that id among its own offers.
test("regression: a pending Parse/Re-parse confirmation is never stale for DocumentActions", () => {
  const offers = planActions(makeDoc("d", { parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4] }), MOCK).offers;
  assert.equal(isParseConfirmation("reparse"), true);
  assert.equal(isParseConfirmation("parse"), true);
  assert.equal(isParseConfirmation("rechunk"), false);
  assert.equal(isStaleChunkConfirmation("reparse", offers.filter(isRunnable)), false);
  assert.equal(isStaleChunkConfirmation("parse", []), false);
});

test("a chunk confirmation is stale only when the current plan no longer asks for it", () => {
  const runnable = (stages: Stages, e = MOCK, status = "ready") => planActions(makeDoc("d", stages, status), e).offers.filter(isRunnable);
  const needs = runnable({ parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4] });
  assert.equal(isStaleChunkConfirmation("rechunk", needs), false);
  assert.equal(isStaleChunkConfirmation(null, needs), false);
  assert.equal(isStaleChunkConfirmation("rechunk", runnable({ parse: "recorded", chunks: ["recorded", 4] })), true, "no downstream any more");
  assert.equal(isStaleChunkConfirmation("rechunk", runnable({ parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4] }, MOCK, "failed")), true, "document no longer ready");
  assert.equal(isStaleChunkConfirmation("rechunk", []), true, "offer gone");
});
