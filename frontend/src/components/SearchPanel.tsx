import { useId, useState, useSyncExternalStore } from "react";
import { getSourceChunk, type DocumentSummary, type SearchHit, type SearchMode } from "../api";
import { SearchStore } from "../searchRunner";
import {
  MODE_OPTIONS,
  backendBadges,
  excerpt,
  formatDuration,
  methodLabel,
  pageText,
  scoreLines,
  searchableDocuments,
} from "../searchView";
import { useResource } from "../useResource";

function SourceEvidence({ hit }: { hit: SearchHit }) {
  const [chunk] = useResource(() => getSourceChunk(hit.document_id, hit.chunk_id));
  const matches = chunk.data ? chunk.data.text === hit.text : null;
  return (
    <div className="source-evidence">
      <h4>Stored source chunk</h4>
      {chunk.status === "loading" && !chunk.data ? <p className="muted">Loading stored chunk…</p> : null}
      {chunk.status === "error" ? <p className="error">Could not load the stored chunk: {chunk.error}</p> : null}
      {chunk.data ? (
        <>
          <p className="muted">
            {pageText(chunk.data)}
            {chunk.data.source_start_offset !== null
              ? ` · canonical text offsets ${chunk.data.source_start_offset}–${chunk.data.source_end_offset}`
              : ""}
            {matches === false ? " · differs from the text returned by search (index may be stale)" : ""}
            {matches === true ? " · identical to the text returned by search" : ""}
          </p>
          <pre className="chunk-text">{chunk.data.text}</pre>
        </>
      ) : null}
    </div>
  );
}

function ResultCard({ hit, mode, names }: { hit: SearchHit; mode: SearchMode; names: Map<string, string> }) {
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState(false);
  const detailId = useId();
  return (
    <li className="result">
      <div className="result-head">
        <span className="rank">#{hit.rank}</span>
        <strong>{names.get(hit.document_id) ?? hit.document_id}</strong>
        <span className="muted">
          {hit.section_path || hit.section_title || "section not reported"} · {pageText(hit)}
        </span>
      </div>
      <p className="excerpt">{open ? hit.text : excerpt(hit.text)}</p>
      <p className="muted">
        {scoreLines(hit, mode).map((l) => `${l.label}: ${l.value}`).join(" · ")} · method {methodLabel(hit, mode)}
      </p>
      <button className="secondary" aria-expanded={open} aria-controls={detailId} onClick={() => setOpen(!open)}>
        {open ? "Hide details" : "Details"}
      </button>
      {open ? (
        <div id={detailId}>
          <dl className="kv">
            <dt>Chunk id</dt>
            <dd>{hit.chunk_id}</dd>
            <dt>Document id</dt>
            <dd>{hit.document_id}</dd>
            <dt>Score type</dt>
            <dd>{hit.score_type ?? "not reported"}</dd>
            {hit.reranker_model ? (
              <>
                <dt>Reranker</dt>
                <dd>{hit.reranker_model}</dd>
              </>
            ) : null}
            {hit.source_start_offset !== null ? (
              <>
                <dt>Source offsets</dt>
                <dd>
                  {hit.source_start_offset}–{hit.source_end_offset}
                </dd>
              </>
            ) : null}
          </dl>
          {source ? (
            <SourceEvidence hit={hit} />
          ) : (
            <button className="secondary" onClick={() => setSource(true)}>
              Inspect source chunk
            </button>
          )}
        </div>
      ) : null}
    </li>
  );
}

