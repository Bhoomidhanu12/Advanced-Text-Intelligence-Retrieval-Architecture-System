// Pure decision logic: which pipeline actions to offer for a document, whether each is enabled,
// what it must confirm, and how it should be described while running. No React, no I/O.
//
// Rules this module encodes (from the chunking/indexing audit):
//   * An ordinary chunk call is a cached no-op when chunks already exist, so it is only offered when
//     chunks are not_run or missing_artifact. Once chunks are recorded the offer is an explicit
//     forced re-chunk (force=true), never a plain "Chunk".
//   * Chunking builds the BM25 index automatically, so a BM25 action is only a repair offer.
//   * Dense indexing needs a usable embedding backend. unavailable and unknown are disabled with a
//     reason; mock is allowed but loudly labelled; real is allowed with a "may be slow" hint.
//   * Re-parse and forced re-chunk reset or invalidate downstream state, so they carry a
//     confirmation whenever downstream stages are recorded.
//   * "recorded" is never treated as fresh; nothing here inspects artifact contents.
//   * Parse, chunk and dense calls can construct (load) the embedding model on the server, so they
//     are flagged long-running when the embedding backend is real or unknown.

import type { BackendReport, DocumentSummary, PipelineStatus, StageStatus } from "./api.ts";

export type EmbeddingKind = "real" | "mock" | "unavailable" | "unknown";

export type EmbeddingAvailability = {
  kind: EmbeddingKind;
  state: string | null;
  errorCode: string | null;
};

/** Derives the embedding backend kind from the /system/backends report. Anything not understood is "unknown". */
export function embeddingAvailability(
  report: Pick<BackendReport, "backends"> | null | undefined,
): EmbeddingAvailability {
  const emb = report?.backends?.find((b) => b?.component === "embedding");
  if (!emb) return { kind: "unknown", state: null, errorCode: null };
  const kind: EmbeddingKind =
    emb.kind === "real" || emb.kind === "mock" || emb.kind === "unavailable" ? emb.kind : "unknown";
  return {
    kind,
    state: typeof emb.state === "string" ? emb.state : null,
    errorCode: typeof emb.error_code === "string" ? emb.error_code : null,
  };
}

export type ActionId =
  | "parse"
  | "reparse"
  | "chunk"
  | "rechunk"
  | "bm25_rebuild"
  | "dense_build"
  | "dense_rebuild";

export type ActionCall =
  | { call: "parse" }
  | { call: "chunk"; force: boolean }
  | { call: "bm25"; force: boolean }
  | { call: "dense"; force: boolean };

export type Confirmation = { title: string; lines: string[]; confirmLabel: string };

/** Deleting a document is irreversible and cascades; the wording states exactly what goes away. */
export function deleteConfirmation(doc: { original_filename: string }): Confirmation {
  return {
    title: "Delete this document?",
    lines: [
      `“${doc.original_filename}” will be permanently removed, together with its parsed structure, chunks, BM25 and dense indexes and stored evidence and citation records.`,
      "Saved agent traces that cite it are kept but marked stale. Answers already on screen will no longer resolve to stored sources.",
      "This cannot be undone.",
    ],
    confirmLabel: "Delete document",
  };
}

export type ActionOffer = {
  id: ActionId;
  label: string;
  action: ActionCall;
  enabled: boolean;
  disabledReason: string | null;
  /** non-null => the UI must obtain confirmation before running */
  confirm: Confirmation | null;
  longRunning: boolean;
  /** shown while the action is in flight */
  busyText: string;
  /** honesty caveat to show next to the action (e.g. mock vectors) */
  warning: string | null;
  hint: string | null;
};

export type ActionPlan = { offers: ActionOffer[]; hint: string | null };

type DocLike = Pick<DocumentSummary, "status" | "pipeline">;

const STAGE_LABEL = { chunks: "Chunks", bm25: "BM25 index", dense: "Dense index" } as const;
type Downstream = keyof typeof STAGE_LABEL;

