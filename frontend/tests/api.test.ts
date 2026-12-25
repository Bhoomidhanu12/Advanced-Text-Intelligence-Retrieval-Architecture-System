import { test } from "node:test";
import assert from "node:assert/strict";
import {
  buildApiError,
  normalizeBackendReport,
  normalizeDetail,
  normalizePipeline,
  normalizeSummary,
  type BackendReport,
  type DocumentSummary,
} from "../src/api.ts";
import { fixture } from "./helpers.ts";

const LEGACY_KEYS = ["document_id", "original_filename", "size_bytes", "status", "created_at", "page_count", "error_message"];

test("list fixture: every document parses with legacy and new fields", () => {
  const raw = fixture<{ documents: unknown[]; count: number }>("documents_list.json");
  const docs = raw.documents.map(normalizeSummary);
  assert.equal(docs.length, raw.count);
  for (const d of docs) {
    for (const k of LEGACY_KEYS) assert.ok(k in d, `missing ${k}`);
    assert.ok(d.pipeline, "pipeline present");
    for (const s of ["parse", "chunks", "bm25", "dense"] as const) assert.ok(d.pipeline?.[s].state);
  }
});

test("list fixture covers not_run, recorded and missing_artifact", () => {
  const docs = fixture<{ documents: unknown[] }>("documents_list.json").documents.map(normalizeSummary);
  const states = new Set(docs.flatMap((d) => Object.values({ ...d.pipeline, note: undefined }).map((s) => (s as { state?: string })?.state)));
  for (const s of ["not_run", "recorded", "missing_artifact"]) assert.ok(states.has(s), s);
});

test("counts line up with recorded metadata", () => {
  const docs = fixture<{ documents: DocumentSummary[] }>("documents_list.json").documents.map(normalizeSummary);
  const full = docs.find((d) => d.pipeline?.dense.state === "recorded");
  assert.ok(full);
  assert.equal(full?.pipeline?.chunks.count, full?.chunk_count);
  assert.equal(full?.pipeline?.bm25.count, full?.indexed_chunk_count);
  assert.equal(full?.pipeline?.dense.count, full?.dense_indexed_chunk_count);
});

test("legacy (pre-pipeline) summary still parses and pipeline is null, not invented", () => {
  const legacy = {
    document_id: "a", original_filename: "a.pdf", size_bytes: 10, status: "ready",
    created_at: "2026-01-01T00:00:00Z", page_count: 1, error_message: null,
  };
  const d = normalizeSummary(legacy);
  assert.equal(d.pipeline, null);
  assert.equal(d.original_filename, "a.pdf");
  assert.equal(d.parse_status, undefined);
});

test("unknown extra fields are tolerated", () => {
  const d = normalizeSummary({ ...fixture<{ documents: object[] }>("documents_list.json").documents[0], future_field: 1 });
  assert.equal((d as unknown as { future_field: number }).future_field, 1);
});

test("a stage the backend did not report becomes 'unknown', never 'recorded'", () => {
  const p = normalizePipeline({ parse: { state: "recorded", source: "metadata+artifact_check" }, note: "n" });
  assert.equal(p?.parse.state, "recorded");
  for (const s of ["chunks", "bm25", "dense"] as const) {
    assert.equal(p?.[s].state, "unknown");
    assert.equal(p?.[s].artifact_checked, false);
  }
  assert.equal(normalizePipeline(null), null);
  assert.equal(normalizePipeline("x"), null);
});

test("detail fixture: warnings, sha256, pipeline present; missing warnings default to []", () => {
  const d = normalizeDetail(fixture("document_detail_dense.json"));
  assert.ok(Array.isArray(d.warnings));
  assert.ok(d.sha256);
  assert.equal(d.pipeline?.dense.state, "recorded");
  const m = normalizeDetail(fixture("document_detail_missing_artifact.json"));
  assert.equal(m.pipeline?.dense.state, "missing_artifact");
  assert.equal(normalizeDetail({ document_id: "x" }).warnings.length, 0);
});

test("backend report fixtures parse for mock, real-not-loaded and unavailable", () => {
  for (const [name, kind, state] of [
    ["backends_mock.json", "mock", "not_loaded"],
    ["backends_real_not_loaded.json", "real", "not_loaded"],
    ["backends_unavailable.json", "unavailable", "unavailable"],
  ] as const) {
    const r: BackendReport = normalizeBackendReport(fixture(name));
    assert.deepEqual(r.backends.map((b) => b.component), ["embedding", "reranker", "llm"]);
    for (const b of r.backends) {
      assert.equal(b.kind, kind);
      assert.equal(b.state, state);
      assert.equal(b.model_loaded, false);
    }
  }
  const u = normalizeBackendReport(fixture("backends_unavailable.json"));
  assert.equal(u.any_unavailable, true);
  assert.ok(u.backends.every((b) => b.error_code && b.error));
});

test("backend report tolerates garbage", () => {
  const r = normalizeBackendReport(null);
  assert.deepEqual(r.backends, []);
  assert.equal(r.all_real, false);
});

test("health fixtures expose env and backend_kinds", () => {
  const h = fixture<{ env: string; backend_kinds: Record<string, string> }>("health_mock.json");
  assert.ok(h.env);
  assert.deepEqual(Object.keys(h.backend_kinds).sort(), ["embedding", "llm", "reranker"]);
  assert.equal(fixture<{ backend_kinds: Record<string, string> }>("health_unavailable.json").backend_kinds.llm, "unavailable");
});

// ---- errors

test("422 envelope message is surfaced (not statusText)", () => {
  const e = buildApiError(422, "Unprocessable Entity", fixture("error_422.json"));
  assert.match(e.message, /^Request validation failed: /);
  assert.match(e.message, /query/);
  assert.equal(e.code, "validation_error");
  assert.equal(e.status, 422);
  assert.equal(e.requestId, null);
});

test("404 envelope", () => {
  const e = buildApiError(404, "Not Found", fixture("error_404.json"));
  assert.equal(e.code, "document_not_found");
  assert.equal(e.message, "Document not found");
});

test("500 envelope carries a reference id and no internals", () => {
  const body = fixture<{ error: { details: { request_id: string } } }>("error_500.json");
  const e = buildApiError(500, "Internal Server Error", body);
  assert.equal(e.code, "internal_error");
  assert.equal(e.requestId, body.error.details.request_id);
  assert.match(e.message, new RegExp(`\\(ref ${body.error.details.request_id}\\)$`));
  assert.doesNotMatch(e.message, /Traceback|ZeroDivision/);
});

test("legacy FastAPI {detail} bodies and non-JSON bodies still produce a message", () => {
  assert.equal(buildApiError(404, "Not Found", { detail: "Not Found" }).message, "Not Found");
  assert.equal(buildApiError(422, "Unprocessable Entity", { detail: [{ msg: "x" }] }).message, "Request validation failed");
  // an empty 5xx (typically a proxy with the backend down) now says so instead of echoing the status text
  assert.match(buildApiError(502, "Bad Gateway", null).message, /HTTP 502.*may be down or restarting/);
  assert.match(buildApiError(500, "", undefined).message, /HTTP 500.*may be down or restarting/);
  assert.equal(buildApiError(418, "I'm a teapot", null).message, "I'm a teapot");
});
