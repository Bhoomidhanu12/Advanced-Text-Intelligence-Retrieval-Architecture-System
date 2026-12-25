import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ApiError,
  NETWORK_ERROR_MESSAGE,
  SEARCH_ENDPOINTS,
  buildSearchBody,
  chunkDetailUrl,
  normalizeSearchHit,
  normalizeSearchOutcome,
  normalizeSourceChunk,
  searchDocuments,
  type SearchOutcome,
  type SearchParams,
} from "../src/api.ts";
import { SearchStore } from "../src/searchRunner.ts";
import {
  MODE_OPTIONS,
  backendBadges,
  classifySearchError,
  excerpt,
  formatDuration,
  formatScore,
  methodLabel,
  pageText,
  scoreLines,
  searchableDocuments,
  validateQuery,
} from "../src/searchView.ts";
import { deferred, makeDoc } from "./docFactory.ts";
import { fixture } from "./helpers.ts";

// Hit shaped like backend RetrievalHit (backend/app/models/retrieval.py); values are test data only.
const rawHit = (over: Record<string, unknown> = {}) => ({
  chunk_id: "c1", document_id: "d1", rank: 1, score: 2.5, score_type: "bm25", bm25_score: 2.5,
  text: "Alpha beta gamma.", section_title: "Intro", section_path: "Doc > Intro",
  physical_page_indices: [0, 1], page_labels: ["i", null], start_physical_page_index: 0, end_physical_page_index: 1,
  node_id: "n", chunk_index: 0, text_hash: "h", retrieval_method: "bm25", contributing_retrievers: [], ...over,
});

