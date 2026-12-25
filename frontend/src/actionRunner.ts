// Per-document action state and execution. No JSX, no decisions about *which* actions exist
// (that is pipelineActions.ts): this only runs an offer the planner produced and records the outcome.
//
//  * One action at a time per document (synchronous lock); other documents are independent.
//  * Only narrow summaries are kept (ChunkSummary has no chunk text).
//  * Errors are stored per document and never shared with other documents.
//  * After a success, and after most failures, the caller's onChanged() reloads the document list so
//    the server's recorded stages are what the UI shows (a failed later step does not erase earlier ones).

import {
  ApiError,
  buildBm25Index,
  buildDenseIndex,
  chunkDocument,
  type ChunkSummary,
  type DenseBuildSummary,
  type IndexBuildSummary,
} from "./api.ts";
import type { ActionCall, ActionId, ActionOffer } from "./pipelineActions.ts";

export type RunnableCall = Exclude<ActionCall, { call: "parse" }>;
export type RunnableOffer = ActionOffer & { action: RunnableCall };

export function isRunnable(o: ActionOffer): o is RunnableOffer {
  return o.action.call !== "parse";
}

export type ActionResult =
  | { kind: "chunk"; forced: boolean; summary: ChunkSummary }
  | { kind: "bm25"; summary: IndexBuildSummary }
  | { kind: "dense"; summary: DenseBuildSummary };

export type ActionFailure = {
  actionId: ActionId;
  label: string;
  message: string;
  code: string | null;
  status: number | null;
};

export type InFlight = { actionId: ActionId; label: string; busyText: string; longRunning: boolean };

export type DocActionState = {
  inFlight: InFlight | null;
  /** id of the offer whose confirmation dialog is open for this document (at most one) */
  confirming: ActionId | null;
  result: { actionId: ActionId; label: string; result: ActionResult } | null;
  failure: ActionFailure | null;
};

export type ActionApi = {
  chunk(id: string, force: boolean): Promise<ChunkSummary>;
  bm25(id: string, force: boolean): Promise<IndexBuildSummary>;
  dense(id: string, force: boolean): Promise<DenseBuildSummary>;
};

export const defaultApi: ActionApi = {
  chunk: (id, force) => chunkDocument(id, { force }),
  bm25: (id, force) => buildBm25Index(id, force),
  dense: (id, force) => buildDenseIndex(id, force),
};

/** Parse / Re-parse confirmations are opened and closed by App (the existing row button), not by DocumentActions. */
export function isParseConfirmation(id: ActionId | null): boolean {
  return id === "parse" || id === "reparse";
}

/**
 * True when DocumentActions should close the pending confirmation because the current plan no longer
 * asks for it (offer gone, disabled, or no longer needs confirming). Parse confirmations are never
 * stale from this component's point of view: it does not own them.
 */
export function isStaleChunkConfirmation(confirming: ActionId | null, offers: ActionOffer[]): boolean {
  if (confirming === null || isParseConfirmation(confirming)) return false;
  const o = offers.find((x) => x.id === confirming);
  return !(o && o.enabled && o.confirm);
}

export type RunOutcome = "succeeded" | "failed" | "busy" | "disabled" | "needs_confirmation";

/** A request the server rejected before doing anything (or never received) cannot have changed state. */
export function shouldRefreshAfterFailure(err: unknown): boolean {
  if (err instanceof ApiError) return !(err.status === 0 || err.status === 400 || err.status === 422);
  return true;
}

const EMPTY: DocActionState = { inFlight: null, confirming: null, result: null, failure: null };

export type Snapshot = ReadonlyMap<string, DocActionState>;

export class ActionStore {
  private snap: Snapshot = new Map();
  private listeners = new Set<() => void>();
  private api: ActionApi;

  constructor(api: ActionApi = defaultApi) {
    this.api = api;
  }

