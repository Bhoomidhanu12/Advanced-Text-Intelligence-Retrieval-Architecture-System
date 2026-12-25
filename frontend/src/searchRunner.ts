// Search state machine with duplicate-request protection. Framework-free (useSyncExternalStore-compatible).
// - a second submit while one is in flight is ignored (no duplicate request)
// - changing mode/filters does not run anything; only an explicit submit does
// - a result for a superseded run (cancel/reset) is discarded

import { searchDocuments, type SearchOutcome, type SearchParams } from "./api.ts";
import { classifySearchError, validateQuery, type SearchFailure } from "./searchView.ts";

export type SearchState =
  | { phase: "idle" }
  | { phase: "invalid"; message: string }
  | { phase: "loading"; params: SearchParams }
  | { phase: "done"; params: SearchParams; outcome: SearchOutcome }
  | { phase: "error"; params: SearchParams; failure: SearchFailure };

export class SearchStore {
  private state: SearchState = { phase: "idle" };
  private listeners = new Set<() => void>();
  private seq = 0;
  private controller: AbortController | null = null;
  private run: typeof searchDocuments;
  constructor(run: typeof searchDocuments = searchDocuments) {
    this.run = run;
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = (): SearchState => this.state;
  private set(s: SearchState) {
    this.state = s;
    this.listeners.forEach((l) => l());
  }

  /** Returns false when ignored (invalid input or a request already in flight). */
  async submit(params: SearchParams): Promise<boolean> {
    if (this.state.phase === "loading") return false;
    const bad = validateQuery(params.query);
    if (bad) {
      this.set({ phase: "invalid", message: bad });
      return false;
    }
    const mine = ++this.seq;
    this.controller = new AbortController();
    this.set({ phase: "loading", params });
    try {
      const outcome = await this.run(params, this.controller.signal);
      if (mine === this.seq) this.set({ phase: "done", params, outcome });
    } catch (err) {
      if (mine === this.seq) this.set({ phase: "error", params, failure: classifySearchError(err) });
    }
    return true;
  }

  /** Re-run the last failed/finished search with the same parameters. */
  retry(): Promise<boolean> {
    const s = this.state;
    return s.phase === "error" || s.phase === "done" ? this.submit(s.params) : Promise.resolve(false);
  }

  reset() {
    this.seq++;
    this.controller?.abort();
    this.set({ phase: "idle" });
  }
}
