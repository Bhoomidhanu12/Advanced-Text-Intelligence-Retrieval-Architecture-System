import { Fragment, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { parseDocument, type BackendReport, type DocumentSummary, type Health, type ParseResult } from "../api";
import type { ActionStore } from "../actionRunner";
import { embeddingAvailability, parseOffer, planActions } from "../pipelineActions";
import type { Resource } from "../useResource";
import AgentPanel from "./AgentPanel";
import BackendStatusPanel from "./BackendStatusPanel";
import ConfirmDialog from "./ConfirmDialog";
import DocumentActions from "./DocumentActions";
import DocumentDetailRow from "./DocumentDetailRow";
import PipelineCell from "./PipelineCell";
import QaPanel from "./QaPanel";
import SearchPanel from "./SearchPanel";

/** Developer area: the search/QA/agent forms, per-document actions and backend diagnostics. */
export default function AdvancedTools({
  health,
  reloadHealth,
  backends,
  reloadBackends,
  docs,
  docsStatus,
  reloadDocs,
  actionStore,
  busy,
  preparing,
  onUpload,
  onDeleteDocument,
  onRefresh,
}: {
  health: Resource<Health>;
  reloadHealth: () => void;
  backends: Resource<BackendReport>;
  reloadBackends: () => void;
  docs: DocumentSummary[];
  docsStatus: "loading" | "error" | "ready";
  reloadDocs: () => void;
  actionStore: ActionStore;
  busy: boolean;
  preparing: boolean;
  onUpload: (files: File[]) => void;
  onDeleteDocument: (doc: DocumentSummary) => void;
  onRefresh: () => void;
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [files, setFiles] = useState<File[]>([]);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [parsing, setParsing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastParse, setLastParse] = useState<ParseResult | null>(null);
  const actionState = useSyncExternalStore(actionStore.subscribe, actionStore.getSnapshot);
  const embedding = embeddingAvailability(backends.data);
  const locked = busy || parsing;

  function toggle(id: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const parsingRef = useRef(false);
  function requestParse(d: DocumentSummary) {
    if (locked || parsingRef.current || actionStore.isBusy(d.document_id)) return;
    const offer = parseOffer(planActions(d, embedding));
    if (offer?.confirm) {
      actionStore.askConfirm(d.document_id, offer.id);
      return;
    }
    void onParse(d.document_id);
  }
  const parseDialog = docs
    .map((d) => {
      const offer = parseOffer(planActions(d, embedding));
      return offer?.confirm && actionState.get(d.document_id)?.confirming === offer.id ? { d, offer, confirm: offer.confirm } : null;
    })
    .find((x) => x !== null);
  useEffect(() => {
    for (const [id, st] of actionState) {
      if (st.confirming !== "reparse" && st.confirming !== "parse") continue;
      const d = docs.find((x) => x.document_id === id);
      const offer = d ? parseOffer(planActions(d, embedding)) : null;
      if (!offer?.confirm || offer.id !== st.confirming) actionStore.cancelConfirm(id);
    }
  });

  async function onParse(id: string) {
    if (parsingRef.current) return;
    parsingRef.current = true;
    setParsing(true);
    setError(null);
    try {
      setLastParse(await parseDocument(id));
      reloadDocs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Parse failed");
    } finally {
      parsingRef.current = false;
      setParsing(false);
    }
  }

  return (
    <div className="advanced">
      <div className="advanced-head">
        <p className="muted">For diagnosis and experiments. Questions in the chat use the configured pipeline automatically.</p>
        <button type="button" className="secondary" disabled={locked} onClick={onRefresh}>
          Refresh
        </button>
      </div>

      <section className="panel">
        <h2>Upload PDFs</h2>
        <div className="row" id="advanced-upload-form">
          <input
            id="advanced-upload"
            key={fileInputKey}
            type="file"
            accept="application/pdf,.pdf"
            multiple
            onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
          />
          <button
            type="button"
            disabled={!files.length || locked || preparing}
            onClick={() => {
              onUpload(files);
              setFiles([]);
              setFileInputKey((k) => k + 1);
            }}
          >
            Upload
          </button>
        </div>
        {preparing ? <p className="muted">Preparing documents…</p> : null}
        {error ? <p className="error">{error}</p> : null}
      </section>

      <section className="panel">
        <h2>API health</h2>
        {health.data ? (
          <p className="muted">
            {health.data.status} · v{health.data.version} · profile {health.data.hardware_profile}
            {health.data.env ? ` · env ${health.data.env}` : ""}
          </p>
        ) : null}
        {health.data?.storage ? (
          <p className="muted">
            Storage: metadata {health.data.storage.document_metadata_backend ?? "unreported"}
            {health.data.storage.document_metadata_reachable === false ? " (unreachable)" : ""}
            {" · "}
            vectors {health.data.storage.search_vector_backend ?? health.data.storage.vector_store_backend ?? "unreported"}
            {health.data.storage.vector_store_reachable === false ? " (unreachable)" : ""}
          </p>
        ) : null}
        {health.status === "error" ? (
          <p className="error">
            API health check failed: {health.error}{" "}
            <button type="button" className="secondary" onClick={reloadHealth}>
              Retry
            </button>
          </p>
        ) : null}
      </section>

      <BackendStatusPanel report={backends} healthKinds={health.data?.backend_kinds} onRetry={reloadBackends} />

      <section className="panel">
        <h2>Documents</h2>
        {docsStatus === "ready" && !docs.length ? <p className="muted">No documents yet. Upload a PDF to begin.</p> : null}
        {docs.length > 0 ? (
          <div className="table-scroll" role="region" aria-label="Documents table (scrolls sideways on narrow screens)" tabIndex={0}>
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Pages</th>
                  <th>Size</th>
                  <th>Pipeline</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <Fragment key={d.document_id}>
                    <tr>
                      <td>{d.original_filename}</td>
                      <td className="status">{d.status}</td>
                      <td>{d.page_count ?? "—"}</td>
                      <td>{Math.round(d.size_bytes / 1024)} KB</td>
                      <td>
                        <PipelineCell doc={d} />
                      </td>
                      <td>
                        <div className="row">
                          <button type="button" className="secondary" aria-expanded={expanded.has(d.document_id)} onClick={() => toggle(d.document_id)}>
                            {expanded.has(d.document_id) ? "Hide" : "Details"}
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            disabled={locked || actionState.get(d.document_id)?.inFlight != null}
                            onClick={() => requestParse(d)}
                          >
                            Parse
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            disabled={locked || actionState.get(d.document_id)?.inFlight != null}
                            onClick={() => onDeleteDocument(d)}
                          >
                            Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                    <tr>
                      <td colSpan={6}>
                        <DocumentActions doc={d} embedding={embedding} store={actionStore} onChanged={reloadDocs} locked={locked} />
                      </td>
                    </tr>
                    {expanded.has(d.document_id) ? (
                      <tr>
                        <td colSpan={6}>
                          <DocumentDetailRow doc={d} />
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      <SearchPanel docs={docs} />
      <QaPanel docs={docs} />
      <AgentPanel docs={docs} />
      {lastParse ? (
        <section className="panel">
          <h2>Last parse</h2>
          <p className="muted">
            parser {lastParse.parser_backend ?? "existing"} · pages {lastParse.page_count} · nodes {lastParse.nodes.length}
          </p>
        </section>
      ) : null}

      {parseDialog ? (
        <ConfirmDialog
          subject={parseDialog.d.original_filename}
          confirmation={parseDialog.confirm}
          onCancel={() => actionStore.cancelConfirm(parseDialog.d.document_id)}
          onConfirm={() => {
            if (actionStore.takeConfirm(parseDialog.d.document_id, parseDialog.offer.id)) {
              void onParse(parseDialog.d.document_id);
            }
          }}
        />
      ) : null}
    </div>
  );
}
