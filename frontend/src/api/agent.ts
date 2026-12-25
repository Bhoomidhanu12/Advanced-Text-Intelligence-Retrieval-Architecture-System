// Agentic QA and traces.
import { ApiError, request } from "./http.ts";
import { isObject, num, str, strings } from "./normalize.ts";
import { type QaCitation, type QaClaim, type QaEvidence, bool, normalizeQaCitation, normalizeQaClaim, normalizeQaEvidence } from "./qa.ts";
import { type BackendInfo } from "./types.ts";

// ---------------------------------------------------------------- agentic QA (POST /api/qa/agentic)
// Contracts mirror backend/app/models/agent.py (see docs/audit/PHASE_C_AGENTIC_QA_AUDIT.md).
// The endpoint is one synchronous request: there is no progress stream, no cancel and no job id.
// Statuses, outcomes and stopping reasons are open strings; unknown values are kept verbatim.

export type AgentMode = "hybrid" | "rerank";
export const AGENT_DEFAULT_MODE: AgentMode = "hybrid";
export const AGENT_URL = "/api/qa/agentic";
export const AGENT_CONFIG_URL = "/api/qa/agentic/config";

export type AgentParams = {
  query: string;
  mode?: AgentMode;
  documentIds?: string[];
  maxIterations?: number;
};

export type AgentSubquestion = { subquestion_id: string; text: string; purpose: string; dependency_ids: string[]; status: string };

export type AgentAction = {
  action_id: string;
  iteration: number | null;
  action_type: string;
  input_query: string;
  target_subquestion_id: string | null;
  retrieval_mode: string;
  result_count: number;
  /** evidence newly acquired by this action only */
  evidence_ids: string[];
  reason: string;
  duration_ms: number | null;
  outcome: string;
  warnings: string[];
};

export type AgentSufficiency = {
  subquestion_id: string | null;
  level: string;
  explanation: string;
  missing_aspects: string[];
  evidence_ids: string[];
};

export type AgentVerification = {
  claim_id: string;
  claim_text: string;
  outcome: string;
  explanation: string;
  verifier_method: string;
  evidence_ids_examined: string[];
  attempts: number | null;
  error: string | null;
  warnings: string[];
};

export type AgentIteration = {
  iteration: number | null;
  actions: AgentAction[];
  sufficiency: AgentSufficiency[];
  verifications: AgentVerification[];
  notes: string[];
};

export type AgentModelMeta = {
  llm_invoked: boolean | null;
  generation_calls: number | null;
  verifier: string | null;
};

export type AgentAnswer = {
  execution_id: string;
  question: string;
  answer: string;
  status: string;
  stopping_reason: string;
  subquestions: AgentSubquestion[];
  claims: QaClaim[];
  citations: QaCitation[];
  verification_summaries: AgentVerification[];
  evidence_ids: string[];
  evidence: QaEvidence[];
  iteration_count: number | null;
  retrieval_action_count: number | null;
  total_duration_ms: number | null;
  warnings: string[];
  complexity: string | null;
  max_iterations: number | null;
  stage_timings_ms: Record<string, number>;
  model: AgentModelMeta;
  backends: BackendInfo[];
};

export type AgentTrace = {
  execution_id: string;
  complexity: string | null;
  original_question: string;
  subquestions: AgentSubquestion[];
  warnings: string[];
  iterations: AgentIteration[];
  retrieval_actions: AgentAction[];
  stopping_reason: string;
  final_status: string;
};

export type AgentConfig = {
  enabled: boolean | null;
  max_iterations: number | null;
  max_subquestions: number | null;
  max_retrieval_actions: number | null;
  max_evidence_records: number | null;
  max_generation_calls: number | null;
  timeout_seconds: number | null;
  verifier_backend: string | null;
  min_claim_overlap: number | null;
  default_retrieval_mode: string | null;
  llm_backend: string | null;
  llm_model_id: string | null;
  capabilities: Record<string, boolean>;
};