export default function SearchPanel({ docs }: { docs: DocumentSummary[] }) {
  const [store] = useState(() => new SearchStore());
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [topK, setTopK] = useState(10);
  const [scope, setScope] = useState<string[]>([]);
  const [section, setSection] = useState("");
  const loading = state.phase === "loading";
  const eligible = searchableDocuments(docs, mode);
  const names = new Map(docs.map((d) => [d.document_id, d.original_filename]));
  const hint = MODE_OPTIONS.find((m) => m.mode === mode)?.hint;
  const qid = useId();

  function submit(e: React.FormEvent) {
    e.preventDefault();
    void store.submit({
      query,
      mode,
      topK,
      documentIds: scope.filter((id) => eligible.some((d) => d.document_id === id)),
      sectionPathContains: section,
    });
  }

  return (
    <section className="panel" aria-labelledby="search-h">
      <h2 id="search-h">Search</h2>
      <form onSubmit={submit} className="search-form">
        <label htmlFor={qid}>Query</label>
        <input id={qid} type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="What are you looking for?" />
        <fieldset>
          <legend>Mode</legend>
          {MODE_OPTIONS.map((m) => (
            <label key={m.mode} className="inline">
              <input type="radio" name="search-mode" checked={mode === m.mode} onChange={() => setMode(m.mode)} /> {m.label}
            </label>
          ))}
          <p className="muted">{hint}</p>
        </fieldset>
        <fieldset>
          <legend>Documents (empty = all indexed documents)</legend>
          {eligible.length === 0 ? (
            <p className="muted">No document has the index this mode needs. Build it in the pipeline actions above.</p>
          ) : (
            eligible.map((d) => (
              <label key={d.document_id} className="inline">
                <input
                  type="checkbox"
                  checked={scope.includes(d.document_id)}
                  onChange={(e) =>
                    setScope(e.target.checked ? [...scope, d.document_id] : scope.filter((x) => x !== d.document_id))
                  }
                />{" "}
                {d.original_filename}
              </label>
            ))
          )}
        </fieldset>
        <div className="row">
          <label className="inline">
            Section contains{" "}
            <input value={section} onChange={(e) => setSection(e.target.value)} placeholder="optional" />
          </label>
          <label className="inline">
            Results{" "}
            <select value={topK} onChange={(e) => setTopK(Number(e.target.value))}>
              {[5, 10, 20, 50].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" disabled={loading}>
            {loading ? "Searching…" : "Search"}
          </button>
        </div>
      </form>

      <div aria-live="polite">
        {state.phase === "invalid" ? <p className="error">{state.message}</p> : null}
        {loading ? <p className="muted">Searching ({state.params.mode})…</p> : null}
        {state.phase === "error" ? (
          <p className="error" role="alert">
            {state.failure.kind === "unreachable" ? "Backend unavailable: " : "Search failed: "}
            {state.failure.message}{" "}
            {state.failure.retryable ? (
              <button className="secondary" onClick={() => void store.retry()}>
                Retry
              </button>
            ) : null}
          </p>
        ) : null}
        {state.phase === "done" ? (
          <>
            <p className="muted">
              {state.outcome.total_results} result{state.outcome.total_results === 1 ? "" : "s"} · mode {state.outcome.mode} ·
              search time {formatDuration(state.outcome.search_duration_ms)}
              {state.outcome.stage_durations_ms.length
                ? ` (${state.outcome.stage_durations_ms.map((s) => `${s.label} ${formatDuration(s.ms)}`).join(", ")})`
                : ""}
            </p>
            {backendBadges(state.outcome).map((b) => (
              <p key={b.text} className={`banner tone-${b.tone}`}>
                {b.text}
              </p>
            ))}
            {state.outcome.warnings.map((w) => (
              <p key={w} className="banner tone-warn">
                {w}
              </p>
            ))}
            {state.outcome.results.length === 0 ? (
              <p className="muted">No matching chunks for “{state.outcome.query}”.</p>
            ) : (
              <ol className="results">
                {state.outcome.results.map((h) => (
                  <ResultCard key={`${h.document_id}:${h.chunk_id}`} hit={h} mode={state.outcome.mode} names={names} />
                ))}
              </ol>
            )}
          </>
        ) : null}
      </div>
    </section>
  );
}
