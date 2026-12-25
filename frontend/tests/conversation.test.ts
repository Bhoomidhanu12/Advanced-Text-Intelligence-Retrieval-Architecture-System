import { test } from "node:test";
import assert from "node:assert/strict";
import {
  applyStageEvent,
  canSendPrompt,
  citationIsVerified,
  consumeSseBuffer,
  documentIsReady,
  documentPrepLabel,
  pendingStages,
  stageMetaText,
  answerDocumentUse,
  selectionBlock,
  selectionSummary,
} from "../src/conversationView.ts";
import type { DocumentSummary } from "../src/api.ts";

const readyDoc = {
  document_id: "a".repeat(32),
  original_filename: "a.pdf",
  size_bytes: 10,
  status: "ready",
  created_at: "",
  page_count: 1,
  error_message: null,
  pipeline: {
    parse: { state: "recorded", source: "metadata", recorded_status: "parsed", count: 1, artifact_checked: true, note: null },
    chunks: { state: "recorded", source: "metadata", recorded_status: "chunked", count: 1, artifact_checked: true, note: null },
    bm25: { state: "recorded", source: "metadata", recorded_status: "indexed", count: 1, artifact_checked: true, note: null },
    dense: { state: "recorded", source: "metadata", recorded_status: "indexed", count: 1, artifact_checked: true, note: null },
    note: "",
  },
} as DocumentSummary;

test("prompts stay blocked until a document is ready", () => {
  assert.equal(canSendPrompt({ query: "What?", readyCount: 0, preparing: false, sending: false }), "Upload and prepare at least one PDF before asking.");
  assert.equal(canSendPrompt({ query: "What?", readyCount: 1, preparing: true, sending: false }), "Wait until document preparation finishes.");
  assert.equal(canSendPrompt({ query: "What?", readyCount: 1, preparing: false, sending: false }), null);
});

test("document readiness uses recorded BM25 and dense stages only", () => {
  assert.equal(documentIsReady(readyDoc), true);
  assert.match(documentPrepLabel(readyDoc), /ready/);
});

test("pipeline events update only the reported stage", () => {
  const next = applyStageEvent(pendingStages(), {
    stage: "bm25_retrieval",
    status: "completed",
    duration_ms: 12,
    metadata: { candidate_count: 4, result_count: 2 },
  });
  const bm25 = next.find((s) => s.stage === "bm25_retrieval");
  assert.equal(bm25?.status, "completed");
  assert.equal(bm25?.duration_ms, 12);
  assert.match(stageMetaText(bm25!), /4 candidates/);
  assert.equal(next.find((s) => s.stage === "query_embedding")?.status, "pending");
});

test("SSE buffer parser keeps incomplete trailing data", () => {
  const { events, rest } = consumeSseBuffer('data: {"event":"stage","stage":"bm25_retrieval"}\n\ndata: {"event":"ans');
  assert.equal(events.length, 1);
  assert.equal(rest.startsWith("data:"), true);
});

test("citations are verified only from backend validation fields", () => {
  assert.equal(citationIsVerified({ stale: false, validation_status: "valid" }), true);
  assert.equal(citationIsVerified({ stale: true, validation_status: "valid" }), false);
  assert.equal(citationIsVerified({ stale: false, validation_status: "invalid" }), false);
});

test("a question needs a selection made only of indexed, existing documents", () => {
  const unready = { ...readyDoc, document_id: "b".repeat(32), original_filename: "b.pdf", pipeline: null } as DocumentSummary;
  const docs = [readyDoc, unready];
  assert.match(selectionBlock(docs, []) ?? "", /Select at least one/);
  assert.equal(selectionBlock(docs, [readyDoc.document_id]), null);
  assert.match(selectionBlock(docs, [readyDoc.document_id, unready.document_id]) ?? "", /Not indexed yet: b\.pdf/);
  assert.match(selectionBlock(docs, ["c".repeat(32)]) ?? "", /no longer available/);
  assert.equal(
    canSendPrompt({ query: "What?", readyCount: 1, preparing: false, sending: false, selectionError: selectionBlock(docs, []) }),
    "Select at least one indexed document.",
  );
  assert.equal(selectionSummary(1, 3), "Documents: 1 of 3 selected");
});

test("each answer reports searched and cited documents", () => {
  const documents = [
    { document_id: "x", filename: "x.pdf" },
    { document_id: "y", filename: "y.pdf" },
  ];
  const answer = { citations: [{ document_id: "y" }] } as Parameters<typeof answerDocumentUse>[1];
  assert.deepEqual(answerDocumentUse(documents, answer), { searched: ["x.pdf", "y.pdf"], cited: ["y.pdf"] });
});
