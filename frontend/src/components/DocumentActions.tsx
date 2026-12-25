import { useEffect, useSyncExternalStore } from "react";
import type { DocumentSummary } from "../api";
import { isParseConfirmation, isRunnable, isStaleChunkConfirmation, type ActionStore } from "../actionRunner";
import { summarizeResult } from "../actionView";
import { planActions, type EmbeddingAvailability } from "../pipelineActions";
import ConfirmDialog from "./ConfirmDialog";

type Props = {
  doc: DocumentSummary;
  embedding: EmbeddingAvailability;
  store: ActionStore;
  /** reloads the document list; called by the store after an action */
  onChanged: () => void;
  /** disables everything (e.g. an upload/parse/delete is running elsewhere) */
  locked?: boolean;
};

/**
 * Chunk / index actions for one document. Which actions exist, and whether they are enabled, comes
 * entirely from planActions(); this component only renders that plan and the per-document state.
 * Parse/Re-parse remain on the existing row buttons.
 */
export default function DocumentActions({ doc, embedding, store, onChanged, locked = false }: Props) {
  const snap = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
  const st = snap.get(doc.document_id) ?? { inFlight: null, confirming: null, result: null, failure: null };
  const plan = planActions(doc, embedding);
  const offers = plan.offers.filter(isRunnable);
  const busy = st.inFlight !== null;
  const view = st.result ? summarizeResult(st.result.result) : null;
  // The dialog always reflects the *current* plan; if the plan no longer asks for it, it closes.
  // Parse/Re-parse confirmations belong to App's row button and are left alone here.
  const pending = st.confirming && !isParseConfirmation(st.confirming) ? offers.find((o) => o.id === st.confirming) : undefined;
  const dialogOffer = pending && pending.enabled && pending.confirm ? pending : null;
  const stale = isStaleChunkConfirmation(st.confirming, offers);
  useEffect(() => {
    if (stale) store.cancelConfirm(doc.document_id);
  }, [stale, store, doc.document_id]);
  if (!offers.length && !plan.hint && !st.result && !st.failure && !busy) return null;

  return (
    <div className="doc-actions" data-doc={doc.document_id}>
      {offers.length > 0 ? (
        <div className="row">
          {offers.map((o) => {
            const disabled = !o.enabled || busy || locked;
            const running = st.inFlight?.actionId === o.id;
            const why = !o.enabled ? o.disabledReason : null;
            return (
              <div key={o.id} className="doc-action">
                <button
                  className="secondary"
                  disabled={disabled}
                  aria-busy={running}
                  aria-haspopup={o.confirm ? "dialog" : undefined}
                  title={why ?? undefined}
                  onClick={() => void store.activate(doc.document_id, o, onChanged)}
                >
                  {running ? "Working…" : o.label}
                </button>
                {why ? <p className="muted action-reason">{why}</p> : null}
                {o.enabled && o.warning ? <p className="banner tone-warn">{o.warning}</p> : null}
                {o.enabled && o.hint ? <p className="muted action-hint">{o.hint}</p> : null}
              </div>
            );
          })}
        </div>
      ) : null}
      {plan.hint ? <p className="muted">{plan.hint}</p> : null}

      {dialogOffer && dialogOffer.confirm ? (
        <ConfirmDialog
          subject={doc.original_filename}
          confirmation={dialogOffer.confirm}
          onCancel={() => store.cancelConfirm(doc.document_id)}
          onConfirm={() => {
            // takeConfirm succeeds once per dialog, so repeated clicks cannot start the action twice
            if (store.takeConfirm(doc.document_id, dialogOffer.id)) {
              void store.run(doc.document_id, dialogOffer, onChanged, { confirmed: true });
            }
          }}
        />
      ) : null}

      {st.inFlight ? (
        <p className="banner tone-info" role="status" aria-live="polite">
          {st.inFlight.busyText}
          {st.inFlight.longRunning ? " This request is synchronous and has no progress indicator; keep this page open." : ""}
        </p>
      ) : null}

      {st.failure ? (
        <p className="error" role="alert">
          {st.failure.label} failed: {st.failure.message}{" "}
          <button className="secondary" onClick={() => store.dismiss(doc.document_id)}>
            Dismiss
          </button>
        </p>
      ) : null}

      {view && st.result ? (
        <div className="action-result" role="status">
          <p>
            <strong>{view.headline}</strong>
          </p>
          {view.banner ? <p className={`banner tone-${view.banner.tone}`}>{view.banner.text}</p> : null}
          {view.details.length ? (
            <ul className="stage-notes">
              {view.details.map((d, i) => (
                <li key={i}>{d}</li>
              ))}
            </ul>
          ) : null}
          {view.warnings.length ? (
            <div className="banner tone-warn">
              Warnings:
              <ul className="stage-notes">
                {view.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <button className="secondary" onClick={() => store.dismiss(doc.document_id)}>
            Dismiss
          </button>
        </div>
      ) : null}
    </div>
  );
}
