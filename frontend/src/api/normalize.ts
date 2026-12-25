// Small tolerant readers shared by the response normalizers.
import { type PipelineStatus, type StageState, type StageStatus } from "./types.ts";

export function isObject(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function normalizeStage(raw: unknown): StageStatus {
  if (!isObject(raw) || typeof raw.state !== "string") {
    // never fabricate a completed state for a stage the backend did not report
    return {
      state: "unknown",
      source: "metadata",
      recorded_status: null,
      count: null,
      artifact_checked: false,
      note: "Stage not reported by the backend.",
    };
  }
  return {
    state: raw.state as StageState, // unrecognised values are handled at display time
    source: raw.source === "metadata+artifact_check" ? "metadata+artifact_check" : "metadata",
    recorded_status: typeof raw.recorded_status === "string" ? raw.recorded_status : null,
    count: typeof raw.count === "number" ? raw.count : null,
    artifact_checked: raw.artifact_checked === true,
    note: typeof raw.note === "string" ? raw.note : null,
  };
}

export function normalizePipeline(raw: unknown): PipelineStatus | null {
  if (!isObject(raw)) return null;
  return {
    parse: normalizeStage(raw.parse),
    chunks: normalizeStage(raw.chunks),
    bm25: normalizeStage(raw.bm25),
    dense: normalizeStage(raw.dense),
    note: typeof raw.note === "string" ? raw.note : "",
  };
}

export function strings(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((w): w is string => typeof w === "string") : [];
}

export function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function str(v: unknown): string | null {
  return typeof v === "string" ? v : null;
}
