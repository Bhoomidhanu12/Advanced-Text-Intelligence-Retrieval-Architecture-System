import { useEffect, useId, useState, useSyncExternalStore } from "react";
import {
  getEvidence,
  getEvidenceCitation,
  getQaModel,
  getSourceChunk,
  QA_DEFAULT_MODE,
  type DocumentSummary,
  type QaMode,
} from "../api";
import { QaStore } from "../qaRunner";
import {
  FIRST_REQUEST_NOTICE,
  HEALTH_TEXT,
  QA_MODE_OPTIONS,
  STRUCTURAL_CAVEAT,
  buildAnswerView,
  compareSource,
  describeModelPreflight,
  describeStepError,
  evidenceHealth,
  offsetsText,
  qaEligibleDocuments,
  sanitizeMessage,
  showFirstRequestNotice,
  type ClaimView,
  type EvidenceView,
} from "../qaView";
import { pageText } from "../searchView";
import { useResource, type Resource } from "../useResource";

function StepLine<T>({ label, res, children }: { label: string; res: Resource<T>; children: (d: T) => React.ReactNode }) {
  let body: React.ReactNode;
  if (res.status === "loading" && !res.data) body = <span className="muted">loading…</span>;
  else if (res.status === "error") body = <span className="error">{describeStepError(res.errorStatus, res.error)}</span>;
  else body = res.data ? children(res.data) : null;
  return (
    <li>
      <strong>{label}:</strong> {body}
    </li>
  );
}

/** Citation → evidence record → stored source chunk. Mounted only on request, so nothing is fetched until then. */
function SourcePath({ evidenceId, documentId, chunkId }: { evidenceId: string; documentId: string; chunkId: string }) {
  const [cit] = useResource(() => getEvidenceCitation(evidenceId));
  const [ev] = useResource(() => getEvidence(evidenceId));
  const [chunk] = useResource(() => getSourceChunk(documentId, chunkId));
  const cmp = compareSource(ev.data?.source_text ?? null, chunk.data?.text ?? null);
  return (
    <div className="source-evidence">
      <h4>Source path</h4>
      <ol className="steps">
        <StepLine label="1. Stored citation" res={cit}>
          {(c) => (
            <span>
              {c.stale ? "STALE" : "present"} · {pageText(c)}
              {offsetsText(c) ? ` · ${offsetsText(c)}` : ""}
            </span>
          )}
        </StepLine>
        <StepLine label="2. Stored evidence record" res={ev}>
          {(e) => (
            <span>
              {HEALTH_TEXT[evidenceHealth(e)]}
              {e.warnings.length ? ` · ${e.warnings.map((w) => sanitizeMessage(w, 120)).join("; ")}` : ""}
            </span>
          )}
        </StepLine>
        <StepLine label="3. Stored source chunk" res={chunk}>
          {(c) => (
            <span>
              {pageText(c)}
              {offsetsText(c) ? ` · ${offsetsText(c)}` : ""}
            </span>
          )}
        </StepLine>
      </ol>
      {cmp === "identical" ? <p className="muted">Evidence text and chunk text are identical.</p> : null}
      {cmp === "differs" ? <p className="banner tone-warn">Evidence text differs from the stored chunk (the document may have been re-processed).</p> : null}
      {chunk.data ? <pre className="chunk-text">{chunk.data.text}</pre> : null}
    </div>
  );
}

export function EvidenceCard({ v, anchorId, uncited }: { v: EvidenceView; anchorId: string; uncited: boolean }) {
  const [inspect, setInspect] = useState(false);
  const e = v.evidence;
  return (
    <li className={`result${uncited ? " uncited" : ""}`} id={anchorId}>
      <div className="result-head">
        <strong>{v.documentName}</strong>
        <span className="muted">{v.location}</span>
      </div>
      <p className="excerpt">{e.source_text}</p>
      <p className="muted">
        evidence {e.evidence_id} · chunk {e.chunk_id} · {HEALTH_TEXT[v.health]}
        {v.offsets ? ` · ${v.offsets}` : ""} · {v.retrieval}
      </p>
      {e.warnings.length ? <p className="muted">Warnings: {e.warnings.map((w) => sanitizeMessage(w, 160)).join("; ")}</p> : null}
      {inspect ? (
        <SourcePath evidenceId={e.evidence_id} documentId={e.document_id} chunkId={e.chunk_id} />
      ) : (
        <button className="secondary" onClick={() => setInspect(true)}>
          Inspect source path
        </button>
      )}
    </li>
  );
}

export function Claim({
  cv,
  hasEvidence,
  anchorPrefix = "ev-",
  note,
}: {
  cv: ClaimView;
  hasEvidence: (id: string) => boolean;
  anchorPrefix?: string;
  note?: string;
}) {
  return (
    <li className="result">
      <p>{cv.claim.claim_text}</p>
      <p className="muted">
        {note ?? `Cites stored evidence · backend support flag “${cv.claim.support_status}” (a structural check only)`}
      </p>
      <ul className="chips">
        {cv.citations.map((c) => (
          <li key={c.citation.citation_id}>
            {hasEvidence(c.citation.evidence_id) ? (
              <a href={`#${anchorPrefix}${c.citation.evidence_id}`}>
                {c.documentName} · {c.location}
              </a>
            ) : (
              <span>
                {c.documentName} · {c.location} <span className="muted">(evidence record not included in the response)</span>
              </span>
            )}
          </li>
        ))}
        {cv.unresolvedCitationIds.map((id) => (
          <li key={id} className="muted">
            citation {id} is listed by the claim but was not returned
          </li>
        ))}
        {cv.citations.length === 0 && cv.unresolvedCitationIds.length === 0 ? <li className="muted">no citations returned for this claim</li> : null}
      </ul>
    </li>
  );
}

