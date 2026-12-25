import { useLayoutEffect, useRef } from "react";
import type { DocumentSummary } from "../api";
import { composerKeyAction } from "../workspaceView";
import DocumentPicker from "./DocumentPicker";
import Icon from "./Icon";

export default function Composer({
  draft,
  onDraft,
  onSend,
  onStop,
  sending,
  /** why Send is disabled, or null when it is allowed */
  block,
  placeholder,
  docs,
  selected,
  prepNotes,
  onSelect,
  onUpload,
  uploadDisabled,
}: {
  draft: string;
  onDraft: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  sending: boolean;
  block: string | null;
  placeholder: string;
  docs: DocumentSummary[];
  selected: Set<string>;
  prepNotes: Record<string, string>;
  onSelect: (next: Set<string>) => void;
  onUpload: (files: File[]) => void;
  uploadDisabled: boolean;
}) {
  const area = useRef<HTMLTextAreaElement>(null);

  // Grow with the text up to the CSS max-height, then scroll.
  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight + 2}px`;
  }, [draft]);

  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (!block) onSend();
      }}
    >
      <div className="composer-box">
        <DocumentPicker docs={docs} selected={selected} prepNotes={prepNotes} disabled={sending} onChange={onSelect} />
        <label className="sr-only" htmlFor="prompt">
          Ask a question about the selected documents
        </label>
        <textarea
          id="prompt"
          ref={area}
          rows={2}
          value={draft}
          placeholder={placeholder}
          aria-describedby="composer-hint"
          onChange={(e) => onDraft(e.target.value)}
          onKeyDown={(e) => {
            if (composerKeyAction({ key: e.key, shiftKey: e.shiftKey, isComposing: e.nativeEvent.isComposing }) === "send") {
              e.preventDefault();
              if (!block) onSend();
            }
          }}
        />
        <div className="composer-bar">
          <label className={`attach${uploadDisabled ? " disabled" : ""}`} title="Upload a PDF">
            <Icon name="clip" />
            <span className="sr-only">Upload a PDF</span>
            <input
              type="file"
              className="sr-only"
              accept="application/pdf,.pdf"
              multiple
              disabled={uploadDisabled}
              onChange={(e) => {
                const files = Array.from(e.target.files ?? []);
                e.target.value = "";
                if (files.length) onUpload(files);
              }}
            />
          </label>
          <span id="composer-hint" className="composer-hint" aria-live="polite">
            {block && (draft.trim() || sending) ? block : "Enter to send · Shift+Enter for a new line"}
          </span>
          {sending ? (
            <button type="button" className="round stop" aria-label="Stop waiting for the answer" title="Stop waiting (the server may still finish)" onClick={onStop}>
              <Icon name="stop" />
            </button>
          ) : (
            <button type="submit" className="round" aria-label="Send" title="Send" disabled={!!block}>
              <Icon name="send" />
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
