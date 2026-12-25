// Grounded QA, evidence and citations.
import { ApiError, request } from "./http.ts";
import { isObject, num, str, strings } from "./normalize.ts";
import { numArr } from "./search.ts";
import { type BackendInfo } from "./types.ts";

// ---------------------------------------------------------------- grounded QA (POST /api/qa/answer)
// Contracts mirror backend/app/models/{qa,evidence}.py (see docs/audit/PHASE_B_GROUNDED_QA_AUDIT.md).
// There is NO confidence field and NO "partial" status; unknown statuses are preserved as-is.

export type QaMode = "hybrid" | "rerank";
export const QA_DEFAULT_MODE: QaMode = "rerank";
export const QA_ANSWER_URL = "/api/qa/answer";
export const QA_MODEL_URL = "/api/qa/model";

export type QaParams = {
  query: string;
  mode?: QaMode;
  documentIds?: string[];
  evidenceTopK?: number;
};

export type QaEvidence = {
  evidence_id: string;
  document_id: string;
  chunk_id: string;
  section_title: string | null;
  section_path: string | null;
  source_text: string;
  physical_page_indices: number[];
  page_labels: (string | null)[];
  source_start_offset: number | null;
  source_end_offset: number | null;
  validation_status: string;
  stale: boolean;
  warnings: string[];
  retrieval_method: string | null;
  bm25_rank: number | null;
  dense_rank: number | null;
  hybrid_score: number | null;
  rerank_score: number | null;
  rerank_rank: number | null;
  contributing_retrievers: string[];
};

export type QaCitation = {
  citation_id: string;
  evidence_id: string;
  document_id: string;
  chunk_id: string;
  section_title: string | null;
  section_path: string | null;
  physical_page_indices: number[];
  page_labels: (string | null)[];
  source_start_offset: number | null;
  source_end_offset: number | null;
  /** Backend-built label. NOT shown as a page reference: it prints 0-based physical indices. */
  display_label: string | null;
  validation_status: string;
  stale: boolean;
  warnings: string[];
};

export type QaClaim = {
  claim_id: string;
  claim_text: string;
  supporting_evidence_ids: string[];
  citation_ids: string[];
  support_status: string;
  limitation?: string | null;
};

export type QaCoverage = { part: number; text: string; status: string; reason: string | null };

export type QaWithheld = {
  claim_text: string;
  reason: string;
  support_status: string;
  evidence_ids?: string[];
  /** 0-based physical pages of the passages the statement came from. */
  physical_page_indices?: number[];
  document_ids?: string[];
};

export type QaDurations = {
  retrieval: number | null;
  evidence: number | null;
  generation: number | null;
  validation: number | null;
  total: number | null;
};

export type QaAnswer = {
  question: string;
  answer: string;
  /** answered | insufficient_evidence | conflicting_evidence | generation_error (others kept verbatim) */
  status: string;
  claims: QaClaim[];
  citations: QaCitation[];
  evidence_ids: string[];
  evidence: QaEvidence[];
  /** Per requested part, for multi-part questions. */
  coverage?: QaCoverage[];
  /** Statements kept for inspection and left out of the answer. */
  withheld_claims?: QaWithheld[];
  /** How much of each record the model received. Absent on answers saved before it was recorded. */
  prompt_evidence?: { evidence_id: string; chars_sent: number; chars_total: number }[];
  retrieval_mode: string | null;
  generation_backend: string | null;
  generation_model: string | null;
  durations_ms: QaDurations;
  warnings: string[];
  /** metadata.llm_invoked when the backend sent a boolean, else null */
  llm_invoked: boolean | null;
  /** metadata.error_code when present (generation_error responses) */
  error_code: string | null;
  backends: BackendInfo[];
};

export type QaModelStatus = {
  enabled: boolean | null;
  backend: string | null;
  backend_kind: string | null;
  effective_model_id: string | null;
  model_state: string | null;
  loaded: boolean | null;
  backend_error: string | null;
  mock_allowed: boolean | null;
};

