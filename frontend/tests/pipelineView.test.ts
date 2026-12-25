import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeSummary, type StageStatus } from "../src/api.ts";
import { FRESHNESS_NOTE, describePipeline, describeStage, detailSignature } from "../src/pipelineView.ts";
import { fixture } from "./helpers.ts";

function stage(over: Partial<StageStatus>): StageStatus {
  return { state: "not_run", source: "metadata", recorded_status: null, count: null, artifact_checked: false, note: null, ...over };
}

test("recorded shows the word 'recorded' and the count, never 'done' or 'fresh'", () => {
  const c = describeStage("Chunks", "chunks", stage({ state: "recorded", count: 12, artifact_checked: true, source: "metadata+artifact_check" }));
  assert.equal(c.text, "recorded");
  assert.equal(c.count, "12 chunks");
  assert.equal(c.tone, "info");
  assert.doesNotMatch(c.text + c.title, /\b(done|complete|fresh|ready)\b/i);
  assert.match(c.title, /artifact file checked/);
  assert.match(c.title, /freshness/i);
});

test("not_run is muted and has no count", () => {
  const c = describeStage("Dense", "chunks embedded", stage({}));
  assert.equal(c.text, "not run");
  assert.equal(c.tone, "muted");
  assert.equal(c.count, null);
  assert.match(c.title, /metadata only/);
});

test("missing_artifact is a danger state", () => {
  const c = describeStage("Dense", "chunks embedded", stage({ state: "missing_artifact", count: 3, note: "Completion is recorded but the artifact file is missing." }));
  assert.equal(c.text, "file missing");
  assert.equal(c.tone, "danger");
  assert.match(c.note ?? "", /missing/);
});

test("unknown shows the raw recorded value; unrecognised state is flagged, not hidden", () => {
  const u = describeStage("Chunks", "chunks", stage({ state: "unknown", recorded_status: "weird" }));
  assert.equal(u.text, "unknown (weird)");
  assert.equal(u.tone, "warn");
  const x = describeStage("Chunks", "chunks", stage({ state: "future_state" as never }));
  assert.match(x.text, /unrecognised: future_state/);
});

test("parse has no unit", () => {
  assert.equal(describeStage("Parse", "", stage({ state: "recorded", count: 4 })).count, "4");
});

test("no pipeline object => 'not reported', and no stages are invented", () => {
  const v = describePipeline(normalizeSummary({ document_id: "a", original_filename: "a.pdf", size_bytes: 1, status: "ready", created_at: "", page_count: null, error_message: null }));
  assert.equal(v.available, false);
  assert.match((v as { message: string }).message, /not reported by this backend version/);
});

test("fixture documents render the expected chips in order", () => {
  const docs = fixture<{ documents: unknown[] }>("documents_list.json").documents.map(normalizeSummary);
  const byName = Object.fromEntries(docs.map((d) => [d.original_filename, describePipeline(d)]));
  const chips = (n: string) => {
    const v = byName[n];
    assert.ok(v.available);
    return v.available ? v.chips : [];
  };
  assert.deepEqual(chips("A.pdf").map((c) => c.text), ["not run", "not run", "not run", "not run"]);
  assert.deepEqual(chips("B.pdf").map((c) => c.text), ["recorded", "not run", "not run", "not run"]);
  assert.deepEqual(chips("C.pdf").map((c) => c.text), ["recorded", "recorded", "recorded", "not run"]);
  assert.deepEqual(chips("D.pdf").map((c) => c.text), ["recorded", "recorded", "recorded", "recorded"]);
  assert.deepEqual(chips("E.pdf").map((c) => c.text), ["recorded", "recorded", "recorded", "file missing"]);
  assert.deepEqual(chips("D.pdf").map((c) => c.label), ["Parse", "Chunks", "BM25", "Dense"]);
  assert.ok(chips("D.pdf")[1].count?.endsWith("chunks"));
});

test("pipeline note always carries the freshness limitation", () => {
  const docs = fixture<{ documents: unknown[] }>("documents_list.json").documents.map(normalizeSummary);
  const v = describePipeline(docs[0]);
  assert.ok(v.available);
  if (v.available) assert.match(v.note, /freshness/i);
  assert.match(FRESHNESS_NOTE, /not verified/);
});

test("detailSignature changes when pipeline changes, so cached details are refetched", () => {
  const docs = fixture<{ documents: unknown[] }>("documents_list.json").documents.map(normalizeSummary);
  const a = docs.find((d) => d.original_filename === "B.pdf")!;
  const c = docs.find((d) => d.original_filename === "C.pdf")!;
  assert.notEqual(detailSignature(a), detailSignature(c));
  assert.equal(detailSignature(a), detailSignature({ ...a }));
});