/** Pure: request body. `retrieval_mode` is always sent explicitly (the agentic default is hybrid, unlike grounded QA). */
export function buildAgentBody(p: AgentParams): Record<string, unknown> {
  const body: Record<string, unknown> = { query: p.query.trim(), retrieval_mode: p.mode ?? AGENT_DEFAULT_MODE };
  if (p.documentIds && p.documentIds.length > 0) body.document_ids = p.documentIds;
  if (typeof p.maxIterations === "number") body.max_iterations = p.maxIterations;
  return body;
}

function normalizeAgentAction(raw: unknown): AgentAction | null {
  if (!isObject(raw)) return null;
  return {
    action_id: str(raw.action_id) ?? "",
    iteration: num(raw.iteration),
    action_type: str(raw.action_type) ?? "unknown",
    input_query: str(raw.input_query) ?? "",
    target_subquestion_id: str(raw.target_subquestion_id),
    retrieval_mode: str(raw.retrieval_mode) ?? "",
    result_count: num(raw.result_count) ?? 0,
    evidence_ids: strings(raw.evidence_ids),
    reason: str(raw.reason) ?? "",
    duration_ms: num(raw.duration_ms),
    outcome: str(raw.outcome) ?? "unknown",
    warnings: strings(raw.warnings),
  };
}

function normalizeAgentSufficiency(raw: unknown): AgentSufficiency | null {
  if (!isObject(raw)) return null;
  return {
    subquestion_id: str(raw.subquestion_id),
    level: str(raw.level) ?? "unknown",
    explanation: str(raw.explanation) ?? "",
    missing_aspects: strings(raw.missing_aspects),
    evidence_ids: strings(raw.evidence_ids),
  };
}

export function normalizeAgentVerification(raw: unknown): AgentVerification | null {
  if (!isObject(raw) || typeof raw.claim_id !== "string") return null;
  return {
    claim_id: raw.claim_id,
    claim_text: str(raw.claim_text) ?? "",
    outcome: str(raw.outcome) ?? "unknown",
    explanation: str(raw.explanation) ?? "",
    verifier_method: str(raw.verifier_method) ?? "unknown",
    evidence_ids_examined: strings(raw.evidence_ids_examined),
    attempts: num(raw.attempts),
    error: str(raw.error),
    warnings: strings(raw.warnings),
  };
}

function list<T>(raw: unknown, f: (x: unknown) => T | null): T[] {
  return (Array.isArray(raw) ? raw : []).map(f).filter((x): x is T => x !== null);
}

function normalizeAgentIteration(raw: unknown): AgentIteration | null {
  if (!isObject(raw)) return null;
  return {
    iteration: num(raw.iteration),
    actions: list(raw.actions, normalizeAgentAction),
    sufficiency: list(raw.sufficiency, normalizeAgentSufficiency),
    verifications: list(raw.verifications, normalizeAgentVerification),
    notes: strings(raw.notes),
  };
}

function normalizeSubquestion(raw: unknown): AgentSubquestion | null {
  if (!isObject(raw) || typeof raw.subquestion_id !== "string") return null;
  return {
    subquestion_id: raw.subquestion_id,
    text: str(raw.text) ?? "",
    purpose: str(raw.purpose) ?? "",
    dependency_ids: strings(raw.dependency_ids),
    status: str(raw.status) ?? "unknown",
  };
}

