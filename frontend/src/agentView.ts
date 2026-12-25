// Pure view-model logic for agentic QA. No React, no I/O (testable with `node --test`).
//
// Honesty rules (docs/audit/PHASE_C_AGENTIC_QA_AUDIT.md):
//  - the agent is a bounded, deterministic orchestrator, not a multi-agent system and not LLM-planned.
//  - "verification" is lexical overlap between a claim and the evidence it cites. It is NOT entailment,
//    and it does not check that the evidence answers the question. The word "verified" is never used
//    without that qualifier.
//  - the timeline is retrospective: the endpoint is one blocking request, so nothing is live and nothing
//    can be cancelled on the server.
//  - only retrieval actions are recorded as actions. Generation and verification are separate stages.
//  - unknown statuses, outcomes and stopping reasons are shown verbatim, never mapped to a guess.

import {
  type AgentAction,
  type AgentAnswer,
  type AgentConfig,
  type AgentIteration,
  type AgentMode,
  type AgentSufficiency,
  type AgentTrace,
  type AgentVerification,
  type QaAnswer,
} from "./api.ts";
import { sanitizeMessage, buildAnswerView, qaBackendBadges, QA_MAX_QUESTION_CHARS, type Badge, type EvidenceView, type ClaimView } from "./qaView.ts";
import { formatDuration } from "./searchView.ts";

export const AGENT_MODE_OPTIONS: { mode: AgentMode; label: string; hint: string }[] = [
  { mode: "hybrid", label: "Hybrid (default)", hint: "BM25 + dense fused with Reciprocal Rank Fusion. Needs BM25 + dense indexes." },
  { mode: "rerank", label: "Rerank", hint: "Hybrid candidates re-ordered by a cross-encoder. Slower; needs BM25 + dense indexes." },
];

export const AGENT_BLOCKING_NOTICE =
  "This runs as one blocking request. There is no live progress: the execution timeline appears only after it finishes. " +
  "Cancel only abandons the response in this page; the server keeps running the request.";

export const AGENT_VERIFICATION_CAVEAT =
  "Verification here is lexical overlap: it checks that enough words of each claim appear in the evidence the claim cites. " +
  "It is not semantic entailment and it does not check that the evidence answers your question. Read the cited sources.";

export const AGENT_SUFFICIENCY_CAVEAT = "Sufficiency is lexical coverage of the sub-question in the retrieved text. Retrieval scores are ignored.";

export const AGENT_NO_TRACE_NOTICE =
  "The persisted trace could not be loaded, so the per-iteration timeline is not available. Only the totals from the response are shown.";

export function validateAgentQuestion(q: string): string | null {
  const t = q.trim();
  if (!t) return "Enter a question.";
  if (t.length > QA_MAX_QUESTION_CHARS) return `Question is too long (max ${QA_MAX_QUESTION_CHARS} characters).`;
  return null;
}

// ------------------------------------------------------------------ configuration / pre-flight

/** The server-configured iteration ceiling, or null when it is not known (then no value is sent). */
export function iterationLimit(c: Pick<AgentConfig, "max_iterations"> | null): number | null {
  const n = c?.max_iterations;
  return typeof n === "number" && Number.isInteger(n) && n >= 1 ? n : null;
}

/** Keeps a chosen value inside 1..server maximum. Returns undefined (send nothing) when the limit is unknown. */
export function clampIterations(value: number, c: Pick<AgentConfig, "max_iterations"> | null): number | undefined {
  const max = iterationLimit(c);
  if (max === null || !Number.isFinite(value)) return undefined;
  return Math.min(max, Math.max(1, Math.trunc(value)));
}

export type ConfigInput = { status: "loading" | "error" | "ready"; data: AgentConfig | null; error: string | null };

export function describeAgentPreflight(m: ConfigInput): Badge {
  if (m.status === "error")
    return {
      text: `Agentic configuration is unknown: ${sanitizeMessage(m.error ?? "request failed", 160)}. The iteration limit cannot be shown, so the server default is used.`,
      tone: "warn",
    };
  if (m.data === null) return { text: "Checking agentic configuration…", tone: "muted" };
  if (m.data.enabled === false) return { text: "The agent is disabled by configuration (AGENT_ENABLED=false). Requests will be refused.", tone: "danger" };
  return { text: "Agent enabled. Bounded, deterministic orchestration; sub-questions and next steps are chosen by rules, not by a model.", tone: "info" };
}

