// Health, backends, documents and preparation actions.
import { request } from "./http.ts";
import { isObject, normalizePipeline, num, str, strings } from "./normalize.ts";
import { type BackendInfo, type BackendReport, type ChunkOptions, type ChunkSummary, type DenseBuildSummary, type DocumentDetail, type DocumentSummary, type Health, type IndexBuildSummary, type ReportedEmbeddingBackend } from "./types.ts";

export function normalizeSummary(raw: unknown): DocumentSummary {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  return { ...(r as unknown as DocumentSummary), pipeline: normalizePipeline(r.pipeline) };
}

export function normalizeDetail(raw: unknown): DocumentDetail {
  const s = normalizeSummary(raw);
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  return {
    ...(s as DocumentDetail),
    warnings: Array.isArray(r.warnings) ? r.warnings.filter((w): w is string => typeof w === "string") : [],
  };
}

export function normalizeBackendReport(raw: unknown): BackendReport {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  const list = Array.isArray(r.backends) ? r.backends.filter(isObject) : [];
  return {
    backends: list as unknown as BackendInfo[],
    all_real: r.all_real === true,
    any_mock: r.any_mock === true,
    any_unavailable: r.any_unavailable === true,
    mode: typeof r.mode === "string" ? r.mode : "",
    note: typeof r.note === "string" ? r.note : "",
  };
}

const UP_TO_DATE = /already up to date/i;

/** Keeps only counts/config/warnings. The chunk texts in `chunks` are never retained. */
export function normalizeChunkSummary(raw: unknown): ChunkSummary {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  return {
    document_id: str(r.document_id) ?? "",
    chunk_count: num(r.chunk_count) ?? 0,
    chunking_strategy: str(r.chunking_strategy),
    chunking_config_version: str(r.chunking_config_version),
    max_chars: num(r.max_chars),
    overlap: num(r.overlap),
    warnings: strings(r.warnings),
  };
}

export function normalizeIndexBuild(raw: unknown): IndexBuildSummary {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  const warnings = strings(r.warnings);
  return {
    document_id: str(r.document_id) ?? "",
    indexed: r.indexed === true,
    chunk_count: num(r.chunk_count) ?? 0,
    build_duration_ms: num(r.build_duration_ms) ?? 0,
    warnings,
    already_up_to_date: warnings.some((w) => UP_TO_DATE.test(w)),
  };
}

export function normalizeDenseBuild(raw: unknown): DenseBuildSummary {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  const list = Array.isArray(r.backends) ? r.backends.filter(isObject) : [];
  const emb = list.find((b) => b.component === "embedding");
  let embedding_backend: ReportedEmbeddingBackend | null = null;
  if (emb) {
    const kind = emb.kind === "real" || emb.kind === "mock" || emb.kind === "unavailable" ? emb.kind : "unknown";
    embedding_backend = { kind, state: str(emb.state), model_id: str(emb.model_id) };
  }
  return {
    ...normalizeIndexBuild(raw),
    embedding_model_id: str(r.embedding_model_id),
    embedding_dimension: num(r.embedding_dimension),
    embedding_backend,
  };
}

/**
 * Pure. An ordinary chunk call sends NO `force` parameter (the backend then returns cached chunks
 * when they already exist, a no-op); `force=true` is only sent when explicitly requested.
 */
export function chunkUrl(documentId: string, opts: ChunkOptions = {}): string {
  const q = new URLSearchParams();
  if (opts.force === true) q.set("force", "true");
  if (typeof opts.maxChars === "number") q.set("max_chars", String(opts.maxChars));
  if (typeof opts.overlap === "number") q.set("overlap", String(opts.overlap));
  const qs = q.toString();
  return `/api/documents/${encodeURIComponent(documentId)}/chunks${qs ? `?${qs}` : ""}`;
}

export function bm25IndexUrl(documentId: string, force = false): string {
  return `/api/documents/${encodeURIComponent(documentId)}/index${force ? "?force=true" : ""}`;
}

export function denseIndexUrl(documentId: string, force = false): string {
  return `/api/documents/${encodeURIComponent(documentId)}/dense-index${force ? "?force=true" : ""}`;
}

// ---------------------------------------------------------------- client

export async function fetchHealth(): Promise<Health> {
  const res = await request("/api/health");
  return res.json();
}

export async function fetchBackends(): Promise<BackendReport> {
  const res = await request("/api/system/backends");
  return normalizeBackendReport(await res.json());
}

export async function listDocuments(): Promise<DocumentSummary[]> {
  const res = await request("/api/documents");
  const body = await res.json();
  const items: unknown[] = Array.isArray(body?.documents) ? body.documents : [];
  return items.map(normalizeSummary);
}

export async function getDocument(documentId: string): Promise<DocumentDetail> {
  const res = await request(`/api/documents/${encodeURIComponent(documentId)}`);
  return normalizeDetail(await res.json());
}

export async function uploadDocument(file: File): Promise<DocumentDetail> {
  const form = new FormData();
  form.append("file", file);
  const res = await request("/api/documents", { method: "POST", body: form });
  return normalizeDetail(await res.json());
}

export async function deleteDocument(documentId: string): Promise<void> {
  await request(`/api/documents/${documentId}`, { method: "DELETE" });
}

export type ParseResult = {
  document_id: string;
  page_count: number;
  structure_confidence: string;
  has_native_bookmarks: boolean;
  warnings: string[];
  nodes: { node_id: string; title: string; source: string; level: number }[];
  parser_backend?: string | null;
  parser_model?: string | null;
  parser_version?: string | null;
  extraction_duration_ms?: number | null;
  pages_with_text?: number | null;
  empty_pages?: number | null;
  ocr_status?: string | null;
};

export async function parseDocument(documentId: string): Promise<ParseResult> {
  const res = await request(`/api/documents/${documentId}/parse`, { method: "POST" });
  return res.json();
}

// ---- pipeline actions (POST only; none of these call GET dense-index, which constructs the
// embedding backend on the server)

export async function chunkDocument(documentId: string, opts: ChunkOptions = {}): Promise<ChunkSummary> {
  const res = await request(chunkUrl(documentId, opts), { method: "POST" });
  return normalizeChunkSummary(await res.json());
}

export async function buildBm25Index(documentId: string, force = false): Promise<IndexBuildSummary> {
  const res = await request(bm25IndexUrl(documentId, force), { method: "POST" });
  return normalizeIndexBuild(await res.json());
}

export async function buildDenseIndex(documentId: string, force = false): Promise<DenseBuildSummary> {
  const res = await request(denseIndexUrl(documentId, force), { method: "POST" });
  return normalizeDenseBuild(await res.json());
}
