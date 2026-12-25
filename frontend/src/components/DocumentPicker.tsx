import { useState } from "react";
import type { DocumentSummary } from "../api";
import { documentIsReady, documentPrepLabel, selectionSummary } from "../conversationView";
import Icon from "./Icon";

export default function DocumentPicker({
  docs,
  selected,
  prepNotes,
  disabled,
  onChange,
}: {
  docs: DocumentSummary[];
  selected: Set<string>;
  prepNotes: Record<string, string>;
  disabled: boolean;
  onChange: (next: Set<string>) => void;
}) {
  const [open, setOpen] = useState(false);
  const chosen = docs.filter((d) => selected.has(d.document_id));
  // Selected earlier but no longer in the library: shown, never silently dropped.
  const gone = [...selected].filter((id) => !docs.some((d) => d.document_id === id));
  const readyIds = docs.filter(documentIsReady).map((d) => d.document_id);

  function set(id: string, on: boolean) {
    const next = new Set(selected);
    if (on) next.add(id);
    else next.delete(id);
    onChange(next);
  }

  return (
    <div
      className="doc-picker"
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          e.preventDefault();
          setOpen(false);
          (e.currentTarget.querySelector(".picker-toggle") as HTMLButtonElement | null)?.focus();
        }
      }}
    >
      <div className="doc-context">
        <button type="button" className="picker-toggle" aria-expanded={open} aria-controls="doc-picker-panel" onClick={() => setOpen(!open)}>
          <Icon name="doc" size={15} /> {selectionSummary(selected.size, docs.length)}
        </button>
        <ul className="doc-chips" aria-label="Selected documents">
          {chosen.map((d) => (
            <li key={d.document_id} className={documentIsReady(d) ? "doc-chip" : "doc-chip doc-chip-warn"}>
              <span title={d.original_filename}>{d.original_filename}</span>
              <button type="button" disabled={disabled} aria-label={`Remove ${d.original_filename}`} onClick={() => set(d.document_id, false)}>
                <Icon name="close" size={12} />
              </button>
            </li>
          ))}
          {gone.map((id) => (
            <li key={id} className="doc-chip doc-chip-warn">
              <span>Deleted document</span>
              <button type="button" disabled={disabled} aria-label="Remove deleted document" onClick={() => set(id, false)}>
                <Icon name="close" size={12} />
              </button>
            </li>
          ))}
        </ul>
      </div>
      {open ? (
        <div className="picker-panel" id="doc-picker-panel">
          <div className="picker-actions">
            <button type="button" className="secondary" disabled={disabled || !readyIds.length} onClick={() => onChange(new Set(readyIds))}>
              Select all
            </button>
            <button type="button" className="secondary" disabled={disabled || !selected.size} onClick={() => onChange(new Set())}>
              Clear selection
            </button>
            <span className="muted">Only indexed documents can be selected.</span>
          </div>
          {docs.length ? (
            <ul className="picker-list" aria-label="Documents to search">
              {docs.map((d) => {
                const ready = documentIsReady(d);
                const checked = selected.has(d.document_id);
                return (
                  <li key={d.document_id}>
                    <label>
                      <input
                        type="checkbox"
                        checked={checked}
                        // A selected document that stops being ready can still be unticked.
                        disabled={disabled || (!ready && !checked)}
                        onChange={(e) => set(d.document_id, e.target.checked)}
                      />
                      <span className="picker-name">{d.original_filename}</span>
                    </label>
                    <span className={ready ? "doc-state ready" : "doc-state"}>{documentPrepLabel(d, prepNotes[d.document_id])}</span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="muted">No documents uploaded yet.</p>
          )}
        </div>
      ) : null}
    </div>
  );
}
