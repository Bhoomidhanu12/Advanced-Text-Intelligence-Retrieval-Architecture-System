import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ApiError,
  bm25IndexUrl,
  buildBm25Index,
  buildDenseIndex,
  chunkDocument,
  chunkUrl,
  denseIndexUrl,
  normalizeChunkSummary,
  normalizeDenseBuild,
  normalizeIndexBuild,
} from "../src/api.ts";
import { fixture } from "./helpers.ts";

const ID = "0123456789abcdef0123456789abcdef";

// ---- fetch stub (records every call; never touches the network)
type Call = { url: string; method: string; body: unknown };
function stubFetch(respond: (url: string, method: string) => { status: number; body: unknown } | "network"): Call[] {
  const calls: Call[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: init?.body ?? null });
    const r = respond(url, method);
    if (r === "network") throw new TypeError("fetch failed");
    return new Response(JSON.stringify(r.body), { status: r.status, statusText: "stub", headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  return calls;
}

// ---- URL builders (pure)

test("chunkUrl: an ordinary call sends NO force parameter", () => {
  assert.equal(chunkUrl(ID), `/api/documents/${ID}/chunks`);
  assert.equal(chunkUrl(ID, {}), `/api/documents/${ID}/chunks`);
  assert.equal(chunkUrl(ID, { force: false }), `/api/documents/${ID}/chunks`);
});

test("chunkUrl: force and options are sent only when requested", () => {
  assert.equal(chunkUrl(ID, { force: true }), `/api/documents/${ID}/chunks?force=true`);
  assert.equal(chunkUrl(ID, { maxChars: 800, overlap: 100 }), `/api/documents/${ID}/chunks?max_chars=800&overlap=100`);
  assert.equal(chunkUrl(ID, { force: true, maxChars: 800 }), `/api/documents/${ID}/chunks?force=true&max_chars=800`);
});

test("index urls: force only when asked; ids are encoded", () => {
  assert.equal(bm25IndexUrl(ID), `/api/documents/${ID}/index`);
  assert.equal(bm25IndexUrl(ID, true), `/api/documents/${ID}/index?force=true`);
  assert.equal(denseIndexUrl(ID), `/api/documents/${ID}/dense-index`);
  assert.equal(denseIndexUrl(ID, true), `/api/documents/${ID}/dense-index?force=true`);
  assert.equal(chunkUrl("a/b?c"), "/api/documents/a%2Fb%3Fc/chunks");
});

// ---- narrow response types

test("chunk summary keeps counts/config/warnings and drops all chunk text", () => {
  const raw = fixture<{ chunks: { text: string }[]; chunk_count: number }>("action_chunk_ok.json");
  assert.ok(raw.chunks.length > 0 && raw.chunks[0].text.length > 0, "fixture really contains chunk text");
  const s = normalizeChunkSummary(raw);
  assert.equal(s.chunk_count, raw.chunk_count);
  assert.equal(s.chunking_strategy, "section_aware_v1");
  assert.equal("chunks" in s, false);
  const json = JSON.stringify(s);
  assert.doesNotMatch(json, /Gradient descent minimizes/);
  assert.deepEqual(Object.keys(s).sort(), ["chunk_count", "chunking_config_version", "chunking_strategy", "document_id", "max_chars", "overlap", "warnings"]);
});

test("a cached chunk response is indistinguishable by body (so the UI must track 'forced' itself)", () => {
  assert.deepEqual(normalizeChunkSummary(fixture("action_chunk_cached.json")), normalizeChunkSummary(fixture("action_chunk_ok.json")));
});

test("BM25 build: up-to-date vs rebuilt", () => {
  const up = normalizeIndexBuild(fixture("action_bm25_up_to_date.json"));
  assert.equal(up.already_up_to_date, true);
  assert.equal(up.build_duration_ms, 0);
  assert.equal(up.indexed, true);
  const rebuilt = normalizeIndexBuild(fixture("action_bm25_rebuilt.json"));
  assert.equal(rebuilt.already_up_to_date, false);
  assert.ok(rebuilt.build_duration_ms > 0);
  assert.ok(rebuilt.chunk_count >= 1);
});

test("dense build with MOCK backend reports kind mock and the mock model id", () => {
  const d = normalizeDenseBuild(fixture("action_dense_built_mock.json"));
  assert.equal(d.embedding_backend?.kind, "mock");
  assert.match(d.embedding_backend?.model_id ?? "", /^mock\//);
  assert.equal(d.embedding_dimension, 32);
  assert.equal(d.already_up_to_date, false);
  assert.equal("backends" in d, false);
});

test("dense 'already up to date' response has no backend info: kind is not invented", () => {
  const d = normalizeDenseBuild(fixture("action_dense_up_to_date.json"));
  assert.equal(d.already_up_to_date, true);
  assert.equal(d.embedding_backend, null);
});

test("dense build normalizer: unrecognised kind -> 'unknown'; garbage tolerated", () => {
  const d = normalizeDenseBuild({ document_id: "x", indexed: true, backends: [{ component: "embedding", kind: "quantum", state: "zzz", model_id: "m" }] });
  assert.equal(d.embedding_backend?.kind, "unknown");
  const none = normalizeDenseBuild(null);
  assert.equal(none.chunk_count, 0);
  assert.equal(none.embedding_backend, null);
  assert.equal(normalizeDenseBuild({ backends: [{ component: "llm", kind: "real" }] }).embedding_backend, null);
});

// ---- client functions (stubbed fetch)

test("chunkDocument: POST, no body, narrow result; a forced call adds force=true", async () => {
  const calls = stubFetch(() => ({ status: 200, body: fixture("action_chunk_ok.json") }));
  const s = await chunkDocument(ID);
  await chunkDocument(ID, { force: true });
  assert.deepEqual(calls.map((c) => [c.method, c.url]), [["POST", `/api/documents/${ID}/chunks`], ["POST", `/api/documents/${ID}/chunks?force=true`]]);
  assert.ok(calls.every((c) => c.body === null));
  assert.equal("chunks" in s, false);
});

test("buildBm25Index / buildDenseIndex: POST with the right urls", async () => {
  const calls = stubFetch((url) => ({ status: 200, body: url.includes("dense") ? fixture("action_dense_built_mock.json") : fixture("action_bm25_rebuilt.json") }));
  const b = await buildBm25Index(ID, true);
  const d = await buildDenseIndex(ID);
  assert.deepEqual(calls.map((c) => [c.method, c.url]), [["POST", `/api/documents/${ID}/index?force=true`], ["POST", `/api/documents/${ID}/dense-index`]]);
  assert.equal(b.indexed, true);
  assert.equal(d.embedding_backend?.kind, "mock");
});

test("no action function ever issues a GET (in particular never GET dense-index)", async () => {
  const calls = stubFetch(() => ({ status: 200, body: {} }));
  await chunkDocument(ID); await buildBm25Index(ID); await buildDenseIndex(ID, true);
  assert.ok(calls.every((c) => c.method === "POST"));
  assert.ok(calls.every((c) => !(c.method === "GET" && /dense-index/.test(c.url))));
});

for (const [file, status, fn, code, msg] of [
  ["action_error_chunks_before_parse.json", 404, () => chunkDocument(ID), "parse_not_found", /run parse first/],
  ["action_error_index_before_chunks.json", 404, () => buildBm25Index(ID), "chunks_not_found", /run chunk generation first/],
  ["action_error_chunk_422.json", 422, () => chunkDocument(ID, { maxChars: 10 }), "validation_error", /max_chars/],
  ["action_error_overlap_400.json", 400, () => chunkDocument(ID, { maxChars: 100, overlap: 100 }), null, /overlap/],
  ["action_error_dense_unavailable.json", 503, () => buildDenseIndex(ID), "embedding_backend_unavailable", /sentence-transformers|not installed/],
] as const) {
  test(`error mapping: ${file}`, async () => {
    stubFetch(() => ({ status, body: fixture(file) }));
    await assert.rejects(fn(), (e: unknown) => {
      if (!(e instanceof ApiError)) throw new Error("expected an ApiError, got " + String(e));
      assert.equal(e.status, status);
      if (code) assert.equal(e.code, code);
      assert.match(e.message, msg);
      return true;
    });
  });
}

test("network failure becomes a friendly ApiError with status 0", async () => {
  stubFetch(() => "network");
  for (const fn of [() => chunkDocument(ID), () => buildBm25Index(ID), () => buildDenseIndex(ID)]) {
    await assert.rejects(fn(), (e: unknown) => e instanceof ApiError && e.status === 0 && e.code === "network_error" && /Cannot reach the API/.test(e.message));
  }
});

test("a failed dense build rejects without producing a result (nothing to merge into earlier stages)", async () => {
  stubFetch(() => ({ status: 503, body: fixture("action_error_dense_unavailable.json") }));
  let result: unknown = "untouched";
  try { result = await buildDenseIndex(ID); } catch { /* expected */ }
  assert.equal(result, "untouched");
});
