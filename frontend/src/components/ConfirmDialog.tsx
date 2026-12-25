import { useEffect, useId, useRef, type KeyboardEvent } from "react";
import type { Confirmation } from "../pipelineActions";

type Props = {
  /** what the action applies to (e.g. the file name) */
  subject?: string;
  subjectLabel?: string;
  confirmation: Confirmation;
  onConfirm: () => void;
  onCancel: () => void;
};

/**
 * Modal confirmation for destructive actions. Focus starts on Cancel (the safe choice), Tab cycles
 * between the two buttons, Escape cancels, and focus returns to the control that opened it.
 * The wording comes from pipelineActions (the same text the tests assert on).
 */
export default function ConfirmDialog({ subject, subjectLabel = "Document", confirmation, onConfirm, onCancel }: Props) {
  const titleId = useId();
  const bodyId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelRef.current?.focus();
    return () => {
      if (opener && opener.isConnected) opener.focus();
    };
  }, []);

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      onCancel();
    } else if (e.key === "Tab") {
      const active = document.activeElement;
      if (e.shiftKey && active === cancelRef.current) {
        e.preventDefault();
        confirmRef.current?.focus();
      } else if (!e.shiftKey && active === confirmRef.current) {
        e.preventDefault();
        cancelRef.current?.focus();
      }
    }
  }

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) {
          // keep the browser from moving focus to <body> after the dialog closes, so focus stays on the opener
          e.preventDefault();
          onCancel();
        }
      }}
    >
      <div
        className="modal"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={bodyId}
        onKeyDown={onKeyDown}
      >
        <h3 id={titleId}>{confirmation.title}</h3>
        {subject ? <p className="muted">{subjectLabel}: {subject}</p> : null}
        <div id={bodyId}>
          {confirmation.lines.map((l, i) => (
            <p key={i}>{l}</p>
          ))}
        </div>
        <div className="row">
          <button ref={cancelRef} type="button" className="secondary" onClick={onCancel}>
            Cancel
          </button>
          <button ref={confirmRef} type="button" className="danger" onClick={onConfirm}>
            {confirmation.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
