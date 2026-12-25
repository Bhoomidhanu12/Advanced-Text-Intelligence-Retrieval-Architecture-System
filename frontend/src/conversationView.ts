// Pure helpers for the conversational workspace. No React, no I/O.

import type { DocumentSummary, PipelineStageEvent, QaAnswer, QaCitation } from "./api.ts";
import { evidenceHealth, type EvidenceHealth } from "./qaView.ts";
import { pageText } from "./searchView.ts";

export const PIPELINE_STAGES: { stage: string; label: string }[] = [
  { stage: "request_understanding", label: "Request understanding" },
  { stage: "document_selection", label: "Document selection" },
  { stage: "bm25_retrieval", label: "BM25 retrieval" },
  { stage: "query_embedding", label: "Query embedding" },
  { stage: "semantic_retrieval", label: "Semantic retrieval" },
  { stage: "hybrid_fusion", label: "Hybrid fusion" },
  { stage: "crossencoder_rerank", label: "CrossEncoder reranking" },
  { stage: "evidence_selection", label: "Evidence selection" },
  { stage: "answer_generation", label: "Answer generation" },
  { stage: "citation_verification", label: "Citation check" },
  { stage: "final_response", label: "Final answer" },
];

export function pendingStages(): PipelineStageEvent[] {
  return PIPELINE_STAGES.map((s) => ({
    event: "stage" as const,
    stage: s.stage,
    label: s.label,
    status: "pending",
    started_at: null,
    ended_at: null,
    duration_ms: null,
    metadata: {},
    error_code: null,
    error: null,
  }));
}

export function applyStageEvent(stages: PipelineStageEvent[], incoming: Partial<PipelineStageEvent> & { stage?: string }): PipelineStageEvent[] {
  if (!incoming.stage) return stages;
  return stages.map((s) =>
    s.stage === incoming.stage
      ? {
          ...s,
          ...incoming,
          event: "stage",
          label: incoming.label ?? s.label,
          metadata: incoming.metadata ?? s.metadata,
        }
      : s,
  );
}

export function documentIsReady(doc: DocumentSummary): boolean {
  return doc.pipeline?.bm25.state === "recorded" && doc.pipeline?.dense.state === "recorded";
}

export function documentPrepLabel(doc: DocumentSummary, preparing?: string | null): string {
  if (preparing) return preparing;
  if (doc.status === "failed") return doc.error_message ? `failed: ${doc.error_message}` : "failed";
  const p = doc.pipeline;
  if (!p) return doc.status;
  if (p.parse.state !== "recorded") return "uploaded — waiting to parse";
  if (p.chunks.state !== "recorded") return "parsed — waiting to chunk";
  if (p.bm25.state !== "recorded") return "chunked — waiting to index BM25";
  if (p.dense.state !== "recorded") return "BM25 ready — waiting to index embeddings";
  return "ready";
}

export function canSendPrompt(opts: {
  query: string;
  readyCount: number;
  preparing: boolean;
  sending: boolean;
  selectionError?: string | null;
}): string | null {
  if (opts.sending) return "A question is already running.";
  if (opts.preparing) return "Wait until document preparation finishes.";
  if (opts.readyCount < 1) return "Upload and prepare at least one PDF before asking.";
  if (opts.selectionError) return opts.selectionError;
  if (!opts.query.trim()) return "Enter a question.";
  return null;
}

/** Why the current selection cannot be queried, or null. The backend re-checks all of this. */
export function selectionBlock(docs: DocumentSummary[], selectedIds: string[]): string | null {
  if (!selectedIds.length) return "Select at least one indexed document.";
  const byId = new Map(docs.map((d) => [d.document_id, d]));
  const missing = selectedIds.filter((id) => !byId.has(id));
  if (missing.length) return "A selected document is no longer available. Update the selection.";
  const unready = selectedIds.map((id) => byId.get(id)!).filter((d) => !documentIsReady(d));
  if (unready.length) return `Not indexed yet: ${unready.map((d) => d.original_filename).join(", ")}`;
  return null;
}

export function selectionSummary(selected: number, total: number): string {
  return `Documents: ${selected} of ${total} selected`;
}

/** Filenames searched for an answer, and the subset its citations point at. */
export function answerDocumentUse(
  documents: { document_id: string; filename: string }[],
  answer: Pick<QaAnswer, "citations"> | null,
): { searched: string[]; cited: string[] } {
  const citedIds = new Set((answer?.citations ?? []).map((c) => c.document_id));
  return {
    searched: documents.map((d) => d.filename),
    cited: documents.filter((d) => citedIds.has(d.document_id)).map((d) => d.filename),
  };
}

export function citationHealth(c: Pick<QaCitation, "stale" | "validation_status" | "warnings">): EvidenceHealth {
  return evidenceHealth(c);
}

export function citationIsVerified(c: Pick<QaCitation, "stale" | "validation_status">): boolean {
  return !c.stale && (c.validation_status === "valid" || c.validation_status === "valid_with_warnings");
}

export function citationLocation(c: QaCitation, documentName: string): string {
  return `${documentName} · ${pageText(c)}`;
}

export function stageMetaText(stage: PipelineStageEvent): string {
  const bits: string[] = [];
  const m = stage.metadata ?? {};
  if (typeof m.candidate_count === "number") bits.push(`${m.candidate_count} candidates`);
  if (typeof m.result_count === "number") bits.push(`${m.result_count} results`);
  if (typeof m.evidence_count === "number") bits.push(`${m.evidence_count} evidence`);
  if (typeof m.citation_count === "number") bits.push(`${m.citation_count} citations`);
  if (typeof m.document_count === "number") bits.push(`${m.document_count} documents`);
  if (Array.isArray(m.document_labels)) bits.push(m.document_labels.join(", "));
  if (m.selection_source === "inherited") bits.push("selection inherited");
  if (typeof m.model_id === "string") bits.push(String(m.model_id));
  if (typeof m.backend === "string") bits.push(String(m.backend));
  if (typeof m.vector_store_backend === "string") bits.push(`store ${m.vector_store_backend}`);
  if (typeof m.reason === "string") bits.push(String(m.reason));
  if (typeof m.answer_status === "string") bits.push(String(m.answer_status));
  return bits.join(" · ");
}

export function mockNotice(answer: QaAnswer | null): string | null {
  if (!answer) return null;
  if (answer.generation_backend === "mock" || (answer.generation_model ?? "").startsWith("mock/")) {
    return "Mock backend — not real model output";
  }
  if (answer.backends.some((b) => b.kind === "mock")) return "Mock backend — not real model output";
  return null;
}

export function consumeSseBuffer(buffer: string): { events: unknown[]; rest: string } {
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  const events: unknown[] = [];
  for (const part of parts) {
    const line = part.split("\n").find((l) => l.startsWith("data:"));
    if (!line) continue;
    events.push(JSON.parse(line.slice(5).trim()));
  }
  return { events, rest };
}