/** Pure: request body. `retrieval_mode` is always sent explicitly (default rerank). */
export function buildQaBody(p: QaParams): Record<string, unknown> {
  const body: Record<string, unknown> = { query: p.query.trim(), retrieval_mode: p.mode ?? QA_DEFAULT_MODE };
  if (p.documentIds && p.documentIds.length > 0) body.document_ids = p.documentIds;
  if (typeof p.evidenceTopK === "number") body.evidence_top_k = p.evidenceTopK;
  return body;
}

export function bool(v: unknown): boolean | null {
  return typeof v === "boolean" ? v : null;
}

function labelArr(v: unknown): (string | null)[] {
  return Array.isArray(v) ? v.map((l) => (typeof l === "string" ? l : null)) : [];
}

export function normalizeQaEvidence(raw: unknown): QaEvidence | null {
  if (!isObject(raw) || typeof raw.evidence_id !== "string") return null;
  return {
    evidence_id: raw.evidence_id,
    document_id: str(raw.document_id) ?? "",
    chunk_id: str(raw.chunk_id) ?? "",
    section_title: str(raw.section_title),
    section_path: str(raw.section_path),
    source_text: str(raw.source_text) ?? "",
    physical_page_indices: numArr(raw.physical_page_indices),
    page_labels: labelArr(raw.page_labels),
    source_start_offset: num(raw.source_start_offset),
    source_end_offset: num(raw.source_end_offset),
    validation_status: str(raw.validation_status) ?? "unknown",
    stale: raw.stale === true,
    warnings: strings(raw.warnings),
    retrieval_method: str(raw.retrieval_method),
    bm25_rank: num(raw.bm25_rank),
    dense_rank: num(raw.dense_rank),
    hybrid_score: num(raw.hybrid_score),
    rerank_score: num(raw.rerank_score),
    rerank_rank: num(raw.rerank_rank),
    contributing_retrievers: strings(raw.contributing_retrievers),
  };
}

export function normalizeQaCitation(raw: unknown): QaCitation | null {
  if (!isObject(raw) || typeof raw.citation_id !== "string") return null;
  return {
    citation_id: raw.citation_id,
    evidence_id: str(raw.evidence_id) ?? "",
    document_id: str(raw.document_id) ?? "",
    chunk_id: str(raw.chunk_id) ?? "",
    section_title: str(raw.section_title),
    section_path: str(raw.section_path),
    physical_page_indices: numArr(raw.physical_page_indices),
    page_labels: labelArr(raw.page_labels),
    source_start_offset: num(raw.source_start_offset),
    source_end_offset: num(raw.source_end_offset),
    display_label: str(raw.display_label),
    validation_status: str(raw.validation_status) ?? "unknown",
    stale: raw.stale === true,
    warnings: strings(raw.warnings),
  };
}

export function normalizeQaClaim(raw: unknown): QaClaim | null {
  if (!isObject(raw) || typeof raw.claim_text !== "string") return null;
  return {
    claim_id: str(raw.claim_id) ?? "",
    claim_text: raw.claim_text,
    supporting_evidence_ids: strings(raw.supporting_evidence_ids),
    citation_ids: strings(raw.citation_ids),
    support_status: str(raw.support_status) ?? "unknown",
    limitation: str(raw.limitation),
  };
}