function withCount(label: string, st: StageStatus): string {
  return typeof st.count === "number" ? `${label} (${st.count})` : label;
}

function activeDownstream(p: PipelineStatus, keys: Downstream[]): Downstream[] {
  return keys.filter((k) => p[k].state !== "not_run");
}

function slowEmbedding(e: EmbeddingAvailability): boolean {
  return e.kind === "real" || e.kind === "unknown";
}

const LONG_NOTE = "the embedding model may be loaded on first use, which can take a while";

function denseGate(e: EmbeddingAvailability): { enabled: boolean; reason: string | null; warning: string | null; hint: string | null } {
  switch (e.kind) {
    case "unavailable":
      return {
        enabled: false,
        reason: `Embedding backend is unavailable${e.errorCode ? ` (${e.errorCode})` : ""}; dense indexing cannot run. BM25 indexing is unaffected.`,
        warning: null,
        hint: null,
      };
    case "unknown":
      return {
        enabled: false,
        reason: "Embedding backend status is unknown (not loaded or not recognised). Retry the Backends panel, then try again.",
        warning: null,
        hint: null,
      };
    case "mock":
      return {
        enabled: true,
        reason: null,
        warning: "Embedding backend is MOCK: this builds a test index with vectors that have no semantics, not model output.",
        hint: null,
      };
    default:
      return {
        enabled: true,
        reason: null,
        warning: null,
        hint:
          e.state === "loaded"
            ? "Embedding backend is real and loaded in this process."
            : "Embedding backend is real (configured, not loaded yet); the first run may take a long time.",
      };
  }
}

