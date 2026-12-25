// Pure presentation logic for document pipeline status (no React, no I/O).
//
// "recorded" = completion is in stored metadata AND the artifact file exists. It does NOT mean the
// artifact is fresh against the current chunks, that models are available, or that search works.

import type { DocumentSummary, PipelineStatus, StageStatus } from "./api.ts";
import type { Tone } from "./backendView.ts";

export const FRESHNESS_NOTE =
  "recorded = completion is in stored metadata and the artifact file exists. " +
  "Index freshness, model availability and search success are not verified.";

export const STAGES = [
  { key: "parse", label: "Parse", unit: "" },
  { key: "chunks", label: "Chunks", unit: "chunks" },
  { key: "bm25", label: "BM25", unit: "chunks indexed" },
  { key: "dense", label: "Dense", unit: "chunks embedded" },
] as const;

export type StageChip = {
  key: string;
  label: string;
  text: string;
  tone: Tone;
  count: string | null;
  title: string;
  note: string | null;
};

export function describeStage(label: string, unit: string, st: StageStatus): StageChip {
  let text: string;
  let tone: Tone;
  switch (st.state) {
    case "recorded":
      text = "recorded";
      tone = "info";
      break;
    case "not_run":
      text = "not run";
      tone = "muted";
      break;
    case "missing_artifact":
      text = "file missing";
      tone = "danger";
      break;
    case "unknown":
      text = st.recorded_status ? `unknown (${st.recorded_status})` : "unknown";
      tone = "warn";
      break;
    default:
      text = `unrecognised: ${String(st.state)}`;
      tone = "warn";
  }
  const count = typeof st.count === "number" ? (unit ? `${st.count} ${unit}` : String(st.count)) : null;
  const checked = st.artifact_checked ? "artifact file checked" : "metadata only";
  return {
    key: label.toLowerCase(),
    label,
    text,
    tone,
    count,
    title: `${label}: ${text}${count ? ` · ${count}` : ""} (${checked}). ${FRESHNESS_NOTE}`,
    note: st.note,
  };
}

export type PipelineView =
  | { available: false; message: string }
  | { available: true; chips: StageChip[]; note: string };

export function describePipeline(doc: Pick<DocumentSummary, "pipeline">): PipelineView {
  const p: PipelineStatus | null | undefined = doc.pipeline;
  if (!p) {
    return { available: false, message: "not reported by this backend version" };
  }
  return {
    available: true,
    chips: STAGES.map((s) => describeStage(s.label, s.unit, p[s.key])),
    note: p.note || FRESHNESS_NOTE,
  };
}

/** Stable signature: changes whenever the list shows the document's pipeline/status changed. */
export function detailSignature(doc: DocumentSummary): string {
  return JSON.stringify([doc.status, doc.page_count, doc.error_message, doc.pipeline ?? null]);
}
