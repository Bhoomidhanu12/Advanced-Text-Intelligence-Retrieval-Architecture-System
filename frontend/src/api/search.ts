// Search (BM25 / dense / hybrid / rerank) and source chunks.
import { request } from "./http.ts";
import { isObject, num, str, strings } from "./normalize.ts";
import { type BackendInfo } from "./types.ts";

// ---------------------------------------------------------------- search (BM25 / dense / hybrid / rerank)
// Contracts mirror backend/app/models/retrieval.py. Nothing here is invented: a field the backend did
// not send stays null/empty. Score values are method-specific ranking scores, not probabilities.

export type SearchMode = "bm25" | "dense" | "hybrid" | "rerank";

export const SEARCH_ENDPOINTS: Record<SearchMode, string> = {
  bm25: "/api/search",
  dense: "/api/search/dense",
  hybrid: "/api/search/hybrid",
  rerank: "/api/search/rerank",
};

export type SearchParams = {
  query: string;
  mode: SearchMode;
  topK?: number;
  documentIds?: string[];
  sectionPathContains?: string;
};

export type SearchHit = {
  chunk_id: string;
  document_id: string;
  rank: number;
  score: number | null;
  score_type: string | null;
  bm25_score: number | null;
  dense_score: number | null;
  hybrid_score: number | null;
  bm25_rank: number | null;
  dense_rank: number | null;
  rerank_score: number | null;
  rerank_rank: number | null;
  reranker_model: string | null;
  contributing_retrievers: string[];
  retrieval_method: string | null;
  text: string;
  section_title: string;
  section_path: string;
  /** 0-based physical page indices, exactly as the backend reports them */
  physical_page_indices: number[];
  page_labels: (string | null)[];
  source_start_offset: number | null;
  source_end_offset: number | null;
  chunk_index: number | null;
};

export type SearchOutcome = {
  mode: SearchMode;
  query: string;
  results: SearchHit[];
  total_results: number;
  total_candidates: number | null;
  /** null when the backend did not report a duration */
  search_duration_ms: number | null;
  stage_durations_ms: { label: string; ms: number }[];
  warnings: string[];
  backends: BackendInfo[];
  reranker_model: string | null;
  embedding_model_id: string | null;
};

/** Pure: the request body for a mode. Only fields the backend defines are sent. */
export function buildSearchBody(p: SearchParams): Record<string, unknown> {
  const body: Record<string, unknown> = { query: p.query.trim(), top_k: p.topK ?? 10 };
  if (p.documentIds && p.documentIds.length > 0) body.document_ids = p.documentIds;
  const section = p.sectionPathContains?.trim();
  if (section) body.section_path_contains = section;
  return body;
}

export function numArr(v: unknown): number[] {
  return Array.isArray(v) ? v.filter((n): n is number => typeof n === "number") : [];
}

export function normalizeSearchHit(raw: unknown): SearchHit | null {
  if (!isObject(raw) || typeof raw.chunk_id !== "string" || typeof raw.document_id !== "string") return null;
  return {
    chunk_id: raw.chunk_id,
    document_id: raw.document_id,
    rank: num(raw.rank) ?? 0,
    score: num(raw.score),
    score_type: str(raw.score_type),
    bm25_score: num(raw.bm25_score),
    dense_score: num(raw.dense_score),
    hybrid_score: num(raw.hybrid_score),
    bm25_rank: num(raw.bm25_rank),
    dense_rank: num(raw.dense_rank),
    rerank_score: num(raw.rerank_score),
    rerank_rank: num(raw.rerank_rank),
    reranker_model: str(raw.reranker_model),
    contributing_retrievers: strings(raw.contributing_retrievers),
    retrieval_method: str(raw.retrieval_method),
    text: str(raw.text) ?? "",
    section_title: str(raw.section_title) ?? "",
    section_path: str(raw.section_path) ?? "",
    physical_page_indices: numArr(raw.physical_page_indices),
    page_labels: Array.isArray(raw.page_labels)
      ? raw.page_labels.map((l) => (typeof l === "string" ? l : null))
      : [],
    source_start_offset: num(raw.source_start_offset),
    source_end_offset: num(raw.source_end_offset),
    chunk_index: num(raw.chunk_index),
  };
}

export function normalizeSearchOutcome(mode: SearchMode, raw: unknown): SearchOutcome {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  const results = (Array.isArray(r.results) ? r.results : [])
    .map(normalizeSearchHit)
    .filter((h): h is SearchHit => h !== null);
  const stages: { label: string; ms: number }[] = [];
  const stage = (label: string, v: unknown) => {
    const n = num(v);
    if (n !== null) stages.push({ label, ms: n });
  };
  if (mode === "hybrid") {
    stage("BM25", r.bm25_duration_ms);
    stage("Dense", r.dense_duration_ms);
    stage("Fusion", r.fusion_duration_ms);
  } else if (mode === "rerank") {
    stage("Hybrid candidates", r.hybrid_duration_ms);
    stage("Rerank", r.rerank_duration_ms);
  }
  return {
    mode,
    query: str(r.query) ?? "",
    results,
    total_results: num(r.total_results) ?? results.length,
    total_candidates: num(r.total_candidates) ?? num(r.candidate_count),
    search_duration_ms: num(r.search_duration_ms),
    stage_durations_ms: stages,
    warnings: strings(r.warnings),
    backends: (Array.isArray(r.backends) ? r.backends.filter(isObject) : []) as unknown as BackendInfo[],
    reranker_model: str(r.reranker_model),
    embedding_model_id: str(r.embedding_model_id),
  };
}

export async function searchDocuments(p: SearchParams, signal?: AbortSignal): Promise<SearchOutcome> {
  const res = await request(SEARCH_ENDPOINTS[p.mode], {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(buildSearchBody(p)),
    signal,
  });
  return normalizeSearchOutcome(p.mode, await res.json());
}

/** GET /documents/{id}/chunks/{chunk_id}: the stored chunk, used to inspect a hit's source evidence. */
export type SourceChunk = {
  chunk_id: string;
  document_id: string;
  text: string;
  section_path: string;
  physical_page_indices: number[];
  page_labels: (string | null)[];
  source_start_offset: number | null;
  source_end_offset: number | null;
  text_hash: string | null;
};

export function chunkDetailUrl(documentId: string, chunkId: string): string {
  return `/api/documents/${encodeURIComponent(documentId)}/chunks/${encodeURIComponent(chunkId)}`;
}

export function normalizeSourceChunk(raw: unknown): SourceChunk {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  return {
    chunk_id: str(r.chunk_id) ?? "",
    document_id: str(r.document_id) ?? "",
    text: str(r.text) ?? "",
    section_path: str(r.section_path) ?? "",
    physical_page_indices: numArr(r.physical_page_indices),
    page_labels: Array.isArray(r.page_labels) ? r.page_labels.map((l) => (typeof l === "string" ? l : null)) : [],
    source_start_offset: num(r.source_start_offset),
    source_end_offset: num(r.source_end_offset),
    text_hash: str(r.text_hash),
  };
}

export async function getSourceChunk(documentId: string, chunkId: string): Promise<SourceChunk> {
  const res = await request(chunkDetailUrl(documentId, chunkId));
  return normalizeSourceChunk(await res.json());
}
