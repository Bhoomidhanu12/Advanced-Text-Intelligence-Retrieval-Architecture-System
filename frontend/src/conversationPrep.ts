import {
  buildBm25Index,
  buildDenseIndex,
  chunkDocument,
  parseDocument,
  type DocumentSummary,
} from "./api.ts";

export type PrepStage = "parse" | "chunks" | "bm25" | "dense";
export type PrepEvent = {
  documentId: string;
  stage: PrepStage;
  status: "running" | "completed" | "failed" | "skipped";
  /** measured in the browser around the request; absent unless the request ran */
  durationMs?: number;
  /** real counts from the response */
  detail?: string;
  error?: string;
};

export const PREP_STAGES: { stage: PrepStage; label: string; busy: string }[] = [
  { stage: "parse", label: "PDF parsing", busy: "Parsing PDF…" },
  { stage: "chunks", label: "Chunking", busy: "Chunking document…" },
  { stage: "bm25", label: "BM25 index", busy: "Building BM25 index…" },
  { stage: "dense", label: "Embedding index", busy: "Building embedding index…" },
];

export type PrepApi = Record<PrepStage, (documentId: string) => Promise<unknown>>;

const API: PrepApi = { parse: parseDocument, chunks: chunkDocument, bm25: buildBm25Index, dense: buildDenseIndex };

function countDetail(stage: PrepStage, result: unknown): string | undefined {
  const r = (result ?? {}) as Record<string, unknown>;
  if (stage === "parse" && typeof r.page_count === "number") return `${r.page_count} pages`;
  if (typeof r.chunk_count === "number") return `${r.chunk_count} chunks`;
  return undefined;
}

/** Runs only the steps the backend has not recorded. Each event reflects a real request. */
export async function prepareDocument(
  doc: DocumentSummary,
  onEvent?: (event: PrepEvent) => void,
  api: PrepApi = API,
): Promise<void> {
  const documentId = doc.document_id;
  for (const { stage } of PREP_STAGES) {
    if (doc.pipeline?.[stage].state === "recorded") {
      onEvent?.({ documentId, stage, status: "skipped", detail: "already recorded" });
      continue;
    }
    onEvent?.({ documentId, stage, status: "running" });
    const started = Date.now();
    try {
      const result = await api[stage](documentId);
      onEvent?.({ documentId, stage, status: "completed", durationMs: Date.now() - started, detail: countDetail(stage, result) });
    } catch (err) {
      const error = err instanceof Error ? err.message : "Preparation failed";
      onEvent?.({ documentId, stage, status: "failed", durationMs: Date.now() - started, error });
      throw err;
    }
  }
}