function stubFetch(respond: (url: string) => { status: number; body: unknown } | "network") {
  const calls: { url: string; body: any }[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), body: init?.body ? JSON.parse(String(init.body)) : null });
    const r = respond(String(input));
    if (r === "network") throw new TypeError("fetch failed");
    return new Response(JSON.stringify(r.body), { status: r.status, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  return calls;
}

// ---- API contract

test("each mode posts to its own documented endpoint", async () => {
  const bodies: Record<string, unknown> = {
    "/api/search": { results: [rawHit()], total_results: 1, search_duration_ms: 3 },
    "/api/search/dense": { results: [], total_results: 0, search_duration_ms: 4 },
    "/api/search/hybrid": { results: [], total_results: 0, search_duration_ms: 5, bm25_duration_ms: 1, dense_duration_ms: 2, fusion_duration_ms: 1 },
    "/api/search/rerank": { results: [], total_results: 0, search_duration_ms: 6, hybrid_duration_ms: 4, rerank_duration_ms: 2, reranker_model: "ce", candidate_count: 7 },
  };
  const calls = stubFetch((u) => ({ status: 200, body: bodies[u] }));
  for (const mode of ["bm25", "dense", "hybrid", "rerank"] as const) {
    const o = await searchDocuments({ query: " q ", mode });
    assert.equal(o.mode, mode);
  }
  assert.deepEqual(calls.map((c) => c.url), Object.values(SEARCH_ENDPOINTS));
  assert.equal(calls[0].body.query, "q");
});

test("request body only carries fields the backend defines", () => {
  assert.deepEqual(buildSearchBody({ query: "x", mode: "bm25" }), { query: "x", top_k: 10 });
  assert.deepEqual(
    buildSearchBody({ query: "x", mode: "hybrid", topK: 5, documentIds: ["a"], sectionPathContains: " s " }),
    { query: "x", top_k: 5, document_ids: ["a"], section_path_contains: "s" },
  );
});

test("normalizer: missing fields stay null/empty, never invented", () => {
  const h = normalizeSearchHit({ chunk_id: "c", document_id: "d", text: "t" })!;
  assert.equal(h.score, null);
  assert.equal(h.rerank_score, null);
  assert.deepEqual(h.physical_page_indices, []);
  assert.equal(normalizeSearchHit({ document_id: "d" }), null);
  const o = normalizeSearchOutcome("bm25", {});
  assert.equal(o.search_duration_ms, null);
  assert.equal(o.results.length, 0);
});

test("outcome carries stage latencies, candidates, reranker model, backends and warnings", () => {
  const o = normalizeSearchOutcome("rerank", {
    results: [rawHit()], total_results: 1, candidate_count: 9, hybrid_duration_ms: 10, rerank_duration_ms: 5,
    search_duration_ms: 16, reranker_model: "ce-x", warnings: ["w"], backends: [{ component: "reranker", kind: "mock" }],
  });
  assert.deepEqual(o.stage_durations_ms, [{ label: "Hybrid candidates", ms: 10 }, { label: "Rerank", ms: 5 }]);
  assert.equal(o.total_candidates, 9);
  assert.equal(o.reranker_model, "ce-x");
  assert.deepEqual(o.warnings, ["w"]);
  assert.equal(o.backends.length, 1);
});

test("source chunk URL encodes ids and normalizer keeps offsets", () => {
  assert.equal(chunkDetailUrl("d/1", "c 1"), "/api/documents/d%2F1/chunks/c%201");
  const c = normalizeSourceChunk({ chunk_id: "c", document_id: "d", text: "t", source_start_offset: 1, source_end_offset: 4 });
  assert.equal(c.source_end_offset, 4);
});

// ---- view logic

test("query validation", () => {
  assert.ok(validateQuery("   "));
  assert.ok(validateQuery("x".repeat(1001)));
  assert.equal(validateQuery("ok"), null);
});

test("mode options cover all four API modes and index needs", () => {
  assert.deepEqual(MODE_OPTIONS.map((m) => m.mode), ["bm25", "dense", "hybrid", "rerank"]);
});

test("document scoping offers only documents recorded as indexed for the mode", () => {
  const a = makeDoc("a", { bm25: "recorded", dense: "recorded" });
  const b = makeDoc("b", { bm25: "recorded" });
  const c = makeDoc("c", { bm25: "missing_artifact", dense: "recorded" });
  const ids = (m: "bm25" | "dense" | "hybrid") => searchableDocuments([a, b, c], m).map((d) => d.document_id);
  assert.deepEqual(ids("bm25"), ["a", "b"]);
  assert.deepEqual(ids("dense"), ["a", "c"]);
  assert.deepEqual(ids("hybrid"), ["a"]);
});

test("page text: 0-based physical indices shown 1-based, labels only if reported, none invented", () => {
  assert.equal(pageText({ physical_page_indices: [], page_labels: [] }), "page not reported");
  assert.equal(pageText({ physical_page_indices: [2], page_labels: [null] }), "physical page 3");
  assert.equal(pageText({ physical_page_indices: [0, 1], page_labels: ["i", "ii"] }), "physical pages 1–2 (label i–ii)");
});

test("scores are labelled per method and missing scores show a dash", () => {
  const h = normalizeSearchHit(rawHit({ hybrid_score: 0.03, rerank_score: -1.2, rerank_rank: 1, bm25_rank: 2, dense_rank: 3 }))!;
  assert.match(scoreLines(h, "rerank")[0].label, /cross-encoder/);
  assert.equal(scoreLines(h, "rerank")[0].value, "-1.2000");
  assert.ok(scoreLines(h, "hybrid").some((l) => l.label === "BM25 rank"));
  assert.equal(scoreLines(h, "bm25")[0].label, "BM25 score");
  assert.equal(formatScore(null), "—");
  assert.equal(methodLabel(normalizeSearchHit(rawHit({ retrieval_method: "hybrid", contributing_retrievers: ["bm25", "dense"] }))!, "hybrid"), "hybrid (bm25 + dense)");
});

test("excerpt collapses whitespace and truncates", () => {
  assert.equal(excerpt("a  b\n c"), "a b c");
  assert.ok(excerpt("x".repeat(500)).endsWith("…"));
});

test("duration display distinguishes not reported from zero", () => {
  assert.equal(formatDuration(null), "not reported");
  assert.equal(formatDuration(0), "0 ms");
  assert.equal(formatDuration(1500), "1.50 s");
});

test("backend badges: mock and unavailable are never shown as real", () => {
  const mk = (kind: string) => ({ mode: "dense" as const, backends: [{ component: "embedding", kind, model_id: "m", device: "cpu" }] as any });
  assert.match(backendBadges(mk("mock"))[0].text, /MOCK/);
  assert.match(backendBadges(mk("unavailable"))[0].text, /UNAVAILABLE/);
  assert.match(backendBadges(mk("real"))[0].text, /real/);
  assert.match(backendBadges({ mode: "dense", backends: [] })[0].text, /not reported/);
  assert.match(backendBadges({ mode: "bm25", backends: [] })[0].text, /no model/);
});

test("error classification", () => {
  const e = (status: number, code: string | null = null) => new ApiError("m", status, code, null);
  assert.equal(classifySearchError(e(0, "network_error")).kind, "unreachable");
  assert.equal(classifySearchError(e(409)).kind, "not_ready");
  assert.equal(classifySearchError(e(409)).retryable, false);
  assert.equal(classifySearchError(e(503)).kind, "backend_unavailable");
  assert.equal(classifySearchError(e(403, "reranker_disabled")).kind, "disabled");
  assert.equal(classifySearchError(e(400)).kind, "invalid");
  assert.equal(classifySearchError(e(500)).retryable, true);
});

// ---- runner

const params: SearchParams = { query: "q", mode: "bm25" };
const outcome = (): SearchOutcome => normalizeSearchOutcome("bm25", { results: [rawHit()], total_results: 1 });

test("empty query is rejected without calling the API", async () => {
  let calls = 0;
  const s = new SearchStore(async () => { calls++; return outcome(); });
  assert.equal(await s.submit({ query: "  ", mode: "bm25" }), false);
  assert.equal(calls, 0);
  assert.equal(s.getSnapshot().phase, "invalid");
});

test("duplicate submit while loading is ignored", async () => {
  const d = deferred<SearchOutcome>();
  let calls = 0;
  const s = new SearchStore(() => { calls++; return d.promise; });
  const first = s.submit(params);
  assert.equal(s.getSnapshot().phase, "loading");
  assert.equal(await s.submit(params), false);
  assert.equal(calls, 1);
  d.resolve(outcome());
  await first;
  assert.equal(s.getSnapshot().phase, "done");
});

test("empty results reach 'done' with zero results (not an error)", async () => {
  const s = new SearchStore(async () => normalizeSearchOutcome("bm25", { results: [], total_results: 0 }));
  await s.submit(params);
  const st = s.getSnapshot();
  assert.equal(st.phase === "done" && st.outcome.results.length, 0);
});

test("unreachable backend -> error state, then retry succeeds", async () => {
  let fail = true;
  stubFetch(() => (fail ? "network" : { status: 200, body: { results: [rawHit()], total_results: 1 } }));
  const s = new SearchStore();
  await s.submit(params);
  let st = s.getSnapshot();
  assert.ok(st.phase === "error" && st.failure.kind === "unreachable" && st.failure.message === NETWORK_ERROR_MESSAGE);
  fail = false;
  assert.equal(await s.retry(), true);
  st = s.getSnapshot();
  assert.equal(st.phase, "done");
});

test("409 (index not built) is an error, not an empty result", async () => {
  stubFetch(() => ({ status: 409, body: { error: { code: "bm25_index_unavailable", message: "No BM25 indexes found." } } }));
  const s = new SearchStore();
  await s.submit({ query: "q", mode: "hybrid" });
  const st = s.getSnapshot();
  assert.ok(st.phase === "error" && st.failure.kind === "not_ready");
});

test("reset discards an in-flight result", async () => {
  const d = deferred<SearchOutcome>();
  const s = new SearchStore(() => d.promise);
  const p = s.submit(params);
  s.reset();
  d.resolve(outcome());
  await p;
  assert.equal(s.getSnapshot().phase, "idle");
});

test("regression: a new search after a finished one is allowed", async () => {
  const s = new SearchStore(async () => outcome());
  await s.submit(params);
  assert.equal(await s.submit({ query: "again", mode: "dense" }), true);
});

// ---- contract: responses captured from the real FastAPI app (MOCK embedding/reranker backends, 2-page test PDF)

test("captured backend responses normalize for every mode", () => {
  for (const mode of ["bm25", "dense", "hybrid", "rerank"] as const) {
    const o = normalizeSearchOutcome(mode, fixture(`search_${mode}_mock_backend.json`));
    assert.ok(o.results.length > 0, mode);
    assert.ok(o.search_duration_ms !== null, mode);
    for (const h of o.results) {
      assert.ok(h.chunk_id && h.document_id && h.text, mode);
      assert.ok(h.score !== null, mode);
    }
    assert.deepEqual(o.results.map((h) => h.rank), o.results.map((_, i) => i + 1), `${mode} ranks are 1..n`);
  }
});

test("captured rerank response: mock backends are labelled MOCK, stage latencies and reranker kept", () => {
  const o = normalizeSearchOutcome("rerank", fixture("search_rerank_mock_backend.json"));
  assert.equal(o.stage_durations_ms.length, 2);
  assert.match(o.reranker_model ?? "", /mock/);
  assert.ok(o.results[0].rerank_score !== null && o.results[0].rerank_rank === 1);
  const badges = backendBadges(o);
  assert.equal(badges.length, 2);
  assert.ok(badges.every((b) => /MOCK/.test(b.text)));
  assert.equal(pageText(o.results[0]), "physical page 1");
});

test("captured hybrid response: component ranks and fusion latencies present", () => {
  const o = normalizeSearchOutcome("hybrid", fixture("search_hybrid_mock_backend.json"));
  assert.equal(o.stage_durations_ms.map((s) => s.label).join(), "BM25,Dense,Fusion");
  assert.ok(o.results.some((h) => h.contributing_retrievers.length > 0));
});

test("captured stored chunk matches its search hit text (source evidence path)", () => {
  const hit = normalizeSearchOutcome("bm25", fixture("search_bm25_mock_backend.json")).results[0];
  const chunk = normalizeSourceChunk(fixture("search_chunk_mock_backend.json"));
  assert.equal(chunk.chunk_id, hit.chunk_id);
  assert.equal(chunk.text, hit.text);
  // BM25 hits carry no offsets; the stored chunk does, which is what the source view adds
  assert.equal(hit.source_start_offset, null);
  assert.equal(chunk.source_start_offset, 0);
});
