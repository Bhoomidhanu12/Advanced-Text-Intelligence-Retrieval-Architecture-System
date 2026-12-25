// Pure presentation logic for search. No React, no I/O (testable with `node --test`).
// Honesty: scores are method-specific ranking values (BM25 / cosine / RRF / cross-encoder logit),
// NOT probabilities or confidence, and are not comparable across methods.

import { ApiError, type BackendInfo, type DocumentSummary, type SearchHit, type SearchMode, type SearchOutcome } from "./api.ts";

export const MODE_OPTIONS: { mode: SearchMode; label: string; needs: ("bm25" | "dense")[]; hint: string }[] = [
  { mode: "bm25", label: "BM25", needs: ["bm25"], hint: "Lexical keyword matching. No model." },
  { mode: "dense", label: "Dense", needs: ["dense"], hint: "Embedding similarity (cosine)." },
  { mode: "hybrid", label: "Hybrid (RRF)", needs: ["bm25", "dense"], hint: "BM25 + dense fused with Reciprocal Rank Fusion." },
  { mode: "rerank", label: "Hybrid + rerank", needs: ["bm25", "dense"], hint: "Hybrid candidates re-ordered by a cross-encoder." },
];

export const MAX_QUERY_CHARS = 1000;

export function validateQuery(q: string): string | null {
  const t = q.trim();
  if (!t) return "Enter a search query.";
  if (t.length > MAX_QUERY_CHARS) return `Query is too long (max ${MAX_QUERY_CHARS} characters).`;
  return null;
}

/** Documents whose recorded pipeline says the needed index exists (metadata only; not verified on disk). */
export function searchableDocuments(docs: DocumentSummary[], mode: SearchMode): DocumentSummary[] {
  const needs = MODE_OPTIONS.find((m) => m.mode === mode)?.needs ?? [];
  return docs.filter((d) =>
    needs.every((n) => {
      const st = n === "bm25" ? d.pipeline?.bm25.state : d.pipeline?.dense.state;
      return st === "recorded";
    }),
  );
}

export function pageText(hit: Pick<SearchHit, "physical_page_indices" | "page_labels">): string {
  const idx = hit.physical_page_indices;
  if (idx.length === 0) return "page not reported";
  const first = idx[0] + 1;
  const last = idx[idx.length - 1] + 1;
  const labels = hit.page_labels.filter((l): l is string => !!l);
  const phys = first === last ? `physical page ${first}` : `physical pages ${first}–${last}`;
  return labels.length ? `${phys} (label ${labels[0]}${labels.length > 1 ? `–${labels[labels.length - 1]}` : ""})` : phys;
}

export function formatScore(v: number | null): string {
  if (v === null) return "—";
  const a = Math.abs(v);
  return a !== 0 && a < 0.001 ? v.toExponential(2) : v.toFixed(4);
}

export type ScoreLine = { label: string; value: string };

/** The primary score and any component scores the backend reported, each labelled by what it is. */
export function scoreLines(hit: SearchHit, mode: SearchMode): ScoreLine[] {
  const lines: ScoreLine[] = [];
  if (mode === "rerank") {
    lines.push({ label: "Rerank score (cross-encoder)", value: formatScore(hit.rerank_score) });
    if (hit.rerank_rank !== null) lines.push({ label: "Rerank rank", value: String(hit.rerank_rank) });
    lines.push({ label: "Hybrid score (RRF)", value: formatScore(hit.hybrid_score) });
  } else if (mode === "hybrid") {
    lines.push({ label: "RRF score", value: formatScore(hit.hybrid_score ?? hit.score) });
  } else if (mode === "dense") {
    lines.push({ label: "Cosine similarity", value: formatScore(hit.dense_score ?? hit.score) });
  } else {
    lines.push({ label: "BM25 score", value: formatScore(hit.bm25_score ?? hit.score) });
  }
  if (mode === "hybrid" || mode === "rerank") {
    if (hit.bm25_rank !== null) lines.push({ label: "BM25 rank", value: String(hit.bm25_rank) });
    if (hit.dense_rank !== null) lines.push({ label: "Dense rank", value: String(hit.dense_rank) });
  }
  return lines;
}

export function methodLabel(hit: SearchHit, mode: SearchMode): string {
  const base = hit.retrieval_method ?? mode;
  return hit.contributing_retrievers.length ? `${base} (${hit.contributing_retrievers.join(" + ")})` : base;
}

export function excerpt(text: string, max = 280): string {
  const t = text.replace(/\s+/g, " ").trim();
  return t.length <= max ? t : `${t.slice(0, max).trimEnd()}…`;
}

export type SearchFailureKind = "unreachable" | "not_ready" | "backend_unavailable" | "disabled" | "invalid" | "server";
export type SearchFailure = { kind: SearchFailureKind; message: string; retryable: boolean };

/** Classifies an error from the search endpoints; never reports success for a failure. */
export function classifySearchError(err: unknown): SearchFailure {
  if (err instanceof ApiError) {
    if (err.status === 0) return { kind: "unreachable", message: err.message, retryable: true };
    if (err.status === 409)
      return { kind: "not_ready", message: `${err.message} Build the required indexes in the document pipeline first.`, retryable: false };
    if (err.status === 503) return { kind: "backend_unavailable", message: err.message, retryable: true };
    if (err.status === 403 && err.code === "reranker_disabled")
      return { kind: "disabled", message: err.message, retryable: false };
    if (err.status === 404) return { kind: "invalid", message: err.message, retryable: false };
    if (err.status >= 400 && err.status < 500) return { kind: "invalid", message: err.message, retryable: false };
    return { kind: "server", message: err.message, retryable: true };
  }
  return { kind: "server", message: err instanceof Error ? err.message : "Search failed", retryable: true };
}

export type BackendBadge = { text: string; tone: "info" | "warn" | "danger" | "muted" };

/** Mock/real/unavailable labels from the backends a response reports (BM25 reports none: no model). */
export function backendBadges(outcome: Pick<SearchOutcome, "mode" | "backends">): BackendBadge[] {
  if (outcome.mode === "bm25") return [{ text: "BM25: lexical, no model", tone: "muted" }];
  if (outcome.backends.length === 0)
    return [{ text: "Backend kind not reported by this response", tone: "warn" }];
  return outcome.backends.map((b: BackendInfo) => {
    const what = b.component === "embedding" ? "Embeddings" : b.component === "reranker" ? "Reranker" : "LLM";
    if (b.kind === "mock") return { text: `${what}: MOCK (test double, not model inference)`, tone: "warn" as const };
    if (b.kind === "unavailable") return { text: `${what}: UNAVAILABLE`, tone: "danger" as const };
    return { text: `${what}: real · ${b.model_id}${b.device ? ` · ${b.device}` : ""}`, tone: "info" as const };
  });
}

export function formatDuration(ms: number | null): string {
  if (ms === null) return "not reported";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${Math.round(ms)} ms`;
}
