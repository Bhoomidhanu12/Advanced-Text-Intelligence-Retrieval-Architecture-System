import { useState } from "react";
import { documentFileUrl, type QaAnswer } from "../api";
import { answerDocumentUse, citationIsVerified, citationLocation, mockNotice } from "../conversationView";
import { answerTitle, coverageBadge, reliabilityNotice, supportBadge } from "../reliabilityView";
import { buildAnswerView } from "../qaView";
import type { ChatTurn } from "../workspaceView";
import Icon from "./Icon";
import PipelineActivity from "./PipelineActivity";

export const EXAMPLE_QUESTIONS = [
  "Summarize the main points of the selected documents.",
  "What are the key terms, and how are they defined?",
  "Which conclusions are supported, and by what evidence?",
];

type ListProps = {
  turns: ChatTurn[];
  names: Map<string, string>;
  libraryIds: Set<string>;
  trackedId: string | null;
  onTrack: (turnId: string) => void;
  onRetry: (turn: ChatTurn) => void;
  onRefresh: () => void;
};

export default function ConversationMessages(props: ListProps & { onExample: (q: string) => void }) {
  if (!props.turns.length) {
    return (
      <div className="chat-empty">
        <h2>Ask your documents</h2>
        <p>Upload PDFs, choose which ones to search, then ask. Every answer shows the pages it relies on.</p>
        <ul className="examples">
          {EXAMPLE_QUESTIONS.map((q) => (
            <li key={q}>
              <button type="button" onClick={() => props.onExample(q)}>
                {q}
              </button>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  return (
    <div className="chat-thread">
      {props.turns.map((turn, index) => (
        <Turn key={turn.id} turn={turn} index={index} {...props} />
      ))}
    </div>
  );
}

function Turn({ turn, index, names, libraryIds, trackedId, onTrack, onRetry, onRefresh }: ListProps & { turn: ChatTurn; index: number }) {
  const known = new Map([...turn.documents.map((d) => [d.document_id, d.filename] as const), ...names]);
  const used = answerDocumentUse(turn.documents, turn.answer);

  return (
    <article className="chat-turn" aria-label={`Question ${index + 1}`}>
      <div className="msg-user">
        <p className="sr-only">You asked</p>
        <p>{turn.query}</p>
      </div>
      <div className="msg-assistant">
        <div className="msg-meta">
          <span className="msg-role">STAIR</span>
          {used.searched.length ? (
            <span className="answer-documents">
              Searched: {used.searched.join(", ")}
              {used.cited.length ? ` · Cited: ${used.cited.join(", ")}` : ""}
            </span>
          ) : null}
        </div>
        {turn.running && !turn.answer ? <p className="muted working">Working on it. Progress is shown in the pipeline above.</p> : null}
        {turn.error ? (
          <div className="notice notice-danger" role="alert">
            <span>{turn.error}</span>
            <span className="notice-actions">
              {turn.detached ? (
                <button type="button" className="secondary" onClick={onRefresh}>
                  Check for the result
                </button>
              ) : null}
              <button type="button" className="secondary" onClick={() => onRetry(turn)}>
                Retry
              </button>
            </span>
          </div>
        ) : null}
        {turn.answer ? <Answer answer={turn.answer} names={known} libraryIds={libraryIds} /> : null}
        <PipelineActivity turn={turn} />
        {trackedId !== turn.id ? (
          <button type="button" className="link-button" onClick={() => onTrack(turn.id)}>
            Show this run in the pipeline
          </button>
        ) : null}
      </div>
    </article>
  );
}

function Answer({ answer, names, libraryIds }: { answer: QaAnswer; names: Map<string, string>; libraryIds: Set<string> }) {
  const [open, setOpen] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const view = buildAnswerView(answer, names);
  const mock = mockNotice(answer);
  const evidence = new Map(answer.evidence.map((e) => [e.evidence_id, e]));
  const notice = reliabilityNotice(answer);
  const coverage = answer.coverage ?? [];
  const withheld = answer.withheld_claims ?? [];

  return (
    <>
      <p className={`answer-status tone-${view.headline.tone}`}>{answerTitle(view.headline.title, answer)}</p>
      {mock ? <p className="banner tone-warn">{mock}</p> : null}
      {notice ? (
        <p className="banner tone-warn" role="status">
          {notice}
        </p>
      ) : null}
      {coverage.length ? (
        <ul className="coverage" aria-label="Coverage of each requested part">
          {coverage.map((c) => (
            <li key={c.part} title={c.reason ?? undefined}>
              <span className={`support-badge tone-${coverageBadge(c.status).tone}`}>{coverageBadge(c.status).label}</span>
              <span>
                {c.part}. {c.text}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="answer-text">{view.answerText}</div>
      {answer.claims.length ? (
        <p className="muted">
          “Quoted from source” means the sentence appears word for word in the cited passage, not that it answers your
          question or answers it completely. Open the source before relying on it.
        </p>
      ) : null}
      {answer.citations.length ? (
        <>
          <div className="citation-row" aria-label="Citations">
            {answer.citations.map((c, i) => (
              <button
                key={c.citation_id}
                type="button"
                className={citationIsVerified(c) ? "citation-chip" : "citation-chip unverified"}
                onClick={() => {
                  setOpen(true);
                  setFocus(c.citation_id);
                }}
              >
                <span className="citation-number">{i + 1}</span>
                {citationLocation(c, names.get(c.document_id) ?? c.document_id)}
                <span className="sr-only">{citationIsVerified(c) ? ", source located" : ", unverified evidence"}</span>
                {citationIsVerified(c) ? <Icon name="check" size={13} /> : " · unverified"}
              </button>
            ))}
          </div>
          <details className="disclosure sources" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
            <summary>Sources and evidence ({answer.citations.length})</summary>
            <ol className="source-list">
              {answer.citations.map((c, i) => {
                const record = evidence.get(c.evidence_id);
                const claims = answer.claims.filter((cl) => cl.citation_ids.includes(c.citation_id));
                const page = c.physical_page_indices[0] ?? null;
                const sent = answer.prompt_evidence?.find((p) => p.evidence_id === c.evidence_id);
                return (
                  <li key={c.citation_id} className={focus === c.citation_id ? "source focused" : "source"}>
                    <p className="source-head">
                      <span className="citation-number">{i + 1}</span>
                      <strong>{citationLocation(c, names.get(c.document_id) ?? c.document_id)}</strong>
                    </p>
                    <p className="muted">
                      {citationIsVerified(c) ? "Source located" : "Unverified or unavailable evidence"} · {c.validation_status}
                      {c.stale ? " · stale" : ""}
                    </p>
                    {claims.map((cl) => (
                      <p key={cl.claim_id}>
                        <span className={`support-badge tone-${supportBadge(cl.support_status).tone}`}>
                          {supportBadge(cl.support_status).label}
                        </span>{" "}
                        {cl.claim_text}
                        {cl.limitation ? <span className="muted"> ({cl.limitation})</span> : null}
                      </p>
                    ))}
                    {sent && sent.chars_sent < sent.chars_total ? (
                      <p className="muted">
                        Only the first {sent.chars_sent} of {sent.chars_total} characters below were sent to the model.
                      </p>
                    ) : null}
                    {record ? <blockquote className="excerpt">{record.source_text}</blockquote> : null}
                    {libraryIds.has(c.document_id) ? (
                      <a href={documentFileUrl(c.document_id, page)} target="_blank" rel="noreferrer">
                        {page === null ? "Open PDF" : `Open PDF at page ${page + 1}`}
                      </a>
                    ) : (
                      <span className="muted">This document is no longer in the library.</span>
                    )}
                  </li>
                );
              })}
            </ol>
          </details>
        </>
      ) : (
        <p className="muted">No citations were returned for this answer.</p>
      )}
      {withheld.length ? (
        <details className="disclosure">
          <summary>Left out of the answer ({withheld.length})</summary>
          <p className="muted">The model wrote these, but they could not be verified. They may be wrong.</p>
          <ul>
            {withheld.map((w, i) => (
              <li key={i}>
                <span className="support-badge tone-warn">{supportBadge(w.support_status).label}</span> {w.claim_text}
                <span className="muted"> ({w.reason})</span>
                {(w.document_ids?.length ?? 0) === 1 && libraryIds.has(w.document_ids![0])
                  ? w.physical_page_indices?.map((page) => (
                      <a key={page} href={documentFileUrl(w.document_ids![0], page)} target="_blank" rel="noreferrer">
                        {" "}
                        Check page {page + 1}
                      </a>
                    ))
                  : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </>
  );
}
