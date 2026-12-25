import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeBackendReport, normalizeSummary, type DocumentSummary, type StageState } from "../src/api.ts";
import {
  embeddingAvailability,
  planActions,
  type ActionOffer,
  type EmbeddingAvailability,
} from "../src/pipelineActions.ts";
import { fixture } from "./helpers.ts";

type StageSpec = StageState | [StageState, number | null] | [StageState, number | null, string | null];
type Stages = Partial<Record<"parse" | "chunks" | "bm25" | "dense", StageSpec>>;

function doc(stages: Stages, status = "ready"): DocumentSummary {
  const mk = (s: StageSpec | undefined) => {
    const [state, count, note]: [StageState, number | null, string | null] = Array.isArray(s) ? [s[0], s[1], s[2] ?? null] : [s ?? "not_run", null, null];
    return { state, source: state === "not_run" || state === "unknown" ? "metadata" : "metadata+artifact_check", recorded_status: state === "not_run" ? null : "x", count: count ?? null, artifact_checked: state === "recorded" || state === "missing_artifact", note: note ?? null };
  };
  return normalizeSummary({
    document_id: "d1", original_filename: "d1.pdf", size_bytes: 1, status, created_at: "", page_count: 1, error_message: null,
    pipeline: { parse: mk(stages.parse), chunks: mk(stages.chunks), bm25: mk(stages.bm25), dense: mk(stages.dense), note: "n" },
  });
}

const REAL: EmbeddingAvailability = { kind: "real", state: "not_loaded", errorCode: null };
const REAL_LOADED: EmbeddingAvailability = { kind: "real", state: "loaded", errorCode: null };
const MOCK: EmbeddingAvailability = { kind: "mock", state: "not_loaded", errorCode: null };
const UNAVAIL: EmbeddingAvailability = { kind: "unavailable", state: "unavailable", errorCode: "embedding_backend_unavailable" };
const UNKNOWN: EmbeddingAvailability = { kind: "unknown", state: null, errorCode: null };

const ids = (offers: ActionOffer[]) => offers.map((o) => o.id);
const get = (offers: ActionOffer[], id: string): ActionOffer => {
  const o = offers.find((x) => x.id === id);
  assert.ok(o, `offer ${id} present in ${JSON.stringify(ids(offers))}`);
  return o as ActionOffer;
};

// ---------------------------------------------------------------- embedding availability

test("embeddingAvailability from real backend-report fixtures", () => {
  assert.equal(embeddingAvailability(normalizeBackendReport(fixture("backends_mock.json"))).kind, "mock");
  const real = embeddingAvailability(normalizeBackendReport(fixture("backends_real_not_loaded.json")));
  assert.deepEqual([real.kind, real.state], ["real", "not_loaded"]);
  const un = embeddingAvailability(normalizeBackendReport(fixture("backends_unavailable.json")));
  assert.deepEqual([un.kind, un.errorCode], ["unavailable", "embedding_backend_unavailable"]);
});

test("embeddingAvailability: missing/odd reports are 'unknown', never assumed real or mock", () => {
  assert.equal(embeddingAvailability(null).kind, "unknown");
  assert.equal(embeddingAvailability(undefined).kind, "unknown");
  assert.equal(embeddingAvailability({ backends: [] }).kind, "unknown");
  assert.equal(embeddingAvailability({ backends: [{ component: "llm", kind: "real" } as never] }).kind, "unknown");
  assert.equal(embeddingAvailability({ backends: [{ component: "embedding", kind: "quantum" } as never] }).kind, "unknown");
});

// ---------------------------------------------------------------- legacy / document status

test("legacy summary without pipeline: no actions, explanatory hint", () => {
  const legacy = normalizeSummary({ document_id: "a", original_filename: "a.pdf", size_bytes: 1, status: "ready", created_at: "", page_count: null, error_message: null });
  const p = planActions(legacy, REAL);
  assert.deepEqual(p.offers, []);
  assert.match(p.hint ?? "", /not reported by this backend version/);
});

test("a document that is not 'ready' has every action disabled with the status as the reason", () => {
  const p = planActions(doc({ parse: "recorded", chunks: "recorded", bm25: "recorded" }, "failed"), MOCK);
  assert.ok(p.offers.length > 0);
  for (const o of p.offers) {
    assert.equal(o.enabled, false, o.id);
    assert.match(o.disabledReason ?? "", /Document status is "failed"/);
  }
});

// ---------------------------------------------------------------- parse / chunk ordering

test("fresh document: only Parse; chunking hint explains the order", () => {
  const p = planActions(doc({}), REAL);
  assert.deepEqual(ids(p.offers), ["parse"]);
  assert.equal(get(p.offers, "parse").confirm, null);
  assert.match(p.hint ?? "", /Parse the document to enable chunking/);
});

