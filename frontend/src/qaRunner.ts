// Grounded-QA state machine with duplicate-submit protection (framework-free; useSyncExternalStore-ready).
// - a second submit while one is in flight is ignored
// - reset() aborts and discards the in-flight result (stale responses never reach the state)
// - a generation_error answer is a *successful HTTP response* and lands in "done", not "error"

import { answerQuestion, type QaAnswer, type QaParams } from "./api.ts";
import { classifyQaError, validateQuestion, type QaFailure } from "./qaView.ts";

export type QaState =
  | { phase: "idle" }
  | { phase: "invalid"; message: string }
  | { phase: "loading"; params: QaParams }
  | { phase: "done"; params: QaParams; answer: QaAnswer }
  | { phase: "error"; params: QaParams; failure: QaFailure };

export class QaStore {
  private state: QaState = { phase: "idle" };
  private listeners = new Set<() => void>();
  private seq = 0;
  private controller: AbortController | null = null;
  private run: typeof answerQuestion;
  constructor(run: typeof answerQuestion = answerQuestion) {
    this.run = run;
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = (): QaState => this.state;
  private set(s: QaState) {
    this.state = s;
    this.listeners.forEach((l) => l());
  }

  /** Returns false when ignored (invalid input or a request already in flight). */
  async submit(params: QaParams): Promise<boolean> {
    if (this.state.phase === "loading") return false;
    const bad = validateQuestion(params.query);
    if (bad) {
      this.set({ phase: "invalid", message: bad });
      return false;
    }
    const mine = ++this.seq;
    this.controller = new AbortController();
    this.set({ phase: "loading", params });
    try {
      const answer = await this.run(params, this.controller.signal);
      if (mine === this.seq) this.set({ phase: "done", params, answer });
    } catch (err) {
      if (mine === this.seq) this.set({ phase: "error", params, failure: classifyQaError(err) });
    }
    return true;
  }

  retry(): Promise<boolean> {
    const s = this.state;
    return s.phase === "error" || s.phase === "done" ? this.submit(s.params) : Promise.resolve(false);
  }

  reset() {
    this.seq++;
    this.controller?.abort();
    this.controller = null;
    this.set({ phase: "idle" });
  }
}
