// Pure presentation of an action result. Only fields the backend actually returned are shown;
// nothing is inferred (e.g. a cached chunk call is indistinguishable from a fresh one by body).

import type { ActionResult } from "./actionRunner.ts";

export type ResultView = {
  headline: string;
  details: string[];
  warnings: string[];
  /** prominent notice; "mock" is rendered loudly */
  banner: { tone: "warn" | "info"; text: string } | null;
};

function ms(v: number): string {
  return `${Math.round(v)} ms`;
}

function backendLine(r: Extract<ActionResult, { kind: "dense" }>["summary"]): { line: string; banner: ResultView["banner"] } {
  const b = r.embedding_backend;
  if (!b) {
    return {
      line: r.already_up_to_date
        ? "Embedding backend: not reported (the index was already up to date, so nothing was rebuilt)."
        : "Embedding backend: not reported in this response.",
      banner: null,
    };
  }
  switch (b.kind) {
    case "mock":
      return {
        line: `Embedding backend: MOCK${b.model_id ? ` (${b.model_id})` : ""}`,
        banner: { tone: "warn", text: "MOCK vectors: this dense index has no semantics and is not model output. Dense and hybrid results built on it are not meaningful retrieval." },
      };
    case "real":
      return { line: `Embedding backend: real${b.model_id ? ` (${b.model_id})` : ""}${b.state ? `, state ${b.state}` : ""}`, banner: null };
    case "unavailable":
      return { line: "Embedding backend: unavailable", banner: null };
    default:
      return { line: "Embedding backend: kind not recognised", banner: null };
  }
}

export function summarizeResult(r: ActionResult): ResultView {
  switch (r.kind) {
    case "chunk": {
      const s = r.summary;
      const details = [
        `Strategy ${s.chunking_strategy ?? "not reported"}` +
          (s.max_chars !== null ? ` · max ${s.max_chars} chars` : "") +
          (s.overlap !== null ? ` · overlap ${s.overlap}` : ""),
      ];
      return {
        headline: `Chunks: ${s.chunk_count}`,
        details,
        warnings: s.warnings,
        banner: null,
      };
    }
    case "bm25": {
      const s = r.summary;
      return {
        headline: s.already_up_to_date
          ? `BM25 index already up to date (${s.chunk_count} chunks); nothing was rebuilt`
          : `BM25 index: ${s.indexed ? "indexed" : "not indexed"} ${s.chunk_count} chunks`,
        details: s.already_up_to_date ? [] : [`Build time ${ms(s.build_duration_ms)}`],
        warnings: s.already_up_to_date ? [] : s.warnings,
        banner: null,
      };
    }
    case "dense": {
      const s = r.summary;
      const be = backendLine(s);
      const details = [be.line];
      if (s.embedding_model_id) details.push(`Model ${s.embedding_model_id}`);
      if (s.embedding_dimension !== null) details.push(`Dimension ${s.embedding_dimension}`);
      if (!s.already_up_to_date) details.push(`Build time ${ms(s.build_duration_ms)}`);
      return {
        headline: s.already_up_to_date
          ? `Dense index already up to date (${s.chunk_count} chunks); nothing was rebuilt`
          : `Dense index: ${s.indexed ? "indexed" : "not indexed"} ${s.chunk_count} chunks`,
        details,
        warnings: s.already_up_to_date ? [] : s.warnings,
        banner: be.banner,
      };
    }
  }
}