test("parse recorded: Re-parse (no confirm, nothing downstream) and an ORDINARY Chunk", () => {
  const p = planActions(doc({ parse: "recorded" }), MOCK);
  assert.deepEqual(ids(p.offers), ["reparse", "chunk"]);
  assert.equal(get(p.offers, "reparse").confirm, null);
  const c = get(p.offers, "chunk");
  assert.deepEqual(c.action, { call: "chunk", force: false });
  assert.equal(c.label, "Chunk");
  assert.equal(c.confirm, null);
});

test("chunks recorded: a plain Chunk is NOT offered; the only chunk action is an explicit forced re-chunk", () => {
  const p = planActions(doc({ parse: "recorded", chunks: ["recorded", 5], bm25: ["recorded", 5] }), MOCK);
  assert.ok(!ids(p.offers).includes("chunk"));
  const r = get(p.offers, "rechunk");
  assert.deepEqual(r.action, { call: "chunk", force: true });
  assert.match(r.label, /force/i);
  for (const o of p.offers) if (o.action.call === "chunk") assert.equal(o.action.force, o.id === "rechunk");
});

test("chunks missing_artifact: ordinary Chunk (real work, not forced), no index actions", () => {
  const p = planActions(doc({ parse: "recorded", chunks: "missing_artifact", bm25: "recorded" }), MOCK);
  assert.deepEqual(ids(p.offers), ["reparse", "chunk"]);
  assert.deepEqual(get(p.offers, "chunk").action, { call: "chunk", force: false });
  assert.match(get(p.offers, "chunk").hint ?? "", /missing/);
});

test("parse missing_artifact / unknown: chunking blocked with a hint, only Re-parse offered", () => {
  const m = planActions(doc({ parse: "missing_artifact" }), MOCK);
  assert.deepEqual(ids(m.offers), ["reparse"]);
  assert.match(m.hint ?? "", /parse result file is missing/);
  const u = planActions(doc({ parse: "unknown" }), MOCK);
  assert.deepEqual(ids(u.offers), ["reparse"]);
  assert.match(u.hint ?? "", /not recognised/);
});

test("chunks 'unknown': forced re-chunk with confirmation, no index actions", () => {
  const p = planActions(doc({ parse: "recorded", chunks: "unknown" }), MOCK);
  assert.deepEqual(ids(p.offers), ["reparse", "rechunk"]);
  assert.ok(get(p.offers, "rechunk").confirm);
  assert.match(get(p.offers, "rechunk").confirm?.lines.join(" ") ?? "", /not recognised/);
});

// ---------------------------------------------------------------- confirmations

test("re-parse confirms exactly when downstream stages are recorded, and names them with counts", () => {
  const none = planActions(doc({ parse: "recorded" }), MOCK);
  assert.equal(get(none.offers, "reparse").confirm, null);
  const some = planActions(doc({ parse: "recorded", chunks: ["recorded", 12], bm25: ["recorded", 12], dense: ["recorded", 12] }), MOCK);
  const c = get(some.offers, "reparse").confirm;
  assert.ok(c);
  const text = c?.lines.join(" ") ?? "";
  assert.match(text, /Chunks \(12\), BM25 index \(12\), Dense index \(12\)/);
  assert.match(text, /evidence and citations .* stale/i);
  const onlyChunks = planActions(doc({ parse: "recorded", chunks: ["recorded", 3] }), MOCK);
  assert.match(get(onlyChunks.offers, "reparse").confirm?.lines.join(" ") ?? "", /Chunks \(3\)/);
  assert.doesNotMatch(get(onlyChunks.offers, "reparse").confirm?.lines.join(" ") ?? "", /BM25|Dense/);
});

test("a missing-artifact downstream stage still counts as recorded metadata for the re-parse confirmation", () => {
  const p = planActions(doc({ parse: "recorded", chunks: "recorded", dense: "missing_artifact" }), MOCK);
  assert.match(get(p.offers, "reparse").confirm?.lines.join(" ") ?? "", /Dense index/);
});

test("forced re-chunk confirms when BM25 or dense is recorded; not when nothing downstream", () => {
  assert.equal(get(planActions(doc({ parse: "recorded", chunks: "recorded" }), MOCK).offers, "rechunk").confirm, null);
  const bm = get(planActions(doc({ parse: "recorded", chunks: "recorded", bm25: "recorded" }), MOCK).offers, "rechunk").confirm;
  assert.ok(bm);
  assert.match(bm?.lines.join(" ") ?? "", /BM25 index is rebuilt automatically/);
  assert.match(bm?.lines.join(" ") ?? "", /evidence/);
});

