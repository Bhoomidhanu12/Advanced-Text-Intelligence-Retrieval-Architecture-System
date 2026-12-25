import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeBackendReport, type BackendInfo } from "../src/api.ts";
import { BM25_ROW, backendRows, bannersFor, describeBackend } from "../src/backendView.ts";
import { fixture } from "./helpers.ts";

function info(over: Partial<BackendInfo>): BackendInfo {
  return {
    component: "embedding", kind: "real", state: "not_loaded", backend: "sentence_transformers",
    configured_backend: "sentence_transformers", model_id: "org/m", configured_model_id: "org/m",
    model_revision: null, device: null, model_loaded: false, identity_source: "configuration",
    error_code: null, error: null, inference_calls: 0, inference_failures: 0,
    inference_succeeded: null, last_error: null, ...over,
  };
}

test("real + not_loaded is configured, not loaded, not operational", () => {
  const r = describeBackend(info({}));
  assert.match(r.status, /Real \(configured\) · not loaded yet/);
  assert.doesNotMatch(r.status, /loaded in this process|validated|operational/);
  assert.equal(r.tone, "info");
  assert.ok(r.lines.some((l) => /model \(configured\): org\/m/.test(l)));
  assert.ok(r.lines.some((l) => /No inference has run/.test(l)));
});

test("real + loaded says loaded in this process but never 'validated'", () => {
  const r = describeBackend(info({ state: "loaded", model_loaded: true, identity_source: "instance", model_revision: "abc", device: "cuda" }));
  assert.match(r.status, /model loaded in this process/);
  assert.doesNotMatch(r.status + r.lines.join(" "), /validated|verified|operational/i);
  assert.ok(r.lines.some((l) => /model: org\/m @ abc · device cuda/.test(l)));
});

test("real + disabled", () => {
  assert.match(describeBackend(info({ state: "disabled" })).status, /disabled/);
});

test("mock is loud and never described as inference", () => {
  const r = describeBackend(info({ kind: "mock", model_id: "mock/org/m", backend: "mock" }));
  assert.match(r.status, /MOCK/);
  assert.equal(r.tone, "warn");
  assert.ok(r.lines.some((l) => /not model inference/.test(l)));
});

test("unavailable shows code and (already redacted) error; nothing substituted", () => {
  const r = describeBackend(info({ kind: "unavailable", state: "unavailable", error_code: "embedding_backend_unavailable", error: "Required package(s) not installed: sentence_transformers" }));
  assert.equal(r.status, "UNAVAILABLE");
  assert.equal(r.tone, "danger");
  assert.ok(r.lines.some((l) => /embedding_backend_unavailable/.test(l)));
  assert.ok(r.lines.some((l) => /not installed/.test(l)));
  assert.ok(r.lines.some((l) => /Nothing is substituted/.test(l)));
  assert.ok(!r.lines.some((l) => /inference/i.test(l) && !/substituted/.test(l)));
});

test("inference outcomes are reported separately from load state", () => {
  const ok = describeBackend(info({ state: "loaded", inference_succeeded: true, inference_calls: 3, inference_failures: 1 }));
  assert.ok(ok.lines.some((l) => /Last inference succeeded \(3 call\(s\), 1 failed\)/.test(l)));
  const bad = describeBackend(info({ state: "loaded", inference_succeeded: false, inference_calls: 2, inference_failures: 2, last_error: "OSError: <path>" }));
  assert.ok(bad.lines.some((l) => /Last inference failed: OSError: <path>/.test(l)));
});

test("unrecognised kind/state degrade to a neutral warning instead of throwing", () => {
  const k = describeBackend(info({ kind: "quantum" as never }));
  assert.match(k.status, /Unrecognised kind: quantum/);
  assert.equal(k.tone, "warn");
  const s = describeBackend(info({ state: "zzz" as never }));
  assert.match(s.status, /state unrecognised: zzz/);
});

test("component labels: embedding=dense, reranker, llm=QA; BM25 is a separate fixed row", () => {
  const rows = backendRows(normalizeBackendReport(fixture("backends_mock.json")));
  assert.deepEqual(rows.map((r) => r.key), ["bm25", "embedding", "reranker", "llm"]);
  assert.match(rows[1].label, /Dense/);
  assert.match(rows[3].label, /QA/);
  assert.equal(rows[0], BM25_ROW);
  assert.equal(rows[0].reported, false);
  assert.ok(rows.slice(1).every((r) => r.reported));
  assert.doesNotMatch(rows[0].status, /real|mock|unavailable/i);
});

test("banners: unavailable, mock, real-configured wording", () => {
  const mock = bannersFor(normalizeBackendReport(fixture("backends_mock.json")));
  assert.deepEqual(mock.map((b) => b.tone), ["warn"]);
  assert.match(mock[0].text, /not model inference/);
  const un = bannersFor(normalizeBackendReport(fixture("backends_unavailable.json")));
  assert.deepEqual(un.map((b) => b.tone), ["danger"]);
  const real = bannersFor(normalizeBackendReport(fixture("backends_real_not_loaded.json")));
  assert.deepEqual(real.map((b) => b.tone), ["info"]);
  assert.match(real[0].text, /does not show that models are loaded, validated or working/);
});

test("mixed report shows each applicable banner and never an all-real claim", () => {
  const b = bannersFor({ backends: [], all_real: false, any_mock: true, any_unavailable: true, mode: "", note: "" });
  assert.deepEqual(b.map((x) => x.tone), ["danger", "warn"]);
});

test("empty/odd report is inconclusive, not healthy", () => {
  const b = bannersFor(normalizeBackendReport(null));
  assert.deepEqual(b.map((x) => x.tone), ["muted"]);
});

test("fixtures: real-not-loaded rows never claim loaded", () => {
  const rows = backendRows(normalizeBackendReport(fixture("backends_real_not_loaded.json"))).slice(1);
  for (const r of rows) assert.doesNotMatch(r.status, /loaded in this process/);
});
