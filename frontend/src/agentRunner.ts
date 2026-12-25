// Agentic-QA state machine (framework-free; useSyncExternalStore-ready).
// - a second submit while one is in flight is ignored (one blocking request at a time)
// - reset() aborts and discards the in-flight result: stale responses never reach the state.
//   It cannot stop the server, which has no cancel; only the response is abandoned.
// - generation_error / verification_failed / execution_limit_reached are *successful HTTP responses*
//   and land in "done", not "error"
// - the persisted trace is fetched after the answer; its failure never hides the answer

import { getAgenticTrace, httpStatusOf, runAgentic, type AgentAnswer, type AgentParams, type AgentTrace } from "./api.ts";
import { validateAgentQuestion } from "./agentView.ts";
import { classifyQaError, sanitizeMessage, type QaFailure } from "./qaView.ts";

export type TraceState =
  | { status: "loading" }
  | { status: "ready"; trace: AgentTrace }
  | { status: "error"; message: string; httpStatus: number | null };

export type AgentState =
  | { phase: "idle" }
  | { phase: "invalid"; message: string }
  | { phase: "loading"; params: AgentParams }
  | { phase: "done"; params: AgentParams; answer: AgentAnswer; trace: TraceState }
  | { phase: "error"; params: AgentParams; failure: QaFailure };

export class AgentStore {
  private state: AgentState = { phase: "idle" };
  private listeners = new Set<() => void>();
  private seq = 0;
  private controller: AbortController | null = null;
  private run: typeof runAgentic;
  private loadTrace: typeof getAgenticTrace;
  constructor(run: typeof runAgentic = runAgentic, loadTrace: typeof getAgenticTrace = getAgenticTrace) {
    this.run = run;
    this.loadTrace = loadTrace;
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = (): AgentState => this.state;
  private set(s: AgentState) {
    this.state = s;
    this.listeners.forEach((l) => l());
  }

  /** Returns false when ignored (invalid input or a request already in flight). */
  async submit(params: AgentParams): Promise<boolean> {
    if (this.state.phase === "loading") return false;
    const bad = validateAgentQuestion(params.query);
    if (bad) {
      this.set({ phase: "invalid", message: bad });
      return false;
    }
    const mine = ++this.seq;
    const controller = new AbortController();
    this.controller = controller;
    this.set({ phase: "loading", params });
    let answer: AgentAnswer;
    try {
      answer = await this.run(params, controller.signal);
    } catch (err) {
      if (mine === this.seq) this.set({ phase: "error", params, failure: classifyQaError(err) });
      return true;
    }
    if (mine !== this.seq) return true;
    this.set({ phase: "done", params, answer, trace: { status: "loading" } });
    try {
      const trace = await this.loadTrace(answer.execution_id, controller.signal);
      if (mine === this.seq) this.set({ phase: "done", params, answer, trace: { status: "ready", trace } });
    } catch (err) {
      if (mine === this.seq)
        this.set({
          phase: "done",
          params,
          answer,
          trace: { status: "error", message: sanitizeMessage(err instanceof Error ? err.message : "trace request failed", 160), httpStatus: httpStatusOf(err) },
        });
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