test("re-chunk confirmation describes what happens to a recorded dense index per backend kind", () => {
  const stages: Stages = { parse: "recorded", chunks: "recorded", bm25: "recorded", dense: "recorded" };
  const text = (e: EmbeddingAvailability) => get(planActions(doc(stages), e).offers, "rechunk").confirm?.lines.join(" ") ?? "";
  assert.match(text(UNAVAIL), /cannot be rebuilt and its recorded status will be cleared/);
  assert.match(text(MOCK), /MOCK test vectors/);
  assert.match(text(UNKNOWN), /only if the embedding backend is available/);
  assert.match(text(REAL), /rebuilt automatically .*while|can take a while/);
});

// ---------------------------------------------------------------- BM25 (repair only)

test("BM25 is not offered when recorded (chunking builds it automatically)", () => {
  const p = planActions(doc({ parse: "recorded", chunks: "recorded", bm25: "recorded" }), UNAVAIL);
  assert.ok(!ids(p.offers).includes("bm25_rebuild"));
});

test("BM25 repair offered for not_run / missing_artifact / unknown, forced, never gated by the embedding backend", () => {
  for (const s of ["not_run", "missing_artifact", "unknown"] as const) {
    for (const e of [REAL, MOCK, UNAVAIL, UNKNOWN]) {
      const o = get(planActions(doc({ parse: "recorded", chunks: "recorded", bm25: s }), e).offers, "bm25_rebuild");
      assert.equal(o.enabled, true, `${s}/${e.kind}`);
      assert.deepEqual(o.action, { call: "bm25", force: true });
      assert.equal(o.confirm, null);
      assert.equal(o.longRunning, false);
      assert.match(o.hint ?? "", /normally built automatically/);
    }
  }
});

test("no BM25 or dense actions unless chunks are recorded", () => {
  for (const c of ["not_run", "missing_artifact", "unknown"] as const) {
    const p = planActions(doc({ parse: "recorded", chunks: c }), MOCK);
    assert.ok(!ids(p.offers).some((i) => i.startsWith("bm25") || i.startsWith("dense")), c);
  }
});

// ---------------------------------------------------------------- dense gating

const CHUNKED: Stages = { parse: "recorded", chunks: ["recorded", 4], bm25: ["recorded", 4] };

test("dense with UNAVAILABLE backend is disabled with the code and a BM25-unaffected note", () => {
  const o = get(planActions(doc(CHUNKED), UNAVAIL).offers, "dense_build");
  assert.equal(o.enabled, false);
  assert.match(o.disabledReason ?? "", /unavailable \(embedding_backend_unavailable\)/);
  assert.match(o.disabledReason ?? "", /BM25 indexing is unaffected/);
  assert.equal(o.warning, null);
});

test("dense with UNKNOWN backend is disabled, not optimistically offered", () => {
  const o = get(planActions(doc(CHUNKED), UNKNOWN).offers, "dense_build");
  assert.equal(o.enabled, false);
  assert.match(o.disabledReason ?? "", /status is unknown/);
});

test("dense with MOCK backend is enabled but carries a loud no-semantics warning", () => {
  const o = get(planActions(doc(CHUNKED), MOCK).offers, "dense_build");
  assert.equal(o.enabled, true);
  assert.match(o.warning ?? "", /MOCK/);
  assert.match(o.warning ?? "", /no semantics/);
  assert.match(o.busyText, /MOCK/);
  assert.equal(o.longRunning, false);
});

test("dense with REAL backend: enabled, long-running, hint distinguishes loaded from not loaded", () => {
  const nl = get(planActions(doc(CHUNKED), REAL).offers, "dense_build");
  assert.equal(nl.enabled, true);
  assert.equal(nl.longRunning, true);
  assert.match(nl.hint ?? "", /configured, not loaded yet/);
  assert.match(nl.busyText, /can take a while/);
  const l = get(planActions(doc(CHUNKED), REAL_LOADED).offers, "dense_build");
  assert.match(l.hint ?? "", /real and loaded/);
  assert.doesNotMatch(l.hint ?? "", /validated|operational/i);
});

test("dense force flag: plain for not_run w/o artifact; forced for rebuild, missing artifact, unknown, or stray artifact", () => {
  const f = (s: Stages["dense"]) => get(planActions(doc({ ...CHUNKED, dense: s }), MOCK).offers, s === "recorded" ? "dense_rebuild" : "dense_build");
  assert.deepEqual(f("not_run").action, { call: "dense", force: false });
  assert.deepEqual(f("missing_artifact").action, { call: "dense", force: true });
  assert.deepEqual(f("unknown").action, { call: "dense", force: true });
  assert.deepEqual(f(["not_run", null, "An artifact file exists but completion is not recorded"]).action, { call: "dense", force: true });
  const r = f("recorded");
  assert.deepEqual(r.action, { call: "dense", force: true });
  assert.match(r.label, /Rebuild dense index \(force\)/);
});

