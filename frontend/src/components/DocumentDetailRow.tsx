import { useEffect, useRef } from "react";
import { getDocument, type DocumentSummary } from "../api";
import { describePipeline, detailSignature } from "../pipelineView";
import { useResource } from "../useResource";

/**
 * Mounted only while a row is expanded, so details are fetched on demand and cached for as long as
 * the row stays mounted. The cache is refetched when the list shows the document changed.
 */
export default function DocumentDetailRow({ doc }: { doc: DocumentSummary }) {
  const [detail, reload] = useResource(() => getDocument(doc.document_id));
  const signature = detailSignature(doc);
  const first = useRef(signature);
  useEffect(() => {
    if (first.current !== signature) {
      first.current = signature;
      reload();
    }
  }, [signature, reload]);

  const view = describePipeline(detail.data ?? doc);

  return (
    <div>
      {detail.status === "loading" && !detail.data ? <p className="muted">Loading details…</p> : null}
      {detail.status === "error" ? (
        <p className="error">
          Could not load details: {detail.error}{" "}
          <button className="secondary" onClick={reload}>
            Retry
          </button>
        </p>
      ) : null}
      {detail.data ? (
        <dl className="kv">
          <dt>Document id</dt>
          <dd>{detail.data.document_id}</dd>
          <dt>SHA-256</dt>
          <dd>{detail.data.sha256 ?? "—"}</dd>
          <dt>Error code</dt>
          <dd>{detail.data.error_code ?? "none"}</dd>
          <dt>Structure confidence</dt>
          <dd>{detail.data.structure_confidence ?? "not recorded"}</dd>
          <dt>Warnings</dt>
          <dd>
            {detail.data.warnings.length ? (
              <ul>
                {detail.data.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            ) : (
              "none"
            )}
          </dd>
        </dl>
      ) : null}
      {view.available ? (
        <ul className="stage-notes">
          {view.chips.map((c) => (
            <li key={c.key}>
              <strong>{c.label}</strong>: {c.text}
              {c.count ? ` · ${c.count}` : ""}
              {c.note ? ` — ${c.note}` : ""}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">Pipeline: {view.message}.</p>
      )}
      {view.available ? <p className="muted">{view.note}</p> : null}
    </div>
  );
}