/** Throws when the body is not recognisably an agentic answer (never fabricates a status). */
export function normalizeAgentAnswer(raw: unknown): AgentAnswer {
  if (!isObject(raw) || typeof raw.status !== "string" || typeof raw.answer !== "string" || typeof raw.execution_id !== "string") {
    throw new ApiError("Unexpected response from the agentic QA endpoint (missing status/answer/execution_id).", 200, "invalid_response", null);
  }
  const meta = isObject(raw.metadata) ? raw.metadata : {};
  const mm = isObject(meta.model_metadata) ? meta.model_metadata : {};
  const timings: Record<string, number> = {};
  if (isObject(meta.stage_timings_ms)) for (const [k, v] of Object.entries(meta.stage_timings_ms)) if (num(v) !== null) timings[k] = v as number;
  return {
    execution_id: raw.execution_id,
    question: str(raw.question) ?? "",
    answer: raw.answer,
    status: raw.status,
    stopping_reason: str(raw.stopping_reason) ?? "",
    subquestions: list(raw.subquestions, normalizeSubquestion),
    claims: list(raw.claims, normalizeQaClaim),
    citations: list(raw.citations, normalizeQaCitation),
    verification_summaries: list(raw.verification_summaries, normalizeAgentVerification),
    evidence_ids: strings(raw.evidence_ids),
    evidence: list(raw.evidence, normalizeQaEvidence),
    iteration_count: num(raw.iteration_count),
    retrieval_action_count: num(raw.retrieval_action_count),
    total_duration_ms: num(raw.total_duration_ms),
    warnings: strings(raw.warnings),
    complexity: str(meta.complexity),
    max_iterations: num(meta.max_iterations),
    stage_timings_ms: timings,
    model: { llm_invoked: bool(mm.llm_invoked), generation_calls: num(mm.generation_calls), verifier: str(mm.verifier) },
    backends: (Array.isArray(raw.backends) ? raw.backends.filter(isObject) : []) as unknown as BackendInfo[],
  };
}

export function normalizeAgentTrace(raw: unknown): AgentTrace {
  if (!isObject(raw) || typeof raw.execution_id !== "string") {
    throw new ApiError("Unexpected trace response.", 200, "invalid_response", null);
  }
  return {
    execution_id: raw.execution_id,
    complexity: str(raw.complexity),
    original_question: str(raw.original_question) ?? "",
    subquestions: list(raw.subquestions, normalizeSubquestion),
    warnings: strings(raw.warnings),
    iterations: list(raw.iterations, normalizeAgentIteration),
    retrieval_actions: list(raw.retrieval_actions, normalizeAgentAction),
    stopping_reason: str(raw.stopping_reason) ?? "",
    final_status: str(raw.final_status) ?? "unknown",
  };
}

export function normalizeAgentConfig(raw: unknown): AgentConfig {
  const r = (isObject(raw) ? raw : {}) as Record<string, unknown>;
  const caps: Record<string, boolean> = {};
  if (isObject(r.capabilities)) for (const [k, v] of Object.entries(r.capabilities)) if (typeof v === "boolean") caps[k] = v;
  return {
    enabled: bool(r.enabled),
    max_iterations: num(r.max_iterations),
    max_subquestions: num(r.max_subquestions),
    max_retrieval_actions: num(r.max_retrieval_actions),
    max_evidence_records: num(r.max_evidence_records),
    max_generation_calls: num(r.max_generation_calls),
    timeout_seconds: num(r.timeout_seconds),
    verifier_backend: str(r.verifier_backend),
    min_claim_overlap: num(r.min_claim_overlap),
    default_retrieval_mode: str(r.default_retrieval_mode),
    llm_backend: str(r.llm_backend),
    llm_model_id: str(r.llm_model_id),
    capabilities: caps,
  };
}

/** One blocking request; it resolves only when the whole execution has finished. */
export async function runAgentic(p: AgentParams, signal?: AbortSignal): Promise<AgentAnswer> {
  const res = await request(AGENT_URL, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(buildAgentBody(p)),
    signal,
  });
  return normalizeAgentAnswer(await res.json());
}

export async function getAgenticConfig(): Promise<AgentConfig> {
  const res = await request(AGENT_CONFIG_URL);
  return normalizeAgentConfig(await res.json());
}

export function agentTraceUrl(executionId: string): string {
  return `${AGENT_URL}/${encodeURIComponent(executionId)}`;
}

/** GET the persisted trace (IDs only; no evidence text). */
export async function getAgenticTrace(executionId: string, signal?: AbortSignal): Promise<AgentTrace> {
  const res = await request(agentTraceUrl(executionId), { signal });
  return normalizeAgentTrace(await res.json());
}