/** Limits the server enforces, as plain lines. Only values the server reported are listed. */
export function configLines(c: AgentConfig): string[] {
  const out: string[] = [];
  const add = (label: string, v: number | null, unit = "") => {
    if (v !== null) out.push(`${label}: ${v}${unit}`);
  };
  add("max iterations", c.max_iterations);
  add("max sub-questions", c.max_subquestions);
  add("max retrieval actions", c.max_retrieval_actions);
  add("max evidence records", c.max_evidence_records);
  add("max generation calls", c.max_generation_calls);
  add("timeout", c.timeout_seconds, " s (checked between steps only)");
  if (c.verifier_backend) out.push(`verifier: ${c.verifier_backend} (lexical overlap${c.min_claim_overlap !== null ? `, min overlap ${c.min_claim_overlap}` : ""})`);
  return out;
}

/** Capability flags the server reports, shown as reported (e.g. web_search=false). */
export function capabilityLines(c: AgentConfig): string[] {
  return Object.entries(c.capabilities).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v ? "yes" : "no"}`);
}

// ------------------------------------------------------------------ final status

export type AgentKind =
  | "answered"
  | "partial"
  | "insufficient"
  | "conflicting"
  | "verification_failed"
  | "limit"
  | "generation_error"
  | "unrecognised";
export type AgentHeadline = { kind: AgentKind; title: string; detail: string; tone: Badge["tone"] };

const STOPPING_GLOSS: Record<string, string> = {
  all_claims_verified: "every returned claim passed the lexical-overlap check",
  conflicting_evidence: "the sources disagree",
  verification_failed: "the verifier itself failed, so claims could not be checked",
  no_useful_retrieval_action: "no further useful retrieval step was available",
  max_iterations_reached: "the iteration limit was reached",
  execution_timeout: "the time limit was reached (it is checked between steps)",
  retrieval_budget_exhausted: "the retrieval-action budget was used up",
  evidence_budget_exhausted: "the evidence-record budget was used up",
  generation_budget_exhausted: "the generation-call budget was used up",
};

/** Plain-language gloss for known stopping reasons; null for anything else (the raw value is always shown). */
export function stoppingGloss(reason: string): string | null {
  if (STOPPING_GLOSS[reason]) return STOPPING_GLOSS[reason];
  if (reason.startsWith("model_failure:")) return "the language model failed to produce a usable answer";
  if (reason.startsWith("critical_failure:")) return "a critical failure stopped the run";
  return null;
}

export function stoppingText(reason: string): string {
  if (!reason) return "stopping reason not reported";
  const g = stoppingGloss(reason);
  return g ? `${reason} (${g})` : reason;
}

export function agentHeadline(a: Pick<AgentAnswer, "status" | "stopping_reason" | "model">): AgentHeadline {
  switch (a.status) {
    case "answered":
      return {
        kind: "answered",
        title: "Answered",
        detail: "Every returned claim passed the lexical-overlap check against the evidence it cites. This is not a check that the answer is correct.",
        tone: "info",
      };
    case "partially_answered":
      return {
        kind: "partial",
        title: "Partially answered",
        detail: "Only part of the question is covered by evidence the checks accepted. Read the unresolved parts and the sufficiency notes.",
        tone: "warn",
      };
    case "insufficient_evidence":
      return {
        kind: "insufficient",
        title: "Insufficient evidence",
        detail:
          a.model.llm_invoked === false
            ? "No usable evidence was found, so the model was not invoked and no answer was produced."
            : "No answer survived the checks: the model abstained, or none of its claims passed. This is not a model failure.",
        tone: "warn",
      };
    case "conflicting_evidence":
      return { kind: "conflicting", title: "Conflicting evidence", detail: "The retrieved sources disagree. Compare the cited evidence yourself.", tone: "warn" };
    case "verification_failed":
      return {
        kind: "verification_failed",
        title: "Verification failed",
        detail: "The verifier raised errors, so claims could not be checked and none are shown. This is a verifier fault, not a finding about the evidence.",
        tone: "danger",
      };
    case "execution_limit_reached":
      return {
        kind: "limit",
        title: "Execution limit reached",
        detail: `A configured limit stopped the run before an answer was produced: ${stoppingText(a.stopping_reason)}.`,
        tone: "warn",
      };
    case "generation_error":
      return {
        kind: "generation_error",
        title: "Answer generation failed",
        detail: `Retrieval ran, but the model did not return a usable answer (${stoppingText(a.stopping_reason)}). This is a model failure, not insufficient evidence and not an HTTP error.`,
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

/** Statuses whose `answer` text is an answer. For the rest it is a backend message, labelled as such. */
export function answerIsAnswer(status: string): boolean {
  return status === "answered" || status === "partially_answered" || status === "conflicting_evidence";
}

// ------------------------------------------------------------------ errors

/**
 * Backend failures (409/403/503/5xx...) abort the run before anything is persisted, so they have no
 * execution_id and no trace. This is the note shown beside the error.
 */
export const AGENT_ERROR_NOTE = "A failed request leaves no execution record, so there is no trace to show.";

// ------------------------------------------------------------------ claims, removed claims, evidence

export type RemovedClaim = { claim_id: string; claim_text: string; outcome: string; explanation: string; method: string; error: string | null };

export type AgentView = {
  headline: AgentHeadline;
  answerText: string;
  answerLabel: string;
  isAnswer: boolean;
  claims: ClaimView[];
  removedClaims: RemovedClaim[];
  cited: EvidenceView[];
  citedWithoutRecord: string[];
  uncited: EvidenceView[];
  warnings: string[];
  badges: Badge[];
  summary: string[];
  subquestions: AgentAnswer["subquestions"];
};

/** Shape adapter so claims/citations/evidence reuse the grounded-QA view logic (cited vs retrieved-not-cited). */
function asQaAnswer(a: AgentAnswer): QaAnswer {
  return {
    question: a.question,
    answer: a.answer,
    status: a.status,
    claims: a.claims,
    citations: a.citations,
    evidence_ids: a.evidence_ids,
    evidence: a.evidence,
    retrieval_mode: null,
    generation_backend: null,
    generation_model: null,
    durations_ms: { retrieval: null, evidence: null, generation: null, validation: null, total: a.total_duration_ms },
    warnings: [],
    llm_invoked: a.model.llm_invoked,
    error_code: null,
    backends: a.backends,
  };
}

/** Claims the model produced that the check removed: last-pass verification records without a surviving claim. */
export function removedClaims(a: Pick<AgentAnswer, "claims" | "verification_summaries">): RemovedClaim[] {
  const kept = new Set(a.claims.map((c) => c.claim_id));
  return a.verification_summaries
    .filter((v) => !kept.has(v.claim_id))
    .map((v) => ({
      claim_id: v.claim_id,
      claim_text: v.claim_text,
      outcome: v.outcome,
      explanation: sanitizeMessage(v.explanation, 240),
      method: v.verifier_method,
      error: v.error ? sanitizeMessage(v.error, 160) : null,
    }));
}

export function agentBackendBadges(a: AgentAnswer): Badge[] {
  const out = qaBackendBadges({ backends: a.backends, llm_invoked: a.model.llm_invoked });
  if (a.model.llm_invoked === true && a.model.generation_calls === 0)
    out.push({ text: "LLM: attempted, but no generation call completed", tone: "warn" });
  else if (a.model.generation_calls !== null && a.model.generation_calls > 0)
    out.push({ text: `LLM: ${a.model.generation_calls} generation call${a.model.generation_calls === 1 ? "" : "s"}`, tone: "muted" });
  // The verifier is a deterministic function, not a model backend.
  out.push({ text: `Verifier: ${a.model.verifier ?? "not reported"} (lexical overlap; not a model)`, tone: "muted" });
  return out;
}

export function buildAgentView(a: AgentAnswer, names: Map<string, string>): AgentView {
  const base = buildAnswerView(asQaAnswer(a), names);
  const isAnswer = answerIsAnswer(a.status);
  const summary: string[] = [];
  if (a.total_duration_ms !== null) summary.push(`total ${formatDuration(a.total_duration_ms)}`);
  if (a.iteration_count !== null) summary.push(`${a.iteration_count} iteration${a.iteration_count === 1 ? "" : "s"}`);
  if (a.max_iterations !== null) summary.push(`limit ${a.max_iterations}`);
  if (a.retrieval_action_count !== null) summary.push(`${a.retrieval_action_count} retrieval action${a.retrieval_action_count === 1 ? "" : "s"}`);
  if (a.complexity) summary.push(`question type: ${a.complexity}`);
  return {
    headline: agentHeadline(a),
    answerText: a.answer.trim() ? a.answer : "(the backend returned no answer text)",
    answerLabel: isAnswer ? "Answer" : "Backend message (not an answer)",
    isAnswer,
    claims: base.claims,
    removedClaims: removedClaims(a),
    cited: base.cited,
    citedWithoutRecord: base.citedWithoutRecord,
    uncited: base.uncited,
    warnings: a.warnings.map((w) => sanitizeMessage(w)),
    badges: agentBackendBadges(a),
    summary,
    subquestions: a.subquestions,
  };
}

// ------------------------------------------------------------------ timeline (retrospective)

export const ACTION_LABEL: Record<string, string> = {
  initial_retrieve: "Initial retrieval",
  retrieve_subquestion: "Retrieval for a sub-question",
  expand_candidates: "Expanded candidate search",
  seek_contradiction: "Search for contradicting evidence",
};

export const LEVEL_TEXT: Record<string, string> = {
  sufficient: "sufficient",
  partially_sufficient: "partially sufficient",
  insufficient: "insufficient",
  conflicting: "conflicting",
};

export const OUTCOME_TEXT: Record<string, string> = {
  supported: "overlap check passed",
  partially_supported: "partial overlap",
  unsupported: "overlap too low",
  contradicted: "contradicted",
  unverifiable: "could not be checked",
};

/** Retrieval outcomes other than "ok" mean the action was refused or failed before retrieval ran. */
export function actionRan(a: Pick<AgentAction, "outcome">): boolean {
  return a.outcome === "ok";
}

export function actionLine(a: AgentAction, sub: Map<string, string>): string[] {
  const parts: string[] = [];
  if (actionRan(a)) {
    parts.push(`${a.result_count} result${a.result_count === 1 ? "" : "s"}`);
    parts.push(`${a.evidence_ids.length} newly acquired`);
  } else parts.push(`not run: ${a.outcome}`);
  if (a.retrieval_mode) parts.push(a.retrieval_mode);
  if (a.duration_ms !== null) parts.push(formatDuration(a.duration_ms));
  if (a.target_subquestion_id) parts.push(`for ${sub.get(a.target_subquestion_id) ?? a.target_subquestion_id}`);
  return parts;
}

export type TimelineIteration = {
  number: number;
  actions: { action: AgentAction; label: string; facts: string[] }[];
  sufficiency: { s: AgentSufficiency; subquestion: string; level: string }[];
  verifications: { v: AgentVerification; outcome: string }[];
  notes: string[];
};

export type Timeline = {
  iterations: TimelineIteration[];
  /** Retrieval actions recorded by the backend. Generation and verification are not actions. */
  executedActions: number;
  refusedActions: number;
};

export function buildTimeline(trace: AgentTrace, subquestions: AgentAnswer["subquestions"]): Timeline {
  const sub = new Map(subquestions.map((s) => [s.subquestion_id, s.text]));
  const iterations = trace.iterations.map((it: AgentIteration, i: number): TimelineIteration => ({
    number: it.iteration ?? i + 1,
    actions: it.actions.map((a) => ({ action: a, label: ACTION_LABEL[a.action_type] ?? a.action_type, facts: actionLine(a, sub) })),
    sufficiency: it.sufficiency.map((s) => ({
      s,
      subquestion: s.subquestion_id ? (sub.get(s.subquestion_id) ?? s.subquestion_id) : "overall",
      level: LEVEL_TEXT[s.level] ?? s.level,
    })),
    verifications: it.verifications.map((v) => ({ v, outcome: OUTCOME_TEXT[v.outcome] ?? v.outcome })),
    notes: it.notes.map((n) => sanitizeMessage(n, 200)),
  }));
  const all = trace.iterations.flatMap((i) => i.actions);
  return { iterations, executedActions: all.filter(actionRan).length, refusedActions: all.filter((a) => !actionRan(a)).length };
}

/**
 * Generation and verification stage facts. They are shown apart from the retrieval timeline because
 * they are not recorded as actions; timings are those of the LAST pass only.
 */
export function stageLines(a: AgentAnswer): string[] {
  const t = a.stage_timings_ms;
  const out: string[] = [];
  if (t.decomposition_ms !== undefined) out.push(`question analysis ${formatDuration(t.decomposition_ms)}`);
  if (t.generation_ms !== undefined) out.push(`answer generation, last pass ${formatDuration(t.generation_ms)}`);
  if (t.verification_ms !== undefined) out.push(`overlap check, last pass ${formatDuration(t.verification_ms)}`);
  return out;
}
