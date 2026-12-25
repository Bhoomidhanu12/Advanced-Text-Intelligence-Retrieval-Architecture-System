// Pure workspace logic: routing, history, chat turns, pipeline tracker. No React, no I/O.

import {
  normalizeQaAnswer,
  type ConversationEvent,
  type ConversationSnapshot,
  type ConversationSummary,
  type PipelineStageEvent,
  type QaAnswer,
  type SelectedDocument,
} from "./api.ts";
import { PREP_STAGES, type PrepEvent } from "./conversationPrep.ts";
import { PIPELINE_STAGES, applyStageEvent, pendingStages } from "./conversationView.ts";

// ---------------------------------------------------------------- routing

export type Route = { view: "chat"; conversationId: string | null } | { view: "advanced" };

export function readRoute(hash: string): Route {
  if (hash === "#advanced") return { view: "advanced" };
  const match = /^#c=([0-9a-f]{32})$/i.exec(hash);
  return { view: "chat", conversationId: match ? match[1] : null };
}

export function routeHash(route: Route): string {
  if (route.view === "advanced") return "#advanced";
  return route.conversationId ? `#c=${route.conversationId}` : "";
}

// ---------------------------------------------------------------- history

export function filterConversations(items: ConversationSummary[], search: string): ConversationSummary[] {
  const needle = search.trim().toLowerCase();
  return [...items]
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    .filter((c) => !needle || c.title.toLowerCase().includes(needle));
}

export function formatWhen(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString([], {
    day: "numeric",
    month: "short",
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  });
}

// ---------------------------------------------------------------- composer

export function composerKeyAction(e: { key: string; shiftKey: boolean; isComposing?: boolean }): "send" | "default" {
  return e.key === "Enter" && !e.shiftKey && !e.isComposing ? "send" : "default";
}

// ---------------------------------------------------------------- chat turns

export type ChatTurn = {
  id: string;
  query: string;
  answer: QaAnswer | null;
  error: string | null;
  stages: PipelineStageEvent[];
  running: boolean;
  documentIds: string[];
  documents: SelectedDocument[];
  /** true: this browser is receiving (or received) the run's events as they happened */
  live: boolean;
  /** the browser stopped listening before a result; the server may still finish */
  detached: boolean;
};

export function newTurn(id: string, query: string, documentIds: string[], documents: SelectedDocument[]): ChatTurn {
  return {
    id,
    query,
    documentIds,
    documents,
    answer: null,
    error: null,
    stages: pendingStages(),
    running: true,
    live: true,
    detached: false,
  };
}

export function applyConversationEvent(turn: ChatTurn, event: ConversationEvent): ChatTurn {
  switch (event.event) {
    case "run_started":
      return { ...turn, id: event.turn_id ?? turn.id, stages: event.stages ?? turn.stages, running: true };
    case "stage":
      if (!event.stage) return turn;
      return {
        ...turn,
        stages: applyStageEvent(turn.stages, {
          stage: event.stage,
          label: event.label ?? null,
          status: event.status ?? "pending",
          started_at: event.started_at ?? null,
          ended_at: event.ended_at ?? null,
          duration_ms: event.duration_ms ?? null,
          metadata: event.metadata ?? {},
          error_code: event.error_code ?? null,
          error: event.error ?? null,
        }),
      };
    case "answer":
      if (!event.answer) return turn;
      return {
        ...turn,
        answer: normalizeQaAnswer(event.answer),
        documents: event.documents ?? turn.documents,
        running: false,
        error: null,
      };
    case "error":
      return { ...turn, error: event.error ?? "Conversation failed", running: false };
    case "run_finished":
      return { ...turn, running: false };
    default:
      return turn;
  }
}

export function turnsFromSnapshot(snap: ConversationSnapshot): ChatTurn[] {
  const turns: ChatTurn[] = snap.turns.map((t) => ({
    id: t.turn_id,
    query: t.query,
    answer: t.answer,
    error: t.error,
    stages: t.stages,
    running: false,
    documentIds: t.document_ids,
    documents: t.documents,
    live: false,
    detached: false,
  }));
  const active = snap.active_run;
  if (active?.status === "running" && !turns.some((t) => t.id === active.turn_id)) {
    turns.push({
      ...newTurn(active.turn_id ?? "running", active.query, active.document_ids, active.documents),
      stages: active.stages,
    });
  }
  return turns;
}

/** The selection a follow-up inherits when a saved conversation is reopened. */
export function inheritedSelection(turns: ChatTurn[]): string[] {
  for (let i = turns.length - 1; i >= 0; i--) {
    if (turns[i].documentIds.length) return turns[i].documentIds;
  }
  return [];
}

