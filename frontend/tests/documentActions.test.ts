// Component rendering tests. There is no DOM library (and none may be installed), so the real
// DocumentActions.tsx is bundled with the esbuild already in node_modules and rendered to static
// HTML with react-dom/server. State is driven through the real ActionStore, so these cover what the
// component *shows* for a given store/plan state. They cannot click buttons or run effects; that is
// covered by the store tests (lock/refresh logic) and, later, by browser runtime validation.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { buildSync } from "esbuild";
import { ApiError, normalizeChunkSummary, normalizeDenseBuild, normalizeIndexBuild } from "../src/api.ts";
import type { ActionApi, ActionStore, RunnableOffer } from "../src/actionRunner.ts";
import type { EmbeddingAvailability } from "../src/pipelineActions.ts";
import { deferred, makeDoc, type Stages } from "./docFactory.ts";
import { fixture } from "./helpers.ts";

type Bundle = {
  render(p: { doc: ReturnType<typeof makeDoc>; embedding: EmbeddingAvailability; store: ActionStore; locked?: boolean; onChanged?: () => void }): string;
  newStore(api: ActionApi): ActionStore;
  offerFor(doc: ReturnType<typeof makeDoc>, e: EmbeddingAvailability, id: string): RunnableOffer;
};

const root = fileURLToPath(new URL("..", import.meta.url));
const built = buildSync({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from "react-dom/server";
      import { createElement } from "react";
      import DocumentActions from "./src/components/DocumentActions";
      import { ActionStore } from "./src/actionRunner";
      import { planActions } from "./src/pipelineActions";
      export function render(p) { return renderToStaticMarkup(createElement(DocumentActions, { onChanged: () => {}, ...p })); }
      export function newStore(api) { return new ActionStore(api); }
      export function offerFor(doc, e, id) { return planActions(doc, e).offers.find((o) => o.id === id); }
    `,
    resolveDir: root,
    loader: "ts",
  },
  bundle: true,
  write: false,
  platform: "node",
  format: "cjs",
  jsx: "automatic",
  define: { "process.env.NODE_ENV": '"production"' },
  logLevel: "silent",
});
const mod: { exports: unknown } = { exports: {} };
// eslint-disable-next-line no-new-func
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, createRequire(import.meta.url));
const B = mod.exports as Bundle;

const MOCK: EmbeddingAvailability = { kind: "mock", state: "not_loaded", errorCode: null };
const REAL: EmbeddingAvailability = { kind: "real", state: "not_loaded", errorCode: null };
const UNAVAIL: EmbeddingAvailability = { kind: "unavailable", state: "unavailable", errorCode: "embedding_backend_unavailable" };
const UNKNOWN: EmbeddingAvailability = { kind: "unknown", state: null, errorCode: null };

const CHUNKED: Stages = { parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4] };
const api = (over: Partial<ActionApi> = {}): ActionApi => ({
  chunk: async () => normalizeChunkSummary(fixture("action_chunk_ok.json")),
  bm25: async () => normalizeIndexBuild(fixture("action_bm25_rebuilt.json")),
  dense: async () => normalizeDenseBuild(fixture("action_dense_built_mock.json")),
  ...over,
});

/** the <button ...>label</button> element for a label, or null */
function button(html: string, label: string): string | null {
  const m = html.match(new RegExp(`<button[^>]*>${label.replace(/[()]/g, "\\$&")}</button>`));
  return m ? m[0] : null;
}
const isDisabled = (b: string | null) => b !== null && /\sdisabled(=|\s|>)/.test(b);

test("available actions render as enabled buttons; the plain Chunk offer has no force semantics in its label", () => {
  const d = makeDoc("a", { parse: "recorded" });
  const html = B.render({ doc: d, embedding: MOCK, store: B.newStore(api()) });
  const chunk = button(html, "Chunk");
  assert.ok(chunk, html);
  assert.equal(isDisabled(chunk), false);
  assert.equal(button(html, "Re-chunk (force)"), null);
  assert.doesNotMatch(html, /Re-parse|>Parse</, "parse stays on the existing row buttons");
});

test("recorded chunks: only the explicit forced re-chunk is offered (no plain Chunk)", () => {
  const html = B.render({ doc: makeDoc("a", { parse: "recorded", chunks: ["recorded", 4] }), embedding: MOCK, store: B.newStore(api()) });
  assert.ok(button(html, "Re-chunk (force)"));
  assert.equal(button(html, "Chunk"), null);
});

test("dense is disabled with the reason for UNAVAILABLE and UNKNOWN backends; BM25 repair stays enabled", () => {
  const d = makeDoc("a", { parse: "recorded", chunks: ["recorded", 4], bm25: "missing_artifact" });
  for (const [e, reason] of [[UNAVAIL, /unavailable \(embedding_backend_unavailable\).*BM25 indexing is unaffected/], [UNKNOWN, /status is unknown/]] as const) {
    const html = B.render({ doc: d, embedding: e, store: B.newStore(api()) });
    assert.equal(isDisabled(button(html, "Build dense index")), true, e.kind);
    assert.match(html, reason);
    assert.equal(isDisabled(button(html, "Rebuild BM25 index")), false, e.kind);
  }
});

test("mock embedding shows the no-semantics warning before dense is run; real shows a long-running hint instead", () => {
  const d = makeDoc("a", CHUNKED);
  const mock = B.render({ doc: d, embedding: MOCK, store: B.newStore(api()) });
  assert.match(mock, /banner tone-warn[^>]*>[^<]*MOCK[^<]*no semantics/);
  assert.equal(isDisabled(button(mock, "Build dense index")), false);
  const real = B.render({ doc: d, embedding: REAL, store: B.newStore(api()) });
  assert.match(real, /first run may take a long time/);
  assert.doesNotMatch(real, /MOCK/);
});

test("confirmation-gated actions are enabled and announce a dialog; no dialog is shown until asked", () => {
  const d = makeDoc("a", { ...CHUNKED, dense: "recorded" });
  const html = B.render({ doc: d, embedding: MOCK, store: B.newStore(api()) });
  const b = button(html, "Re-chunk (force)");
  assert.ok(b);
  assert.equal(isDisabled(b), false);
  assert.match(b ?? "", /aria-haspopup="dialog"/);
  assert.doesNotMatch(html, /alertdialog/);
  assert.doesNotMatch(html, /not available in this build/);
});

test("legacy document without pipeline: no buttons, an explanatory hint", () => {
  const legacy = { ...makeDoc("a", {}), pipeline: undefined };
  const html = B.render({ doc: legacy, embedding: MOCK, store: B.newStore(api()) });
  assert.doesNotMatch(html, /<button/);
  assert.match(html, /not reported by this backend version/);
});

test("non-ready document: every action disabled with the status reason", () => {
  const html = B.render({ doc: makeDoc("a", CHUNKED, "failed"), embedding: MOCK, store: B.newStore(api()) });
  assert.match(html, /Document status is &quot;failed&quot;/);
  for (const m of html.match(/<button[^>]*>[^<]*<\/button>/g) ?? []) assert.equal(isDisabled(m), true, m);
});

test("locked prop disables otherwise-enabled actions", () => {
  const html = B.render({ doc: makeDoc("a", { parse: "recorded" }), embedding: MOCK, store: B.newStore(api()), locked: true });
  assert.equal(isDisabled(button(html, "Chunk")), true);
});

test("in flight: that document shows a busy state and disabled buttons; another document is unaffected", async () => {
  const d1 = deferred<ReturnType<typeof normalizeChunkSummary>>();
  const store = B.newStore(api({ chunk: () => d1.promise }));
  const a = makeDoc("a", { parse: "recorded" });
  const b = makeDoc("b", { parse: "recorded" });
  const run = store.run("a", B.offerFor(a, REAL, "chunk"), () => {});
  const htmlA = B.render({ doc: a, embedding: REAL, store });
  const htmlB = B.render({ doc: b, embedding: REAL, store });
  assert.match(htmlA, /role="status"[^>]*>Chunking… \(the embedding model may be loaded on first use/);
  assert.match(htmlA, /synchronous and has no progress indicator/);
  assert.match(htmlA, /aria-busy="true"[^>]*>Working…/);
  for (const m of htmlA.match(/<button[^>]*>[^<]*<\/button>/g) ?? []) assert.equal(isDisabled(m), true, m);
  assert.equal(isDisabled(button(htmlB, "Chunk")), false);
  assert.doesNotMatch(htmlB, /Working…|role="status"/);
  d1.resolve(normalizeChunkSummary(fixture("action_chunk_ok.json")));
  await run;
  const after = B.render({ doc: a, embedding: REAL, store });
  assert.doesNotMatch(after, /Working…/);
});

test("mock-embedding busy text for dense says MOCK and is not flagged as long-running", async () => {
  const dd = deferred<ReturnType<typeof normalizeDenseBuild>>();
  const store = B.newStore(api({ dense: () => dd.promise }));
  const d = makeDoc("a", CHUNKED);
  const run = store.run("a", B.offerFor(d, MOCK, "dense_build"), () => {});
  const html = B.render({ doc: d, embedding: MOCK, store });
  assert.match(html, /Building dense index with MOCK vectors…/);
  assert.doesNotMatch(html, /no progress indicator/);
  dd.resolve(normalizeDenseBuild(fixture("action_dense_built_mock.json")));
  await run;
});

test("success summaries render for chunk, BM25 and dense, including warnings and backend kind", async () => {
  const store = B.newStore(api({
    chunk: async () => ({ ...normalizeChunkSummary(fixture("action_chunk_ok.json")), warnings: ["chunk warning X"] }),
    bm25: async () => ({ ...normalizeIndexBuild(fixture("action_bm25_rebuilt.json")), warnings: ["bm25 warning Y"] }),
    dense: async () => ({ ...normalizeDenseBuild(fixture("action_dense_built_mock.json")), warnings: ["dense warning Z"] }),
  }));
  const run = async (id: string, stages: Stages, offerId: string) => {
    const d = makeDoc(id, stages);
    await store.run(id, B.offerFor(d, MOCK, offerId), () => {});
    return B.render({ doc: d, embedding: MOCK, store });
  };
  const c = await run("c", { parse: "recorded" }, "chunk");
  assert.match(c, /Chunks: \d+/);
  assert.match(c, /section_aware_v1/);
  assert.match(c, /chunk warning X/);
  const b = await run("b", { parse: "recorded", chunks: ["recorded", 4], bm25: "unknown" }, "bm25_rebuild");
  assert.match(b, /BM25 index: indexed \d+ chunks/);
  assert.match(b, /Build time \d+ ms/);
  assert.match(b, /bm25 warning Y/);
  const d = await run("d", CHUNKED, "dense_build");
  assert.match(d, /Dense index: indexed \d+ chunks/);
  assert.match(d, /Embedding backend: MOCK/);
  assert.match(d, /Dimension 32/);
  assert.match(d, /Model mock\//);
  assert.match(d, /dense warning Z/);
  assert.match(d, /banner tone-warn[^>]*>MOCK vectors: this dense index has no semantics/);
});

test("failure renders scoped to the document with the code's message; retry result replaces it", async () => {
  let fail = true;
  const store = B.newStore(api({
    dense: async () => { if (fail) throw new ApiError("Embedding backend is unavailable (ref r1)", 503, "embedding_backend_unavailable", "r1"); return normalizeDenseBuild(fixture("action_dense_built_mock.json")); },
  }));
  const a = makeDoc("a", CHUNKED);
  const b = makeDoc("b", CHUNKED);
  await store.run("a", B.offerFor(a, MOCK, "dense_build"), () => {});
  const html = B.render({ doc: a, embedding: MOCK, store });
  assert.match(html, /role="alert"[^>]*>Build dense index failed: Embedding backend is unavailable \(ref r1\)/);
  assert.doesNotMatch(B.render({ doc: b, embedding: MOCK, store }), /failed:/);
  assert.equal(isDisabled(button(html, "Build dense index")), false, "retry is possible");
  fail = false;
  await store.run("a", B.offerFor(a, MOCK, "dense_build"), () => {});
  const after = B.render({ doc: a, embedding: MOCK, store });
  assert.doesNotMatch(after, /failed:/);
  assert.match(after, /Dense index: indexed/);
});

test("rendered output never contains chunk text after a chunk run", async () => {
  const raw = fixture<{ chunks: { text: string }[] }>("action_chunk_ok.json");
  const needle = raw.chunks[0].text.slice(0, 30);
  const store = B.newStore({ ...api(), chunk: async () => normalizeChunkSummary(raw) });
  const a = makeDoc("a", { parse: "recorded" });
  await store.run("a", B.offerFor(a, MOCK, "chunk"), () => {});
  assert.ok(!B.render({ doc: a, embedding: MOCK, store }).includes(needle));
  assert.ok(!JSON.stringify([...store.getSnapshot().entries()]).includes(needle));
});

// ---------------------------------------------------------------- confirmation dialog (rendered state)

const dlgDoc = () => makeDoc("a", { ...CHUNKED, dense: "recorded" }); // re-chunk needs confirmation here

test("opening the confirmation renders an accessible modal with Cancel and Confirm and the plan's wording", () => {
  const store = B.newStore(api());
  assert.equal(store.askConfirm("a", "rechunk"), true);
  const html = B.render({ doc: dlgDoc(), embedding: MOCK, store });
  assert.match(html, /role="alertdialog"[^>]*aria-modal="true"/);
  const labelled = html.match(/aria-labelledby="([^"]+)"/)?.[1];
  const described = html.match(/aria-describedby="([^"]+)"/)?.[1];
  assert.ok(labelled && described);
  assert.match(html, new RegExp(`<h3 id="${labelled}">Force re-chunk this document\\?</h3>`));
  assert.match(html, new RegExp(`<div id="${described}">`));
  assert.match(html, /Document: a\.pdf/);
  assert.match(html, />Cancel<\/button>/);
  assert.match(html, /<button[^>]*class="danger"[^>]*>Re-chunk<\/button>/);
  assert.match(html, /marks stored evidence for this document stale/);
  assert.match(html, /BM25 index is rebuilt automatically/);
  assert.match(html, /MOCK test vectors, which have no semantic value/);
});

test("the dialog follows the embedding kind: unavailable/unknown/real wording", () => {
  const text = (e: EmbeddingAvailability) => {
    const store = B.newStore(api());
    store.askConfirm("a", "rechunk");
    return B.render({ doc: dlgDoc(), embedding: e, store });
  };
  assert.match(text(UNAVAIL), /cannot be rebuilt and its recorded status will be cleared/);
  assert.match(text(UNKNOWN), /only if the embedding backend is available/);
  assert.doesNotMatch(text(UNKNOWN), /MOCK test vectors/);
  assert.match(text(REAL), /rebuilt automatically \(this can take a while\)/);
});

test("no dialog when the plan no longer needs a confirmation, or the action is disabled, or something is running", async () => {
  const store = B.newStore(api());
  store.askConfirm("a", "rechunk");
  // same state but no recorded downstream stage: re-chunk needs no confirmation, so the stale request is not shown
  const plain = makeDoc("a", { parse: "recorded", chunks: ["recorded", 4] });
  assert.doesNotMatch(B.render({ doc: plain, embedding: MOCK, store }), /alertdialog/);
  // a non-ready document: disabled offer, no dialog
  assert.doesNotMatch(B.render({ doc: makeDoc("a", { ...CHUNKED, dense: "recorded" }, "failed"), embedding: MOCK, store }), /alertdialog/);
  // asking is refused while something runs for that document
  const dd = deferred<ReturnType<typeof normalizeChunkSummary>>();
  const s2 = B.newStore(api({ chunk: () => dd.promise }));
  const run = s2.run("a", B.offerFor(makeDoc("a", { parse: "recorded" }), MOCK, "chunk"), () => {});
  assert.equal(s2.askConfirm("a", "rechunk"), false);
  dd.resolve(normalizeChunkSummary(fixture("action_chunk_ok.json")));
  await run;
});

test("other documents never show this document's dialog", () => {
  const store = B.newStore(api());
  store.askConfirm("a", "rechunk");
  const other = makeDoc("b", { ...CHUNKED, dense: "recorded" });
  assert.doesNotMatch(B.render({ doc: other, embedding: MOCK, store }), /alertdialog/);
});