export function planActions(doc: DocLike, embedding: EmbeddingAvailability): ActionPlan {
  const p = doc.pipeline;
  if (!p) {
    return { offers: [], hint: "Pipeline status is not reported by this backend version; no actions are offered." };
  }

  const docReason = doc.status === "ready" ? null : `Document status is "${String(doc.status)}"; it must be "ready".`;
  const offers: ActionOffer[] = [];
  let hint: string | null = null;

  const base = (o: Omit<ActionOffer, "enabled" | "disabledReason"> & { enabled?: boolean; disabledReason?: string | null }): ActionOffer => {
    const enabled = docReason === null && (o.enabled ?? true);
    return { ...o, enabled, disabledReason: enabled ? null : (docReason ?? o.disabledReason ?? "Not available.") };
  };

  // ---- parse / re-parse
  if (p.parse.state === "not_run") {
    offers.push(
      base({
        id: "parse", label: "Parse", action: { call: "parse" }, confirm: null,
        longRunning: slowEmbedding(embedding),
        busyText: slowEmbedding(embedding) ? `Parsing… (${LONG_NOTE})` : "Parsing…",
        warning: null, hint: null,
      }),
    );
  } else {
    const down = activeDownstream(p, ["chunks", "bm25", "dense"]);
    const lines = down.length
      ? [
          `Re-parsing resets: ${down.map((k) => withCount(STAGE_LABEL[k], p[k])).join(", ")}.`,
          "Stored evidence and citations for this document become stale.",
          "You will need to chunk (and index) again.",
        ]
      : [];
    offers.push(
      base({
        id: "reparse", label: "Re-parse", action: { call: "parse" },
        confirm: down.length ? { title: "Re-parse this document?", lines, confirmLabel: "Re-parse and reset" } : null,
        longRunning: slowEmbedding(embedding),
        busyText: slowEmbedding(embedding) ? `Re-parsing… (${LONG_NOTE})` : "Re-parsing…",
        warning: null, hint: null,
      }),
    );
  }

  // ---- chunk / re-chunk (needs a recorded parse)
  const parseOk = p.parse.state === "recorded";
  if (!parseOk) {
    hint =
      p.parse.state === "not_run"
        ? "Parse the document to enable chunking."
        : p.parse.state === "missing_artifact"
          ? "The parse result file is missing; re-parse the document."
          : "Parse status is not recognised; re-parse the document.";
  } else if (p.chunks.state === "not_run" || p.chunks.state === "missing_artifact") {
    // An ordinary (non-forced) call does real work here, because there are no cached chunks.
    offers.push(
      base({
        id: "chunk", label: "Chunk", action: { call: "chunk", force: false }, confirm: null,
        longRunning: slowEmbedding(embedding),
        busyText: slowEmbedding(embedding) ? `Chunking… (${LONG_NOTE})` : "Chunking…",
        warning: null,
        hint: p.chunks.state === "missing_artifact" ? "The chunks file is missing; this regenerates it." : null,
      }),
    );
  } else {
    // recorded | unknown: a plain call would return cached chunks (no-op), so only a forced run is offered.
    const down = activeDownstream(p, ["bm25", "dense"]);
    const needsConfirm = down.length > 0 || p.chunks.state === "unknown";
    const lines: string[] = ["Forced re-chunking regenerates the chunks and marks stored evidence for this document stale."];
    if (p.chunks.state === "unknown") lines.push("The recorded chunk status is not recognised; this rebuilds the chunks.");
    if (p.bm25.state !== "not_run") lines.push("The BM25 index is rebuilt automatically.");
    if (p.dense.state !== "not_run") {
      lines.push(
        embedding.kind === "unavailable"
          ? "The embedding backend is unavailable: the dense index cannot be rebuilt and its recorded status will be cleared."
          : embedding.kind === "unknown"
            ? "The dense index is rebuilt only if the embedding backend is available; otherwise its recorded status is cleared."
            : embedding.kind === "mock"
              ? "The dense index is rebuilt automatically with MOCK test vectors, which have no semantic value and are not model output."
              : "The dense index is rebuilt automatically (this can take a while).",
      );
    }
    offers.push(
      base({
        id: "rechunk", label: "Re-chunk (force)", action: { call: "chunk", force: true },
        confirm: needsConfirm ? { title: "Force re-chunk this document?", lines, confirmLabel: "Re-chunk" } : null,
        longRunning: slowEmbedding(embedding),
        busyText: slowEmbedding(embedding) ? `Re-chunking… (${LONG_NOTE})` : "Re-chunking…",
        warning: null, hint: null,
      }),
    );
  }

  // ---- indexing (needs recorded chunks)
  if (p.chunks.state === "recorded") {
    if (p.bm25.state !== "recorded") {
      offers.push(
        base({
          id: "bm25_rebuild", label: "Rebuild BM25 index", action: { call: "bm25", force: true }, confirm: null,
          longRunning: false, busyText: "Building BM25 index…", warning: null,
          hint: "BM25 is normally built automatically when chunking; this repairs a missing or unrecognised index.",
        }),
      );
    }
    const gate = denseGate(embedding);
    const recorded = p.dense.state === "recorded";
    const force = recorded || p.dense.state !== "not_run" || p.dense.note !== null;
    const busy =
      embedding.kind === "mock"
        ? "Building dense index with MOCK vectors…"
        : slowEmbedding(embedding)
          ? `Building dense index… (${LONG_NOTE}; embedding the chunks can also take a while)`
          : "Building dense index…";
    offers.push(
      base({
        id: recorded ? "dense_rebuild" : "dense_build",
        label: recorded ? "Rebuild dense index (force)" : "Build dense index",
        action: { call: "dense", force },
        confirm: null,
        enabled: gate.enabled,
        disabledReason: gate.reason,
        longRunning: slowEmbedding(embedding),
        busyText: busy,
        warning: gate.warning,
        hint: gate.hint,
      }),
    );
  }

  return { offers, hint };
}

/** The Parse / Re-parse offer of a plan (the existing row button maps onto it), or null for legacy documents. */
export function parseOffer(plan: ActionPlan): ActionOffer | null {
  return plan.offers.find((o) => o.action.call === "parse") ?? null;
}