// ---------------------------------------------------------------- pipeline tracker

export type TrackerStatus = "pending" | "running" | "completed" | "failed" | "skipped" | "interrupted";
export type TrackerItem = {
  id: string;
  label: string;
  short: string;
  status: TrackerStatus;
  durationMs: number | null;
  details: [string, string][];
};

const SHORT: Record<string, string> = {
  request_understanding: "Request",
  document_selection: "Documents",
  bm25_retrieval: "BM25",
  query_embedding: "Embedding",
  semantic_retrieval: "Semantic",
  hybrid_fusion: "Fusion",
  crossencoder_rerank: "Reranking",
  evidence_selection: "Evidence",
  answer_generation: "Generation",
  citation_verification: "Citation check",
  final_response: "Final answer",
};

const META_LABELS: [string, string][] = [
  ["document_count", "Documents"],
  ["document_labels", "Searched"],
  ["selection_source", "Selection"],
  ["retrieval_mode", "Retrieval mode"],
  ["candidate_count", "Candidates"],
  ["result_count", "Results"],
  ["evidence_count", "Evidence records"],
  ["usable_evidence_count", "Usable evidence"],
  ["citation_count", "Citations"],
  ["model_id", "Model"],
  ["backend", "Backend"],
  ["backend_kind", "Backend kind"],
  ["device", "Device"],
  ["embedding_dimension", "Embedding dimension"],
  ["vector_store_backend", "Vector store"],
  ["answer_status", "Answer status"],
  ["search_count", "Searches"],
  ["calls_done", "Model calls done"],
  ["calls_planned", "Model calls planned"],
  ["generation_calls", "Model calls"],
  ["quoted_claims", "Quoted statements"],
  ["partial_claims", "Partly supported statements"],
  ["unverified_claims", "Unverified statements"],
  ["withheld_claims", "Withheld statements"],
  ["reason", "Reason"],
];

export function formatMs(ms: number): string {
  return ms < 1 ? "<1 ms" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`;
}

export const STATUS_TEXT: Record<TrackerStatus, string> = {
  pending: "Pending",
  running: "Running",
  completed: "Done",
  failed: "Failed",
  skipped: "Skipped",
  interrupted: "Unknown",
};

/** Only what the backend reported. A stage it never mentioned stays pending. */
export function queryTracker(stages: PipelineStageEvent[], opts: { detached?: boolean } = {}): TrackerItem[] {
  const byId = new Map(stages.map((s) => [s.stage, s]));
  return PIPELINE_STAGES.map((spec) => {
    const s = byId.get(spec.stage);
    let status = (s?.status ?? "pending") as TrackerStatus;
    if (status === "running" && opts.detached) status = "interrupted";
    const durationMs = status === "completed" || status === "failed" ? (s?.duration_ms ?? null) : null;
    const details: [string, string][] = [];
    if (durationMs !== null) details.push(["Duration", formatMs(durationMs)]);
    for (const [key, label] of META_LABELS) {
      const value = s?.metadata?.[key];
      if (value === undefined || value === null || value === "") continue;
      details.push([label, Array.isArray(value) ? value.join(", ") : String(value)]);
    }
    if (s?.error) details.push(["Error", s.error_code ? `${s.error_code}: ${s.error}` : s.error]);
    return { id: spec.stage, label: spec.label, short: SHORT[spec.stage] ?? spec.label, status, durationMs, details };
  });
}

export function prepTracker(events: PrepEvent[]): TrackerItem[] {
  return PREP_STAGES.map((spec) => {
    const e = [...events].reverse().find((x) => x.stage === spec.stage);
    const durationMs = e?.durationMs ?? null;
    const details: [string, string][] = [];
    if (durationMs !== null) details.push(["Request time (measured in browser)", formatMs(durationMs)]);
    if (e?.detail) details.push(["Result", e.detail]);
    if (e?.error) details.push(["Error", e.error]);
    return { id: spec.stage, label: spec.label, short: spec.label, status: e?.status ?? "pending", durationMs, details };
  });
}

export function trackerSummary(items: TrackerItem[]): string {
  const failed = items.find((i) => i.status === "failed");
  if (failed) return `Failed at ${failed.label}`;
  const running = items.find((i) => i.status === "running");
  if (running) return `Running: ${running.label}`;
  if (items.some((i) => i.status === "interrupted")) return "Live updates stopped";
  if (items.every((i) => i.status === "pending")) return "Waiting for the first backend event";
  if (items.every((i) => i.status === "completed" || i.status === "skipped")) {
    const skipped = items.filter((i) => i.status === "skipped").length;
    return skipped ? `Finished · ${skipped} skipped` : "Finished";
  }
  return "Waiting for the next backend event";
}
