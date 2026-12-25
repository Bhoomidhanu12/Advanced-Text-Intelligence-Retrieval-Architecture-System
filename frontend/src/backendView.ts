// Pure presentation logic for backend status. No React, no I/O (testable with `node --test`).
//
// Honesty rules (never conflate):
//   real  != loaded      real+not_loaded only means dependencies were found and a model is configured
//   loaded != validated  a loaded model has not been shown to work on anything
//   configured != operational
//   mock  = deterministic test double; its output is not model inference
// BM25 is lexical (rank-bm25), not a model backend, and is not reported by /api/system/backends.

import type { BackendComponent, BackendInfo, BackendReport } from "./api.ts";

export type Tone = "info" | "warn" | "danger" | "muted";

export type BackendRow = {
  key: string;
  label: string;
  /** true when the value comes from the backend report rather than being a fixed description */
  reported: boolean;
  status: string;
  tone: Tone;
  lines: string[];
};

export const COMPONENT_LABELS: Record<BackendComponent, string> = {
  embedding: "Dense retrieval (embeddings)",
  reranker: "Reranker (cross-encoder)",
  llm: "QA generation (LLM)",
};

export const BM25_ROW: BackendRow = {
  key: "bm25",
  label: "BM25 (lexical retrieval)",
  reported: false,
  status: "Lexical, no model",
  tone: "muted",
  lines: ["rank-bm25 index; not a model backend and not reported by /api/system/backends."],
};

function titleFor(component: string): string {
  return (COMPONENT_LABELS as Record<string, string>)[component] ?? `Backend: ${component}`;
}

export function describeBackend(info: BackendInfo): BackendRow {
  const lines: string[] = [];
  let status: string;
  let tone: Tone;

  switch (info.kind) {
    case "mock":
      status = info.state === "disabled" ? "MOCK · disabled" : "MOCK · test double";
      tone = "warn";
      lines.push("Deterministic test data. Output is not model inference.");
      break;
    case "unavailable":
      status = "UNAVAILABLE";
      tone = "danger";
      lines.push(
        info.error_code ? `Cannot run: ${info.error_code}` : "Cannot run: backend is unavailable.",
      );
      if (info.error) lines.push(info.error);
      lines.push("Nothing is substituted; requests that need it will fail.");
      break;
    case "real":
      tone = "info";
      if (info.state === "loaded") {
        status = "Real · model loaded in this process";
      } else if (info.state === "not_loaded") {
        status = "Real (configured) · not loaded yet";
        lines.push("Dependencies were found; the model has not been loaded or run.");
      } else if (info.state === "disabled") {
        status = "Real (configured) · disabled";
        lines.push("Disabled by configuration.");
      } else {
        status = `Real · state unrecognised: ${String(info.state)}`;
        tone = "warn";
      }
      break;
    default:
      status = `Unrecognised kind: ${String(info.kind)}`;
      tone = "warn";
      lines.push("This UI does not recognise this backend kind; treat it as unverified.");
  }

  const idLabel = info.identity_source === "configuration" ? "model (configured)" : "model";
  if (info.model_id) {
    let model = `${idLabel}: ${info.model_id}`;
    if (info.model_revision) model += ` @ ${info.model_revision}`;
    if (info.device) model += ` · device ${info.device}`;
    lines.push(model);
  }

  if (info.kind !== "unavailable") {
    if (info.inference_succeeded === null || info.inference_succeeded === undefined) {
      lines.push("No inference has run in this process yet.");
    } else if (info.inference_succeeded) {
      lines.push(`Last inference succeeded (${info.inference_calls} call(s), ${info.inference_failures} failed).`);
    } else {
      lines.push(
        `Last inference failed${info.last_error ? `: ${info.last_error}` : ""} (${info.inference_failures} failed of ${info.inference_calls}).`,
      );
    }
  }

  return { key: info.component, label: titleFor(info.component), reported: true, status, tone, lines };
}

export type Banner = { tone: Tone; text: string };

export function bannersFor(report: BackendReport): Banner[] {
  const out: Banner[] = [];
  if (report.any_unavailable) {
    out.push({
      tone: "danger",
      text: "One or more AI backends are unavailable. Features that need them will fail; nothing is substituted.",
    });
  }
  if (report.any_mock) {
    out.push({
      tone: "warn",
      text: "Mock backends are in use. Their output is deterministic test data, not model inference.",
    });
  }
  if (report.all_real) {
    out.push({
      tone: "info",
      text: "Real backends are configured. This does not show that models are loaded, validated or working.",
    });
  }
  if (out.length === 0) {
    out.push({ tone: "muted", text: "Backend status is not conclusive." });
  }
  return out;
}

/** BM25 first (static), then the reported model backends in the backend's order. */
export function backendRows(report: BackendReport): BackendRow[] {
  return [BM25_ROW, ...report.backends.map(describeBackend)];
}
