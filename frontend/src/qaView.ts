// Pure view-model logic for grounded QA. No React, no I/O (testable with `node --test`).
//
// Honesty rules (see docs/audit/PHASE_B_GROUNDED_QA_AUDIT.md):
//  - "supported" means the claim cites stored evidence that exists; it does NOT mean the evidence
//    semantically supports the claim, and nothing here is labelled "verified".
//  - the answer prose is model text and is not checked sentence-by-sentence against the claims.
//  - there is no confidence value and no "partial" status; neither is invented.
//  - cited evidence and retrieved-but-uncited evidence are kept apart.

import {
  ApiError,
  type BackendInfo,
  type DocumentSummary,
  type QaAnswer,
  type QaCitation,
  type QaClaim,
  type QaEvidence,
  type QaMode,
  type QaModelStatus,
} from "./api.ts";
import { formatDuration, pageText, searchableDocuments } from "./searchView.ts";

export const QA_MAX_QUESTION_CHARS = 2000; // backend default llm_max_question_chars

export const QA_MODE_OPTIONS: { mode: QaMode; label: string; hint: string }[] = [
  { mode: "rerank", label: "Rerank (default)", hint: "Hybrid candidates re-ordered by a cross-encoder. Slower; needs BM25 + dense indexes." },
  { mode: "hybrid", label: "Hybrid", hint: "BM25 + dense fused with Reciprocal Rank Fusion. Needs BM25 + dense indexes." },
];

export const STRUCTURAL_CAVEAT =
  "Claims are listed with the stored evidence they cite. The backend only checks that the cited evidence exists and has a stored citation. " +
  "It does not check that the evidence actually supports the claim, and the answer text is not checked sentence by sentence. Read the cited sources.";

export const FIRST_REQUEST_NOTICE =
  "The first question can take much longer than later ones: the language model (and the retrieval models) may need to load.";

export function validateQuestion(q: string): string | null {
  const t = q.trim();
  if (!t) return "Enter a question.";
  if (t.length > QA_MAX_QUESTION_CHARS) return `Question is too long (max ${QA_MAX_QUESTION_CHARS} characters).`;
  return null;
}

/** Both modes need BM25 + dense indexes (a missing index is a 409, not an abstention). */
export function qaEligibleDocuments(docs: DocumentSummary[]): DocumentSummary[] {
  return searchableDocuments(docs, "hybrid");
}

// ------------------------------------------------------------------ errors