/** Throws when the body is not recognisably a QA answer (never fabricates a status). */
export function normalizeQaAnswer(raw: unknown): QaAnswer {
  if (!isObject(raw) || typeof raw.status !== "string" || typeof raw.answer !== "string") {
    throw new ApiError("Unexpected response from the QA endpoint (missing status/answer).", 200, "invalid_response", null);
  }
  const meta = isObject(raw.metadata) ? raw.metadata : {};
  return {
    question: str(raw.question) ?? "",
    answer: raw.answer,
    status: raw.status,
    claims: (Array.isArray(raw.claims) ? raw.claims : []).map(normalizeQaClaim).filter((c): c is QaClaim => c !== null),
    citations: (Array.isArray(raw.citations) ? raw.citations : []).map(normalizeQaCitation).filter((c): c is QaCitation => c !== null),
    evidence_ids: strings(raw.evidence_ids),
    evidence: (Array.isArray(raw.evidence) ? raw.evidence : []).map(normalizeQaEvidence).filter((e): e is QaEvidence => e !== null),
    coverage: (Array.isArray(raw.coverage) ? raw.coverage : []).filter(isObject).map((c) => ({
      part: num(c.part) ?? 0,
      text: str(c.text) ?? "",
      status: str(c.status) ?? "unknown",
      reason: str(c.reason),
    })),
    withheld_claims: (Array.isArray(raw.withheld_claims) ? raw.withheld_claims : []).filter(isObject).map((w) => ({
      claim_text: str(w.claim_text) ?? "",
      reason: str(w.reason) ?? "",
      support_status: str(w.support_status) ?? "unsupported",
      evidence_ids: strings(w.evidence_ids),
      physical_page_indices: (Array.isArray(w.physical_page_indices) ? w.physical_page_indices : []).filter((p): p is number => typeof p === "number"),
      document_ids: strings(w.document_ids),
    })),
    prompt_evidence: (Array.isArray(raw.prompt_evidence) ? raw.prompt_evidence : []).filter(isObject).map((p) => ({
      evidence_id: str(p.evidence_id) ?? "",
      chars_sent: num(p.chars_sent) ?? 0,
      chars_total: num(p.chars_total) ?? 0,
    })),
    retrieval_mode: str(raw.retrieval_mode),
    generation_backend: str(raw.generation_backend),
    generation_model: str(raw.generation_model),
    durations_ms: {
      retrieval: num(raw.retrieval_duration_ms),
      evidence: num(raw.evidence_duration_ms),
      generation: num(raw.generation_duration_ms),
      validation: num(raw.validation_duration_ms),
      total: num(raw.total_duration_ms),
    },
    warnings: strings(raw.warnings),
    llm_invoked: bool(meta.llm_invoked),
    error_code: str(meta.error_code),
    backends: (Array.isArray(raw.backends) ? raw.backends.filter(isObject) : []) as unknown as BackendInfo[],
  };
}

export function normalizeQaModelStatus(raw: unknown): QaModelStatus {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  return {
    enabled: bool(r.enabled),
    backend: str(r.backend),
    backend_kind: str(r.backend_kind),
    effective_model_id: str(r.effective_model_id),
    model_state: str(r.model_state),
    loaded: bool(r.loaded),
    backend_error: str(r.backend_error),
    mock_allowed: bool(r.mock_allowed),
  };
}

export async function answerQuestion(p: QaParams, signal?: AbortSignal): Promise<QaAnswer> {
  const res = await request(QA_ANSWER_URL, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(buildQaBody(p)),
    signal,
  });
  return normalizeQaAnswer(await res.json());
}

export async function getQaModel(): Promise<QaModelStatus> {
  const res = await request(QA_MODEL_URL);
  return normalizeQaModelStatus(await res.json());
}

export function evidenceUrl(evidenceId: string): string {
  return `/api/evidence/${encodeURIComponent(evidenceId)}`;
}

export function evidenceCitationUrl(evidenceId: string): string {
  return `${evidenceUrl(evidenceId)}/citation`;
}

/** GET /api/evidence/{id}: the stored record (may be stale/invalid; check `stale`/`validation_status`). */
export async function getEvidence(evidenceId: string): Promise<QaEvidence> {
  const res = await request(evidenceUrl(evidenceId));
  const ev = normalizeQaEvidence(await res.json());
  if (!ev) throw new ApiError("Unexpected evidence response.", 200, "invalid_response", null);
  return ev;
}

export async function getEvidenceCitation(evidenceId: string): Promise<QaCitation> {
  const res = await request(evidenceCitationUrl(evidenceId));
  const c = normalizeQaCitation(await res.json());
  if (!c) throw new ApiError("Unexpected citation response.", 200, "invalid_response", null);
  return c;
}
