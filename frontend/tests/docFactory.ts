import { normalizeSummary, type DocumentSummary, type StageState } from "../src/api.ts";

export type StageSpec = StageState | [StageState, number | null] | [StageState, number | null, string | null];
export type Stages = Partial<Record<"parse" | "chunks" | "bm25" | "dense", StageSpec>>;

export function makeDoc(id: string, stages: Stages, status = "ready"): DocumentSummary {
  const mk = (s: StageSpec | undefined) => {
    const [state, count, note]: [StageState, number | null, string | null] = Array.isArray(s)
      ? [s[0], s[1], s[2] ?? null]
      : [s ?? "not_run", null, null];
    return {
      state,
      source: state === "not_run" || state === "unknown" ? "metadata" : "metadata+artifact_check",
      recorded_status: state === "not_run" ? null : "x",
      count,
      artifact_checked: state === "recorded" || state === "missing_artifact",
      note,
    };
  };
  return normalizeSummary({
    document_id: id, original_filename: `${id}.pdf`, size_bytes: 1, status, created_at: "", page_count: 1, error_message: null,
    pipeline: { parse: mk(stages.parse), chunks: mk(stages.chunks), bm25: mk(stages.bm25), dense: mk(stages.dense), note: "n" },
  });
}

export function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}