  // arrow members so they can be passed straight to useSyncExternalStore
  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  };
  getSnapshot = (): Snapshot => this.snap;

  stateOf(id: string): DocActionState {
    return this.snap.get(id) ?? EMPTY;
  }
  isBusy(id: string): boolean {
    return this.stateOf(id).inFlight !== null;
  }

  private set(id: string, next: DocActionState | null) {
    const m = new Map(this.snap);
    if (next) m.set(id, next);
    else m.delete(id);
    this.snap = m;
    this.listeners.forEach((l) => l());
  }

  /** Drops stored results/errors for a document (e.g. after delete) and ignores a late in-flight result. */
  forget(id: string) {
    if (this.snap.has(id)) this.set(id, null);
  }

  dismiss(id: string) {
    const s = this.stateOf(id);
    if (!s.inFlight && this.snap.has(id)) this.set(id, { ...s, result: null, failure: null });
  }

  /**
   * What a click on an action button does: offers that carry a confirmation open the dialog (nothing
   * is sent), all others run immediately. This is the single entry point the buttons use.
   */
  async activate(docId: string, offer: RunnableOffer, onChanged: () => void): Promise<RunOutcome | "asked"> {
    if (this.isBusy(docId)) return "busy";
    if (!offer.enabled) return "disabled";
    if (offer.confirm) return this.askConfirm(docId, offer.id) ? "asked" : "busy";
    return this.run(docId, offer, onChanged);
  }

  // ---- confirmation (works for any offer, including Parse, which App runs itself)

  /** Opens a confirmation for `offerId`. Refused while an action runs for the document. */
  askConfirm(id: string, offerId: ActionId): boolean {
    const s = this.stateOf(id);
    if (s.inFlight) return false;
    if (s.confirming === offerId) return true;
    this.set(id, { ...s, confirming: offerId });
    return true;
  }

  /** Cancel: closes the dialog. Nothing is sent to the server. */
  cancelConfirm(id: string) {
    const s = this.stateOf(id);
    if (s.confirming !== null) this.set(id, { ...s, confirming: null });
  }

  /**
   * Consumes the open confirmation. Returns true at most once per askConfirm, so a repeated
   * click on Confirm cannot start the action twice.
   */
  takeConfirm(id: string, offerId: ActionId): boolean {
    const s = this.stateOf(id);
    if (s.confirming !== offerId || s.inFlight) return false;
    this.set(id, { ...s, confirming: null });
    return true;
  }

  /**
   * Runs one offer for one document. The lock is taken synchronously, before any await, so two clicks
   * in the same tick cannot both start. `confirmed` must be true for offers that carry a confirmation;
   * the dialog supplies it after the user confirms; anything else is refused here as a second line of defence.
   */
  async run(
    docId: string,
    offer: RunnableOffer,
    onChanged: () => void,
    opts: { confirmed?: boolean } = {},
  ): Promise<RunOutcome> {
    if (this.isBusy(docId)) return "busy";
    if (!offer.enabled) return "disabled";
    if (offer.confirm && !opts.confirmed) return "needs_confirmation";

    this.set(docId, {
      inFlight: { actionId: offer.id, label: offer.label, busyText: offer.busyText, longRunning: offer.longRunning },
      confirming: null,
      result: null,
      failure: null,
    });

    let outcome: RunOutcome;
    let refresh: boolean;
    try {
      const result = await this.execute(docId, offer.action);
      this.set(docId, { inFlight: null, confirming: null, result: { actionId: offer.id, label: offer.label, result }, failure: null });
      outcome = "succeeded";
      refresh = true;
    } catch (err) {
      this.set(docId, {
        inFlight: null,
        confirming: null,
        result: null,
        failure: {
          actionId: offer.id,
          label: offer.label,
          message: err instanceof Error ? err.message : "Request failed",
          code: err instanceof ApiError ? err.code : null,
          status: err instanceof ApiError ? err.status : null,
        },
      });
      outcome = "failed";
      refresh = shouldRefreshAfterFailure(err);
    }
    if (refresh) {
      try {
        onChanged();
      } catch {
        /* a refresh problem must not mask the action outcome */
      }
    }
    return outcome;
  }

  private async execute(id: string, a: RunnableCall): Promise<ActionResult> {
    switch (a.call) {
      case "chunk":
        return { kind: "chunk", forced: a.force, summary: await this.api.chunk(id, a.force) };
      case "bm25":
        return { kind: "bm25", summary: await this.api.bm25(id, a.force) };
      case "dense":
        return { kind: "dense", summary: await this.api.dense(id, a.force) };
    }
  }
}
