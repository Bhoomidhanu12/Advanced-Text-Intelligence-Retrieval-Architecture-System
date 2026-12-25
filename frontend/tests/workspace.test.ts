import { test } from "node:test";
import assert from "node:assert/strict";
import {
  normalizeConversationSnapshot,
  normalizeConversationSummary,
  type ConversationSummary,
  type DocumentSummary,
} from "../src/api.ts";
import { prepareDocument, type PrepApi, type PrepEvent } from "../src/conversationPrep.ts";
import {
  applyConversationEvent,
  composerKeyAction,
  filterConversations,
  formatWhen,
  inheritedSelection,
  newTurn,
  prepTracker,
  queryTracker,
  readRoute,
  routeHash,
  trackerSummary,
  turnsFromSnapshot,
} from "../src/workspaceView.ts";

const id = "a".repeat(32);
const summary = (n: string, title: string, updated: string): ConversationSummary => ({
  conversation_id: n,
  title,
  created_at: updated,
  updated_at: updated,
  turn_count: 1,
  running: false,
});

test("history is ordered by latest activity and searchable by title", () => {
  const items = [summary("1", "Rivers", "2026-01-01T00:00:00Z"), summary("2", "Mountains", "2026-02-01T00:00:00Z")];
  assert.deepEqual(filterConversations(items, "").map((c) => c.conversation_id), ["2", "1"]);
  assert.deepEqual(filterConversations(items, "  RIV ").map((c) => c.conversation_id), ["1"]);
  assert.equal(normalizeConversationSummary({ title: "no id" }), null);
  assert.equal(formatWhen("not a date"), "");
  assert.match(formatWhen("2025-03-05T10:00:00Z", new Date("2026-03-05T10:00:00Z")), /2025/);
});

test("new chat and conversation routes survive a reload", () => {
  assert.deepEqual(readRoute(""), { view: "chat", conversationId: null });
  assert.deepEqual(readRoute(`#c=${id}`), { view: "chat", conversationId: id });
  assert.deepEqual(readRoute("#c=../../etc"), { view: "chat", conversationId: null });
  assert.deepEqual(readRoute("#advanced"), { view: "advanced" });
  for (const hash of ["", `#c=${id}`, "#advanced"]) assert.equal(routeHash(readRoute(hash)), hash);
});

test("Enter sends; Shift+Enter and IME composition do not", () => {
  assert.equal(composerKeyAction({ key: "Enter", shiftKey: false }), "send");
  assert.equal(composerKeyAction({ key: "Enter", shiftKey: true }), "default");
  assert.equal(composerKeyAction({ key: "Enter", shiftKey: false, isComposing: true }), "default");
  assert.equal(composerKeyAction({ key: "a", shiftKey: false }), "default");
});

const status = (items: { id: string; status: string }[], stage: string) => items.find((i) => i.id === stage)?.status;

test("the tracker shows only reported statuses, with failed and skipped kept distinct", () => {
  let turn = newTurn("local-1", "q", ["d"], [{ document_id: "d", filename: "d.pdf" }]);
  assert.ok(queryTracker(turn.stages).every((i) => i.status === "pending"));
  assert.equal(trackerSummary(queryTracker(turn.stages)), "Waiting for the first backend event");

  turn = applyConversationEvent(turn, { event: "run_started", turn_id: id });
  turn = applyConversationEvent(turn, { event: "stage", stage: "bm25_retrieval", status: "running" });
  assert.equal(turn.id, id);
  assert.match(trackerSummary(queryTracker(turn.stages)), /Running: BM25/);
  assert.equal(queryTracker(turn.stages).find((i) => i.id === "bm25_retrieval")?.durationMs, null);

  turn = applyConversationEvent(turn, {
    event: "stage",
    stage: "bm25_retrieval",
    status: "completed",
    duration_ms: 12,
    metadata: { candidate_count: 4 },
  });
  turn = applyConversationEvent(turn, { event: "stage", stage: "answer_generation", status: "failed", error_code: "x", error: "boom" });
  turn = applyConversationEvent(turn, {
    event: "stage",
    stage: "citation_verification",
    status: "skipped",
    duration_ms: 0,
    metadata: { reason: "generation failed" },
  });
  const items = queryTracker(turn.stages);
  assert.equal(status(items, "bm25_retrieval"), "completed");
  assert.equal(status(items, "answer_generation"), "failed");
  assert.equal(status(items, "citation_verification"), "skipped");
  assert.equal(status(items, "hybrid_fusion"), "pending");
  const by = (s: string) => Object.fromEntries(items.find((i) => i.id === s)!.details);
  assert.deepEqual(by("bm25_retrieval"), { Duration: "12 ms", Candidates: "4" });
  assert.deepEqual(by("answer_generation"), { Error: "x: boom" });
  // A skipped stage did no work, so it reports a reason and no duration.
  assert.deepEqual(by("citation_verification"), { Reason: "generation failed" });
  assert.match(trackerSummary(items), /Failed at Answer generation/);
});

