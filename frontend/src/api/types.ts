// Shared API contract types (mirror backend/app/models).

export type ProcessingStatus = "uploaded" | "validating" | "ready" | "failed" | "deleted";

export type StageState = "not_run" | "recorded" | "missing_artifact" | "unknown";

export type StageStatus = {
  state: StageState;
  source: "metadata" | "metadata+artifact_check";
  recorded_status: string | null;
  count: number | null;
  artifact_checked: boolean;
  note: string | null;
};

export type PipelineStatus = {
  parse: StageStatus;
  chunks: StageStatus;
  bm25: StageStatus;
  dense: StageStatus;
  note: string;
};

export type DocumentSummary = {
  document_id: string;
  original_filename: string;
  size_bytes: number;
  status: ProcessingStatus | string;
  created_at: string;
  page_count: number | null;
  error_message: string | null;
  // additive (null = not recorded)
  parse_status?: string | null;
  structure_confidence?: string | null;
  chunk_status?: string | null;
  chunk_count?: number | null;
  index_status?: string | null;
  indexed_chunk_count?: number | null;
  dense_index_status?: string | null;
  dense_indexed_chunk_count?: number | null;
  // null/absent when the backend predates the pipeline contract
  pipeline?: PipelineStatus | null;
};

// GET /api/documents/{id} (and the upload response): DocumentMetadata + pipeline
export type DocumentDetail = DocumentSummary & {
  content_type?: string;
  sha256?: string;
  updated_at?: string;
  profile?: string;
  error_code?: string | null;
  warnings: string[];
  extra?: Record<string, unknown>;
};

export type BackendKind = "real" | "mock" | "unavailable";
export type BackendComponent = "embedding" | "reranker" | "llm";
export type BackendState = "loaded" | "not_loaded" | "unavailable" | "disabled";

export type BackendInfo = {
  component: BackendComponent;
  kind: BackendKind;
  state: BackendState;
  backend: string;
  configured_backend: string;
  model_id: string;
  configured_model_id: string;
  model_revision: string | null;
  device: string | null;
  model_loaded: boolean;
  identity_source: "instance" | "configuration";
  error_code: string | null;
  error: string | null;
  inference_calls: number;
  inference_failures: number;
  inference_succeeded: boolean | null;
  last_error: string | null;
};

export type BackendReport = {
  backends: BackendInfo[];
  all_real: boolean;
  any_mock: boolean;
  any_unavailable: boolean;
  mode: string;
  note: string;
};

export type HealthStorage = {
  document_metadata_backend?: string;
  vector_store_backend?: string;
  search_vector_backend?: string;
  document_metadata_reachable?: boolean;
  vector_store_reachable?: boolean;
};

export type Health = {
  status: string;
  version: string;
  app: string;
  hardware_profile: string;
  env?: string;
  backend_kinds?: Partial<Record<BackendComponent, BackendKind>>;
  storage?: HealthStorage;
};

// ---- pipeline action responses (narrow views; see normalizers below)

/**
 * Narrow view of POST /documents/{id}/chunks. The backend returns the full ChunkManifest including
 * every chunk's text; this type deliberately has no `chunks` field and the normalizer drops it.
 */
export type ChunkSummary = {
  document_id: string;
  chunk_count: number;
  chunking_strategy: string | null;
  chunking_config_version: string | null;
  max_chars: number | null;
  overlap: number | null;
  warnings: string[];
};

export type IndexBuildSummary = {
  document_id: string;
  indexed: boolean;
  chunk_count: number;
  build_duration_ms: number;
  warnings: string[];
  /** Derived from the backend's "already up to date" warning wording (no dedicated field exists). */
  already_up_to_date: boolean;
};

/** The embedding backend that ran, as reported in the build response. null = not reported. */
export type ReportedEmbeddingBackend = {
  kind: BackendKind | "unknown";
  state: string | null;
  model_id: string | null;
};

export type DenseBuildSummary = IndexBuildSummary & {
  embedding_model_id: string | null;
  embedding_dimension: number | null;
  /** null when the response carries no backend info (the "already up to date" response has none). */
  embedding_backend: ReportedEmbeddingBackend | null;
};

export type ChunkOptions = { force?: boolean; maxChars?: number; overlap?: number };

export type ApiErrorBody = {
  error?: {
    code?: string;
    message?: string;
    details?: { request_id?: string; errors?: { loc: (string | number)[]; msg: string; type: string }[] };
  };
  detail?: unknown; // legacy FastAPI shape (pre-5f5ec46 backends)
};

// ---------------------------------------------------------------- errors