test("dense rebuild is also disabled when the backend is unavailable (a recorded index does not bypass the gate)", () => {
  const o = get(planActions(doc({ ...CHUNKED, dense: "recorded" }), UNAVAIL).offers, "dense_rebuild");
  assert.equal(o.enabled, false);
});

// ---------------------------------------------------------------- long-running flags

test("parse/chunk are flagged long-running only for real/unknown embedding backends", () => {
  for (const [e, expected] of [[REAL, true], [UNKNOWN, true], [MOCK, false], [UNAVAIL, false]] as const) {
    const p = planActions(doc({ parse: "recorded" }), e);
    assert.equal(get(p.offers, "reparse").longRunning, expected, e.kind);
    assert.equal(get(p.offers, "chunk").longRunning, expected, e.kind);
  }
  assert.match(get(planActions(doc({}), REAL).offers, "parse").busyText, /embedding model may be loaded/);
  assert.equal(get(planActions(doc({}), MOCK).offers, "parse").busyText, "Parsing…");
});

// ---------------------------------------------------------------- invariants

const STAGE_STATES: StageState[] = ["not_run", "recorded", "missing_artifact", "unknown"];
const KINDS = [REAL, REAL_LOADED, MOCK, UNAVAIL, UNKNOWN];

test("invariants hold across every pipeline state combination × embedding kind", () => {
  let n = 0;
  for (const parse of STAGE_STATES) for (const chunks of STAGE_STATES) for (const bm25 of STAGE_STATES) for (const dense of STAGE_STATES) for (const e of KINDS) {
    const d = doc({ parse, chunks, bm25, dense });
    const p = planActions(d, e);
    n++;
    const seen = new Set<string>();
    for (const o of p.offers) {
      assert.ok(!seen.has(o.id), "no duplicate offers"); seen.add(o.id);
      assert.equal(o.enabled, o.disabledReason === null, `${o.id}: reason iff disabled`);
      assert.ok(o.label.length > 0 && o.busyText.length > 0);
      if (o.action.call === "chunk") assert.equal(o.action.force, o.id === "rechunk", "only an explicit rechunk is forced");
      if (o.id === "chunk") assert.ok(chunks === "not_run" || chunks === "missing_artifact", "plain Chunk only when it does real work");
      if (o.id.startsWith("bm25") || o.id.startsWith("dense")) assert.equal(chunks, "recorded", "index actions need recorded chunks");
      if (o.action.call === "dense" && (e.kind === "unavailable" || e.kind === "unknown")) assert.equal(o.enabled, false, "dense never enabled without a known-usable backend");
      if (o.action.call === "bm25") assert.equal(o.enabled, true, "bm25 independent of embedding backend");
      if (o.id === "reparse" || o.id === "rechunk") {
        const downstream = o.id === "reparse" ? [chunks, bm25, dense] : [bm25, dense];
        const hasDown = downstream.some((s) => s !== "not_run");
        if (hasDown) assert.ok(o.confirm, `${o.id} must confirm when downstream is recorded`);
        if (!hasDown && !(o.id === "rechunk" && chunks === "unknown")) assert.equal(o.confirm, null);
      }
    }
    // Chunking needs a recorded parse. Indexing needs only recorded chunks (POST /index reads chunks.json,
    // not parse.json), so index actions may be offered even if the parse stage looks inconsistent.
    if (parse !== "recorded") assert.ok(!p.offers.some((o) => o.action.call === "chunk"), "no chunk action without a recorded parse");
  }
  assert.equal(n, 4 * 4 * 4 * 4 * 5);
});

test("planActions is pure: it does not mutate its inputs", () => {
  const d = doc({ parse: "recorded", chunks: ["recorded", 2], bm25: "recorded" });
  const e = { ...MOCK };
  const before = JSON.stringify([d, e]);
  planActions(d, e);
  planActions(d, e);
  assert.equal(JSON.stringify([d, e]), before);
});

test("labels never claim completion, freshness or validation", () => {
  for (const e of KINDS) {
    const all = planActions(doc({ parse: "recorded", chunks: "recorded", bm25: "unknown", dense: "missing_artifact" }), e).offers;
    for (const o of all) assert.doesNotMatch(`${o.label} ${o.hint ?? ""} ${o.warning ?? ""}`, /\b(fresh|validated|verified|ready to search)\b/i, o.id);
  }
});