test("a stopped run is not left looking like it is still executing", () => {
  let turn = newTurn("t", "q", [], []);
  turn = applyConversationEvent(turn, { event: "stage", stage: "answer_generation", status: "running" });
  const items = queryTracker(turn.stages, { detached: true });
  assert.equal(status(items, "answer_generation"), "interrupted");
  assert.equal(trackerSummary(items), "Live updates stopped");
});

test("a new question starts from pending stages, not the previous run's", () => {
  const done = applyConversationEvent(newTurn("1", "q", [], []), { event: "stage", stage: "bm25_retrieval", status: "completed" });
  assert.equal(status(queryTracker(done.stages), "bm25_retrieval"), "completed");
  assert.ok(queryTracker(newTurn("2", "q2", [], []).stages).every((i) => i.status === "pending"));
});

test("reopening restores saved turns, their selections and a run still in progress", () => {
  const turn = { turn_id: "t1", query: "first", retrieval_query: "first", created_at: "", answer: null, stages: [], document_ids: ["a"], documents: [] };
  const snap = normalizeConversationSnapshot({
    conversation_id: id,
    turns: [turn, { ...turn, turn_id: "t2", query: "second", document_ids: ["b", "c"] }],
    active_run: { turn_id: "t3", query: "third", status: "running", document_ids: ["c"], documents: [], stages: [] },
  });
  const turns = turnsFromSnapshot(snap);
  assert.deepEqual(turns.map((t) => [t.query, t.running, t.live]), [["first", false, false], ["second", false, false], ["third", true, true]]);
  assert.deepEqual(turns.map((t) => t.documentIds), [["a"], ["b", "c"], ["c"]]);
  assert.deepEqual(inheritedSelection(turns.slice(0, 2)), ["b", "c"]);
  assert.deepEqual(inheritedSelection([]), []);
});

test("preparation reports only real steps, skipping recorded ones and stopping at a failure", async () => {
  const stage = (state: string) => ({ state });
  const doc = {
    document_id: "d",
    pipeline: { parse: stage("recorded"), chunks: stage("not_run"), bm25: stage("not_run"), dense: stage("not_run") },
  } as unknown as DocumentSummary;
  const calls: string[] = [];
  const api: PrepApi = {
    parse: async () => void calls.push("parse"),
    chunks: async () => (calls.push("chunks"), { chunk_count: 7 }),
    bm25: async () => {
      throw new Error("index failed");
    },
    dense: async () => void calls.push("dense"),
  };
  const events: PrepEvent[] = [];
  await assert.rejects(prepareDocument(doc, (e) => events.push(e), api), (e) => (e as Error).message === "index failed");
  assert.deepEqual(calls, ["chunks"]);
  const items = prepTracker(events);
  assert.deepEqual(items.map((i) => i.status), ["skipped", "completed", "failed", "pending"]);
  assert.ok(items[1].details.some(([k, v]) => k === "Result" && v === "7 chunks"));
  assert.ok(items[1].details.some(([k]) => k.includes("measured in browser")));
});
