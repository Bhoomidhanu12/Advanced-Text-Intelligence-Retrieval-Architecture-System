import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import { AGENT_DEFAULT_MODE, getAgenticConfig, getAgenticTrace, getQaModel, type AgentMode, type DocumentSummary } from "../api";
import {
  AGENT_BLOCKING_NOTICE,
  AGENT_ERROR_NOTE,
  AGENT_MODE_OPTIONS,
  AGENT_NO_TRACE_NOTICE,
  AGENT_SUFFICIENCY_CAVEAT,
  AGENT_VERIFICATION_CAVEAT,
  buildAgentView,
  buildTimeline,
  capabilityLines,
  clampIterations,
  configLines,
  describeAgentPreflight,
  iterationLimit,
  stageLines,
  stoppingGloss,
} from "../agentView";
import { AgentStore, type TraceState } from "../agentRunner";
import { httpStatusOf } from "../api";
import { FIRST_REQUEST_NOTICE, describeModelPreflight, qaEligibleDocuments, showFirstRequestNotice } from "../qaView";
import { useResource } from "../useResource";
import { Claim, EvidenceCard } from "./QaPanel";
import type { AgentAnswer } from "../api";

const PREFIX = "aev-";

function Timeline({ subquestions, trace }: { subquestions: AgentAnswer["subquestions"]; trace: TraceState }) {
  if (trace.status === "loading") return <p className="muted">Loading the persisted execution trace…</p>;
  if (trace.status === "error")
    return (
      <p className="banner tone-warn">
        {AGENT_NO_TRACE_NOTICE} ({trace.message})
      </p>
    );
  const tl = buildTimeline(trace.trace, subquestions);
  return (
    <div>
      <p className="muted">
        Recorded after the run finished, not streamed live. {tl.executedActions} retrieval action{tl.executedActions === 1 ? "" : "s"} executed
        {tl.refusedActions ? `, ${tl.refusedActions} refused by a budget or the time limit` : ""}. Only retrieval is recorded as an action; planned-but-skipped
        steps are not recorded.
      </p>
      {tl.iterations.length === 0 ? <p className="muted">The trace contains no iterations (the run stopped before the first one).</p> : null}
      <ol className="results">
        {tl.iterations.map((it) => (
          <li key={it.number} className="result">
            <h4>Iteration {it.number}</h4>
            {it.actions.length ? <h5>Retrieval actions (executed)</h5> : <p className="muted">No retrieval action in this iteration.</p>}
            <ul>
              {it.actions.map(({ action, label, facts }) => (
                <li key={action.action_id || `${it.number}-${label}-${action.input_query}`}>
                  <strong>{label}</strong> · {facts.join(" · ")}
                  <br />
                  <span className="muted">query: “{action.input_query}” · reason: {action.reason || "not reported"}</span>
                  {action.warnings.length ? <span className="muted"> · warnings: {action.warnings.join("; ")}</span> : null}
                </li>
              ))}
            </ul>
            {it.sufficiency.length ? (
              <>
                <h5>Sufficiency assessments (lexical coverage)</h5>
                <ul>
                  {it.sufficiency.map(({ s, subquestion, level }, i) => (
                    <li key={i}>
                      {subquestion}: <strong>{level}</strong> <span className="muted">· {s.explanation}</span>
                      {s.missing_aspects.length ? <span className="muted"> · missing: {s.missing_aspects.join(", ")}</span> : null}
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
            {it.verifications.length ? (
              <>
                <h5>Overlap checks after generation (not retrieval actions)</h5>
                <ul>
                  {it.verifications.map(({ v, outcome }, i) => (
                    <li key={`${v.claim_id}-${i}`}>
                      “{v.claim_text}” → <strong>{outcome}</strong> <span className="muted">· {v.verifier_method} · {v.explanation}</span>
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
            {it.notes.length ? <p className="muted">Notes: {it.notes.join("; ")}</p> : null}
          </li>
        ))}
      </ol>
    </div>
  );
}

/**
 * Opens a persisted trace by execution id (there is no list endpoint, so the id comes from a previous
 * run's header). Shows the same retrospective timeline; it never re-runs anything.
 */
function SavedTrace() {
  const [id, setId] = useState("");
  const [trace, setTrace] = useState<TraceState | null>(null);
  const latest = useRef(0); // only the most recent request may update the view
  const inputId = useId();
  function open(e: React.FormEvent) {
    e.preventDefault();
    const wanted = id.trim();
    if (!wanted) return;
    const mine = ++latest.current;
    setTrace({ status: "loading" });
    getAgenticTrace(wanted).then(
      (t) => {
        if (mine === latest.current) setTrace({ status: "ready", trace: t });
      },
      (err: unknown) => {
        if (mine === latest.current) setTrace({ status: "error", message: err instanceof Error ? err.message : "request failed", httpStatus: httpStatusOf(err) });
      },
    );
  }
  return (
    <details>
      <summary>Open a saved trace by execution id</summary>
      <form onSubmit={open} className="row">
        <label htmlFor={inputId}>Execution id</label>
        <input id={inputId} value={id} onChange={(e) => setId(e.target.value)} placeholder="32-character id shown with a result" />
        <button type="submit" className="secondary" disabled={!id.trim() || trace?.status === "loading"}>
          Open trace
        </button>
      </form>
      {trace?.status === "error" ? (
        <p className="error" role="alert">
          {trace.httpStatus === 404 ? "No saved trace has that id." : `Could not load the trace: ${trace.message}`}
        </p>
      ) : null}
      {trace?.status === "ready" ? (
        <div>
          <p className="muted">
            Saved trace {trace.trace.execution_id} · final status {trace.trace.final_status} · stopping reason <code>{trace.trace.stopping_reason || "not reported"}</code>
            {trace.trace.original_question ? ` · question: “${trace.trace.original_question}”` : ""}
          </p>
          {trace.trace.warnings.map((w) => (
            <p key={w} className="banner tone-warn">
              {w}
            </p>
          ))}
          <Timeline subquestions={trace.trace.subquestions} trace={trace} />
        </div>
      ) : trace?.status === "loading" ? (
        <p className="muted">Loading the persisted execution trace…</p>
      ) : null}
    </details>
  );
}

export default function AgentPanel({ docs }: { docs: DocumentSummary[] }) {
  const [store] = useState(() => new AgentStore());
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
  const [config, reloadConfig] = useResource(getAgenticConfig);
  const [model, reloadModel] = useResource(getQaModel);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<AgentMode>(AGENT_DEFAULT_MODE);
  const [scope, setScope] = useState<string[]>([]);
  const [iters, setIters] = useState<number | null>(null);
  const [llmRan, setLlmRan] = useState(false);
  const qid = useId();
  const iid = useId();
  const loading = state.phase === "loading";
  const eligible = qaEligibleDocuments(docs);
  const names = new Map(docs.map((d) => [d.document_id, d.original_filename]));
  const cfg = config.data;
  const limit = iterationLimit(cfg);
  const shown = limit === null ? null : (iters ?? limit);
  const preflight = describeAgentPreflight(config);
  const modelBadge = describeModelPreflight(model);
  const notLoaded = showFirstRequestNotice(model.status === "error" ? null : model.data, llmRan);
  const hint = AGENT_MODE_OPTIONS.find((m) => m.mode === mode)?.hint;
  const doneAnswer = state.phase === "done" ? state.answer : null;
  useEffect(() => {
    if (!doneAnswer) return;
    if (doneAnswer.model.llm_invoked === true) setLlmRan(true);
    reloadModel();
  }, [doneAnswer, reloadModel]);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    void store.submit({
      query,
      mode,
      documentIds: scope.filter((id) => eligible.some((d) => d.document_id === id)),
      // never above the server maximum; nothing is sent when the maximum is unknown
      maxIterations: shown === null ? undefined : clampIterations(shown, cfg),
    });
  }

  const view = state.phase === "done" ? buildAgentView(state.answer, names) : null;
  const evidenceIds = new Set(state.phase === "done" ? state.answer.evidence.map((e) => e.evidence_id) : []);

  return (
    <section className="panel" aria-labelledby="agent-h">
      <h2 id="agent-h">Ask with the agent (agentic QA)</h2>
      {config.status === "error" || model.status === "error" ? (
        <p>
          <button
            className="secondary"
            onClick={() => {
              reloadConfig();
              reloadModel();
            }}
          >
            Retry status checks
          </button>
        </p>
      ) : null}
      <p className={`banner tone-${preflight.tone}`}>{preflight.text}</p>
      {cfg ? (
        <details>
          <summary>Server limits and capabilities</summary>
          <ul>
            {configLines(cfg).map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
          <p className="muted">Reported capabilities: {capabilityLines(cfg).join(" · ")}</p>
        </details>
      ) : null}
      <p className={`banner tone-${modelBadge.tone}`}>{modelBadge.text}</p>
      {notLoaded ? <p className="muted">{FIRST_REQUEST_NOTICE}</p> : null}
      <p className="muted">{AGENT_BLOCKING_NOTICE}</p>

      <form onSubmit={submit} className="search-form">
        <label htmlFor={qid}>Question</label>
        <textarea id={qid} rows={3} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Ask something that may need several retrieval steps" />
        <fieldset>
          <legend>Retrieval mode</legend>
          {AGENT_MODE_OPTIONS.map((m) => (
            <label key={m.mode} className="inline">
              <input type="radio" name="agent-mode" checked={mode === m.mode} onChange={() => setMode(m.mode)} /> {m.label}
            </label>
          ))}
          <p className="muted">{hint}</p>
        </fieldset>
        <fieldset>
          <legend>Documents (empty = all indexed documents)</legend>
          {eligible.length === 0 ? (
            <p className="muted">No document has both BM25 and dense indexes. Build them in the pipeline actions above; asking now will fail with “index unavailable”.</p>
          ) : (
            eligible.map((d) => (
              <label key={d.document_id} className="inline">
                <input
                  type="checkbox"
                  checked={scope.includes(d.document_id)}
                  onChange={(e) => setScope(e.target.checked ? [...scope, d.document_id] : scope.filter((x) => x !== d.document_id))}
                />{" "}
                {d.original_filename}
              </label>
            ))
          )}
        </fieldset>
        <div>
          <label htmlFor={iid}>Maximum iterations</label>{" "}
          {limit === null ? (
            <span className="muted">not set: the server limit is unknown, so the server default applies</span>
          ) : (
            <>
              <input
                id={iid}
                type="number"
                min={1}
                max={limit}
                step={1}
                value={shown ?? limit}
                onChange={(e) => setIters(clampIterations(Number(e.target.value), cfg) ?? null)}
              />{" "}
              <span className="muted">1 to {limit} (the server maximum)</span>
            </>
          )}
        </div>
        <div className="row">
          <button type="submit" disabled={loading}>
            {loading ? "Running…" : "Run agent"}
          </button>
          <button type="button" className="secondary" onClick={() => store.reset()} disabled={state.phase === "idle"}>
            {loading ? "Stop waiting" : "Clear"}
          </button>
        </div>
      </form>

      <div aria-live="polite">
        {state.phase === "invalid" ? <p className="error">{state.message}</p> : null}
        {loading ? (
          <p className="muted">
            Running one blocking request ({state.params.mode ?? AGENT_DEFAULT_MODE} retrieval). Nothing is reported until it finishes, and it may take minutes with real models.{" "}
            {notLoaded ? FIRST_REQUEST_NOTICE : ""}
          </p>
        ) : null}
        {state.phase === "error" ? (
          <div role="alert" className="error">
            <strong>{state.failure.title}.</strong> {state.failure.message} <span className="muted">{AGENT_ERROR_NOTE}</span>{" "}
            {state.failure.retryable ? (
              <button className="secondary" onClick={() => void store.retry()}>
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {view && state.phase === "done" ? (
          <div>
            <p className={`banner tone-${view.headline.tone}`}>
              <strong>{view.headline.title}.</strong> {view.headline.detail}
            </p>
            <p className="muted">
              Stopping reason: <code>{state.answer.stopping_reason || "not reported"}</code>
              {stoppingGloss(state.answer.stopping_reason) ? ` — ${stoppingGloss(state.answer.stopping_reason)}` : ""} · execution {state.answer.execution_id}
            </p>
            <p className="muted">{view.summary.join(" · ")}</p>
            {view.badges.map((b) => (
              <p key={b.text} className={`banner tone-${b.tone}`}>
                {b.text}
              </p>
            ))}
            {view.warnings.map((w) => (
              <p key={w} className="banner tone-warn">
                {w}
              </p>
            ))}

            <h3>{view.answerLabel}</h3>
            <p className={view.isAnswer ? "excerpt" : "muted"}>{view.answerText}</p>
            {view.isAnswer && view.claims.length > 0 ? <p className="muted">{AGENT_VERIFICATION_CAVEAT}</p> : null}

            {view.subquestions.length > 1 ? (
              <>
                <h3>Sub-questions ({view.subquestions.length})</h3>
                <ol>
                  {view.subquestions.map((s) => (
                    <li key={s.subquestion_id}>
                      {s.text} <span className="muted">· {s.purpose} · {s.status}</span>
                    </li>
                  ))}
                </ol>
              </>
            ) : null}

            <h3>Claims retained ({view.claims.length})</h3>
            {view.claims.length === 0 ? (
              <p className="muted">No claims survived, so nothing in this response is linked to evidence.</p>
            ) : (
              <ol className="results">
                {view.claims.map((c, i) => (
                  <Claim
                    key={`${c.claim.claim_id}:${i}`}
                    cv={c}
                    hasEvidence={(id) => evidenceIds.has(id)}
                    anchorPrefix={PREFIX}
                    note={`Passed the lexical-overlap check (flag “${c.claim.support_status}”). Not proof the claim is true.`}
                  />
                ))}
              </ol>
            )}

            <h3>Claims removed by the overlap check ({view.removedClaims.length})</h3>
            {view.removedClaims.length === 0 ? (
              <p className="muted">The last overlap check removed no claims.</p>
            ) : (
              <>
                <p className="muted">Shown for transparency only: these are the model’s claims that the last check rejected. They are not part of the answer.</p>
                <ol className="results">
                  {view.removedClaims.map((r) => (
                    <li key={r.claim_id} className="result uncited">
                      <p>{r.claim_text}</p>
                      <p className="muted">
                        {r.outcome} · {r.method} · {r.explanation}
                        {r.error ? ` · verifier error: ${r.error}` : ""}
                      </p>
                    </li>
                  ))}
                </ol>
              </>
            )}

            <h3>Cited evidence ({view.cited.length})</h3>
            {view.cited.length === 0 ? <p className="muted">No evidence record is cited by this response.</p> : null}
            {view.citedWithoutRecord.length ? <p className="muted">Cited evidence ids with no record in the response: {view.citedWithoutRecord.join(", ")}</p> : null}
            <ol className="results">
              {view.cited.map((v) => (
                <EvidenceCard key={v.evidence.evidence_id} v={v} anchorId={`${PREFIX}${v.evidence.evidence_id}`} uncited={false} />
              ))}
            </ol>
            {view.uncited.length ? (
              <>
                <h3>Retrieved, not cited ({view.uncited.length})</h3>
                <p className="muted">These passages were retrieved during the run but no retained claim cites them. They do not support the answer.</p>
                <ol className="results">
                  {view.uncited.map((v) => (
                    <EvidenceCard key={v.evidence.evidence_id} v={v} anchorId={`${PREFIX}${v.evidence.evidence_id}`} uncited />
                  ))}
                </ol>
              </>
            ) : null}

            <h3>Execution timeline (retrospective)</h3>
            <p className="muted">{AGENT_SUFFICIENCY_CAVEAT}</p>
            <Timeline subquestions={state.answer.subquestions} trace={state.trace} />

            <h3>Generation and checking stages</h3>
            <p className="muted">
              Not recorded as agent actions. {stageLines(state.answer).join(" · ") || "No stage timings reported."}
            </p>
          </div>
        ) : null}
      </div>

      <SavedTrace />
    </section>
  );
}