export default function QaPanel({ docs }: { docs: DocumentSummary[] }) {
  const [store] = useState(() => new QaStore());
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
  const [model, reloadModel] = useResource(getQaModel);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<QaMode>(QA_DEFAULT_MODE);
  const [scope, setScope] = useState<string[]>([]);
  const loading = state.phase === "loading";
  const eligible = qaEligibleDocuments(docs);
  const names = new Map(docs.map((d) => [d.document_id, d.original_filename]));
  const qid = useId();
  const hint = QA_MODE_OPTIONS.find((m) => m.mode === mode)?.hint;
  const modelBadge = describeModelPreflight(model);
  const [llmRan, setLlmRan] = useState(false);
  const notLoaded = showFirstRequestNotice(model.status === "error" ? null : model.data, llmRan);
  // After an answer the model status is stale ("not loaded yet"): refresh it, and remember the LLM ran.
  const doneAnswer = state.phase === "done" ? state.answer : null;
  useEffect(() => {
    if (!doneAnswer) return;
    if (doneAnswer.llm_invoked === true) setLlmRan(true);
    reloadModel();
  }, [doneAnswer, reloadModel]);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    void store.submit({
      query,
      mode,
      documentIds: scope.filter((id) => eligible.some((d) => d.document_id === id)),
    });
  }

  const view = state.phase === "done" ? buildAnswerView(state.answer, names) : null;
  const evidenceIds = new Set(state.phase === "done" ? state.answer.evidence.map((e) => e.evidence_id) : []);

  return (
    <section className="panel" aria-labelledby="qa-h">
      <h2 id="qa-h">Ask a question (grounded QA)</h2>
      {model.status === "error" ? (
        <p>
          <button className="secondary" onClick={reloadModel}>
            Retry status check
          </button>
        </p>
      ) : null}
      <p className={`banner tone-${modelBadge.tone}`}>{modelBadge.text}</p>
      {notLoaded ? <p className="muted">{FIRST_REQUEST_NOTICE}</p> : null}

      <form onSubmit={submit} className="search-form">
        <label htmlFor={qid}>Question</label>
        <textarea id={qid} rows={3} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Ask something the uploaded documents can answer" />
        <fieldset>
          <legend>Retrieval mode</legend>
          {QA_MODE_OPTIONS.map((m) => (
            <label key={m.mode} className="inline">
              <input type="radio" name="qa-mode" checked={mode === m.mode} onChange={() => setMode(m.mode)} /> {m.label}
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
        <div className="row">
          <button type="submit" disabled={loading}>
            {loading ? "Working…" : "Ask"}
          </button>
          <button type="button" className="secondary" onClick={() => store.reset()} disabled={state.phase === "idle"}>
            {loading ? "Cancel" : "Clear"}
          </button>
        </div>
      </form>

      <div aria-live="polite">
        {state.phase === "invalid" ? <p className="error">{state.message}</p> : null}
        {loading ? <p className="muted">Retrieving evidence and generating an answer ({state.params.mode ?? QA_DEFAULT_MODE})… {notLoaded ? FIRST_REQUEST_NOTICE : ""}</p> : null}
        {state.phase === "error" ? (
          <div role="alert" className="error">
            <strong>{state.failure.title}.</strong> {state.failure.message}{" "}
            {state.failure.retryable ? (
              <button className="secondary" onClick={() => void store.retry()}>
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {view ? (
          <div>
            <p className={`banner tone-${view.headline.tone}`}>
              <strong>{view.headline.title}.</strong> {view.headline.detail}
            </p>
            {view.badges.map((b) => (
              <p key={b.text} className={`banner tone-${b.tone}`}>
                {b.text}
              </p>
            ))}
            <h3>Answer</h3>
            <p className="excerpt">{view.answerText}</p>
            {view.showCaveat ? <p className="muted">{STRUCTURAL_CAVEAT}</p> : null}
            {view.removedClaims ? (
              <p className="banner tone-warn">The backend removed one or more claims that lacked valid citations. They are not shown.</p>
            ) : null}
            {view.warnings.map((w) => (
              <p key={w} className="banner tone-warn">
                {w}
              </p>
            ))}

            <h3>Claims ({view.claims.length})</h3>
            {view.claims.length === 0 ? (
              <p className="muted">No claims were returned, so nothing in this response is linked to evidence.</p>
            ) : (
              <ol className="results">
                {view.claims.map((c, i) => (
                  <Claim key={`${c.claim.claim_id}:${i}`} cv={c} hasEvidence={(id) => evidenceIds.has(id)} />
                ))}
              </ol>
            )}

            <h3>Cited evidence ({view.cited.length})</h3>
            {view.cited.length === 0 ? <p className="muted">No evidence record is cited by this response.</p> : null}
            {view.citedWithoutRecord.length ? (
              <p className="muted">Cited evidence ids with no record in the response: {view.citedWithoutRecord.join(", ")}</p>
            ) : null}
            <ol className="results">
              {view.cited.map((v) => (
                <EvidenceCard key={v.evidence.evidence_id} v={v} anchorId={`ev-${v.evidence.evidence_id}`} uncited={false} />
              ))}
            </ol>

            {view.uncited.length ? (
              <>
                <h3>Retrieved, not cited ({view.uncited.length})</h3>
                <p className="muted">These passages were retrieved but no claim cites them. They do not support the answer.</p>
                <ol className="results">
                  {view.uncited.map((v) => (
                    <EvidenceCard key={v.evidence.evidence_id} v={v} anchorId={`ev-${v.evidence.evidence_id}`} uncited />
                  ))}
                </ol>
              </>
            ) : null}
            <p className="muted">{view.timings.join(" · ")}</p>
          </div>
        ) : null}
      </div>
    </section>
  );
}