/** Removes filesystem paths and stack-trace noise; bounds the length. */
export function sanitizeMessage(text: string, max = 300): string {
  let t = text
    .replace(/[A-Za-z]:\\[^\s"')]+/g, "[path]")
    .replace(/(?:^|[\s("'])\/(?:[\w.\-@]+\/){2,}[\w.\-@]*/g, " [path]")
    .replace(/Traceback \(most recent call last\):[\s\S]*/i, "")
    .trim();
  if (t.length > max) t = `${t.slice(0, max).trimEnd()}…`;
  return t;
}

export type QaFailureKind =
  | "unreachable"
  | "not_ready"
  | "disabled"
  | "model_unavailable"
  | "not_found"
  | "invalid"
  | "bad_response"
  | "server";
export type QaFailure = { kind: QaFailureKind; title: string; message: string; retryable: boolean };

export function classifyQaError(err: unknown): QaFailure {
  const make = (kind: QaFailureKind, title: string, message: string, retryable: boolean): QaFailure => ({
    kind,
    title,
    message: sanitizeMessage(message),
    retryable,
  });
  if (err instanceof ApiError) {
    if (err.status === 0) return make("unreachable", "Backend unavailable", err.message, true);
    if (err.code === "invalid_response") return make("bad_response", "Unexpected response", err.message, true);
    switch (err.status) {
      case 409:
        return make("not_ready", "Documents are not indexed", `${err.message} Build the BM25 and dense indexes in the document pipeline first.`, false);
      case 403:
        return make("disabled", "Disabled by configuration", err.message, false);
      case 503:
        return make("model_unavailable", "Model or backend unavailable", err.message, true);
      case 404:
        return make("not_found", "Not found", err.message, false);
      case 400:
      case 422:
        return make("invalid", "Invalid request", err.message, false);
      default:
        return err.status >= 500
          ? make("server", "Server error", err.message, true)
          : make("invalid", "Request rejected", err.message, false);
    }
  }
  return make("server", "Request failed", err instanceof Error ? err.message : "Request failed", true);
}

// ------------------------------------------------------------------ model / backend indicators

export type Badge = { text: string; tone: "info" | "warn" | "danger" | "muted" };

/** Pre-flight line from GET /api/qa/model. Never claims the model has been validated. */
export function describeQaModel(m: QaModelStatus): Badge {
  if (m.enabled === false) return { text: "QA is disabled by configuration (LLM_ENABLED=false).", tone: "danger" };
  const id = m.effective_model_id ?? "unknown model";
  if (m.backend_kind === "unavailable" || m.model_state === "unavailable")
    return { text: `LLM UNAVAILABLE${m.backend_error ? `: ${sanitizeMessage(m.backend_error)}` : ""}`, tone: "danger" };
  if (m.backend_kind === "mock")
    return { text: `LLM is a MOCK (${id}): deterministic test double, not model inference.`, tone: "warn" };
  if (m.backend_kind === "real")
    return {
      text: m.loaded
        ? `LLM configured as real and loaded: ${id}. Loaded does not mean validated.`
        : `LLM configured as real: ${id} (not loaded yet; the first question loads it).`,
      tone: "info",
    };
  return { text: "LLM backend kind not reported.", tone: "muted" };
}

const COMPONENT_NAME: Record<string, string> = { embedding: "Embeddings", reranker: "Reranker", llm: "LLM" };

export function qaBackendBadges(a: Pick<QaAnswer, "backends" | "llm_invoked">): Badge[] {
  const out: Badge[] = a.backends.map((b: BackendInfo) => {
    const what = COMPONENT_NAME[b.component] ?? b.component;
    if (b.kind === "mock") return { text: `${what}: MOCK (test double, not model inference)`, tone: "warn" as const };
    if (b.kind === "unavailable") return { text: `${what}: UNAVAILABLE`, tone: "danger" as const };
    return { text: `${what}: real · ${b.model_id}${b.device ? ` · ${b.device}` : ""}`, tone: "info" as const };
  });
  const hasLlm = a.backends.some((b) => b.component === "llm");
  if (a.llm_invoked === false) out.push({ text: "LLM: not invoked for this question", tone: "muted" });
  else if (!hasLlm) out.push({ text: "LLM backend not reported by this response", tone: "warn" });
  return out;
}

// ------------------------------------------------------------------ evidence

export type EvidenceHealth = "ok" | "warnings" | "stale" | "invalid" | "unknown";

export function evidenceHealth(e: Pick<QaEvidence, "stale" | "validation_status" | "warnings">): EvidenceHealth {
  if (e.stale || e.validation_status === "stale") return "stale";
  if (e.validation_status === "invalid") return "invalid";
  if (e.validation_status === "valid") return e.warnings.length ? "warnings" : "ok";
  if (e.validation_status === "valid_with_warnings") return "warnings";
  return "unknown";
}

export const HEALTH_TEXT: Record<EvidenceHealth, string> = {
  ok: "valid",
  warnings: "valid with warnings",
  stale: "STALE: the source changed; do not treat as support",
  invalid: "INVALID: failed validation",
  unknown: "validation status not recognised",
};

export function offsetsText(o: { source_start_offset: number | null; source_end_offset: number | null }): string | null {
  if (o.source_start_offset === null || o.source_end_offset === null) return null;
  return `canonical text offsets ${o.source_start_offset}–${o.source_end_offset}`;
}

export type EvidenceView = {
  evidence: QaEvidence;
  documentName: string;
  location: string;
  health: EvidenceHealth;
  offsets: string | null;
  retrieval: string;
};

function locationOf(x: { section_path: string | null; section_title: string | null; physical_page_indices: number[]; page_labels: (string | null)[] }): string {
  const section = x.section_path || x.section_title || "section not reported";
  return `${section} · ${pageText(x)}`;
}

function retrievalLine(e: QaEvidence): string {
  const parts: string[] = [];
  if (e.retrieval_method) parts.push(`method ${e.retrieval_method}`);
  if (e.contributing_retrievers.length) parts.push(`via ${e.contributing_retrievers.join(" + ")}`);
  if (e.rerank_rank !== null) parts.push(`rerank rank ${e.rerank_rank}`);
  if (e.bm25_rank !== null) parts.push(`BM25 rank ${e.bm25_rank}`);
  if (e.dense_rank !== null) parts.push(`dense rank ${e.dense_rank}`);
  return parts.length ? parts.join(" · ") : "retrieval details not reported";
}

export function evidenceView(e: QaEvidence, names: Map<string, string>): EvidenceView {
  return {
    evidence: e,
    documentName: names.get(e.document_id) ?? e.document_id,
    location: locationOf(e),
    health: evidenceHealth(e),
    offsets: offsetsText(e),
    retrieval: retrievalLine(e),
  };
}

export type CitationView = {
  citation: QaCitation;
  documentName: string;
  location: string;
  /** the evidence record included in the response for this citation, if any */
  evidence: QaEvidence | null;
  health: EvidenceHealth;
};

export type ClaimView = {
  claim: QaClaim;
  citations: CitationView[];
  /** citation ids the claim lists that are not in the response's citations[] (not fabricated) */
  unresolvedCitationIds: string[];
};

/** Compare stored evidence text with the stored chunk text. Never guesses when a side is missing. */
export function compareSource(evidenceText: string | null, chunkText: string | null): "identical" | "differs" | "unavailable" {
  if (evidenceText === null || chunkText === null) return "unavailable";
  return evidenceText === chunkText ? "identical" : "differs";
}

// ------------------------------------------------------------------ answer view

export type AnswerKind = "answered" | "insufficient" | "conflicting" | "generation_error" | "unrecognised";
export type AnswerHeadline = { kind: AnswerKind; title: string; detail: string; tone: Badge["tone"] };

const REMOVED_CLAIM = /^(Removed unsupported claim|Removed claim without verified citations)/;

/** Neutral: true when the backend warned that it removed claims. No count or list is derived. */
export function removedClaimsNotice(warnings: string[]): boolean {
  return warnings.some((w) => REMOVED_CLAIM.test(w));
}

export function headlineFor(a: Pick<QaAnswer, "status" | "llm_invoked" | "error_code" | "warnings">): AnswerHeadline {
  switch (a.status) {
    case "answered":
      return {
        kind: "answered",
        title: "Answered",
        detail: "The model produced an answer and at least one claim cites stored evidence. This is not a verification of correctness.",
        tone: "info",
      };
    case "insufficient_evidence":
      return {
        kind: "insufficient",
        title: "Insufficient evidence",
        detail:
          a.llm_invoked === false
            ? "No usable evidence was retrieved, so the model was not invoked and no answer was produced."
            : "No grounded answer was produced: the model abstained, or none of its claims survived the citation checks.",
        tone: "warn",
      };
    case "conflicting_evidence":
      return {
        kind: "conflicting",
        title: "Conflicting evidence",
        detail: "The model reports that the retrieved sources disagree. Compare the cited evidence yourself.",
        tone: "warn",
      };
    case "generation_error":
      return {
        kind: "generation_error",
        title: "Answer generation failed",
        detail: `The retrieval step ran but the model did not return a usable answer${a.error_code ? ` (${a.error_code})` : ""}. This is a model failure, not an HTTP error.`,
        tone: "danger",
      };
    default:
      return {
        kind: "unrecognised",
        title: `Unrecognised status “${a.status}”`,
        detail: "This UI does not know this status, so it makes no claim about the answer.",
        tone: "danger",
      };
  }
}

export type AnswerView = {
  headline: AnswerHeadline;
  /** answer text is shown for answered/conflicting/unrecognised; for the others it is the backend placeholder */
  answerText: string;
  showCaveat: boolean;
  claims: ClaimView[];
  cited: EvidenceView[];
  /** evidence ids referenced by claims/citations but whose record was not in the response */
  citedWithoutRecord: string[];
  uncited: EvidenceView[];
  removedClaims: boolean;
  warnings: string[];
  badges: Badge[];
  timings: string[];
};

export function buildAnswerView(a: QaAnswer, names: Map<string, string>): AnswerView {
  const citationById = new Map(a.citations.map((c) => [c.citation_id, c]));
  const evidenceById = new Map(a.evidence.map((e) => [e.evidence_id, e]));

  // Cited = referenced by a returned claim or citation. `evidence_ids` alone is NOT treated as cited:
  // on generation_error the backend lists every usable evidence id there although nothing was cited.
  const citedIds = new Set<string>();
  for (const c of a.claims) c.supporting_evidence_ids.forEach((id) => citedIds.add(id));
  for (const c of a.citations) if (c.evidence_id) citedIds.add(c.evidence_id);

  const citationView = (c: QaCitation): CitationView => {
    const ev = evidenceById.get(c.evidence_id) ?? null;
    return {
      citation: c,
      documentName: names.get(c.document_id) ?? c.document_id,
      location: locationOf(c),
      evidence: ev,
      health: evidenceHealth({ stale: c.stale, validation_status: c.validation_status, warnings: c.warnings }),
    };
  };

  const claims: ClaimView[] = a.claims.map((claim) => {
    const resolved: CitationView[] = [];
    const unresolved: string[] = [];
    for (const id of claim.citation_ids) {
      const c = citationById.get(id);
      if (c) resolved.push(citationView(c));
      else unresolved.push(id);
    }
    return { claim, citations: resolved, unresolvedCitationIds: unresolved };
  });

  const cited = a.evidence.filter((e) => citedIds.has(e.evidence_id)).map((e) => evidenceView(e, names));
  const uncited = a.evidence.filter((e) => !citedIds.has(e.evidence_id)).map((e) => evidenceView(e, names));
  const citedWithoutRecord = [...citedIds].filter((id) => !evidenceById.has(id));

  const headline = headlineFor(a);
  const removed = removedClaimsNotice(a.warnings);
  const d = a.durations_ms;
  const timings: string[] = [];
  if (d.total !== null) timings.push(`total ${formatDuration(d.total)}`);
  if (d.retrieval !== null) timings.push(`retrieval ${formatDuration(d.retrieval)}`);
  if (d.generation !== null && a.llm_invoked !== false) timings.push(`generation ${formatDuration(d.generation)}`);
  if (d.validation !== null && a.llm_invoked !== false) timings.push(`citation checks ${formatDuration(d.validation)}`);

  return {
    headline,
    answerText: a.answer,
    showCaveat: claims.length > 0,
    claims,
    cited,
    citedWithoutRecord,
    uncited,
    removedClaims: removed,
    warnings: a.warnings.filter((w) => !REMOVED_CLAIM.test(w)).map((w) => sanitizeMessage(w)),
    badges: qaBackendBadges(a),
    timings,
  };
}

// ------------------------------------------------------------------ source-path step errors

/** Text for a failed source-path step. A missing record is detected from the real HTTP status (404). */
export function describeStepError(errorStatus: number | null, message: string): string {
  if (errorStatus === 404)
    return `not found; the record may have been removed or invalidated (${sanitizeMessage(message, 120)})`;
  return sanitizeMessage(message, 160);
}

// ------------------------------------------------------------------ model status (pre-flight)

export type ModelStatusInput = {
  status: "loading" | "error" | "ready";
  data: QaModelStatus | null;
  error: string | null;
};

/**
 * What the pre-flight line says. A failed or pending GET /api/qa/model is reported as "unknown",
 * never as loaded/not loaded (stale data from an earlier success is ignored once a refresh failed).
 */
export function describeModelPreflight(m: ModelStatusInput): Badge {
  if (m.status === "error")
    return {
      text: `QA model status is unknown: ${sanitizeMessage(m.error ?? "request failed", 160)}. You can still ask a question; the answer's own backend report will show what ran.`,
      tone: "warn",
    };
  if (m.data === null) return { text: "Checking QA model status…", tone: "muted" };
  return describeQaModel(m.data);
}

/**
 * The first-request latency notice is independent of the status request. It is hidden only when the
 * backend reported the model loaded, or when the LLM has already run in this session.
 */
export function showFirstRequestNotice(model: Pick<QaModelStatus, "loaded"> | null, llmRanThisSession: boolean): boolean {
  if (llmRanThisSession) return false;
  return model?.loaded !== true;
}
