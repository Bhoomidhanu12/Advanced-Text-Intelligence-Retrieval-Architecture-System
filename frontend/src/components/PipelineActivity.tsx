import { useState } from "react";
import { stageMetaText } from "../conversationView";
import { STATUS_TEXT, formatMs, queryTracker, type ChatTurn } from "../workspaceView";

/** Expandable record of one answer's run: execution ID, backends and every reported stage. */
export default function PipelineActivity({ turn }: { turn: ChatTurn }) {
  const [copied, setCopied] = useState(false);
  const items = queryTracker(turn.stages, { detached: turn.detached });
  const byId = new Map(turn.stages.map((s) => [s.stage, s]));
  const isSaved = /^[0-9a-f]{32}$/i.test(turn.id);
  const answer = turn.answer;

  return (
    <details className="disclosure">
      <summary>Execution details</summary>
      {isSaved ? (
        <p className="execution-id">
          Execution ID <code>{turn.id}</code>
          <button
            type="button"
            className="link-button"
            onClick={() => void navigator.clipboard?.writeText(turn.id).then(() => setCopied(true))}
          >
            {copied ? "Copied" : "Copy"}
          </button>
        </p>
      ) : null}
      {answer ? (
        <p className="muted">
          {answer.retrieval_mode} retrieval · generation {answer.generation_backend} ({answer.generation_model})
        </p>
      ) : null}
      <ol className="run-log">
        {items.map((item) => {
          const stage = byId.get(item.id);
          return (
            <li key={item.id} className={`is-${item.status}`}>
              <span className="run-name">{item.label}</span>
              <span className="run-status">
                {STATUS_TEXT[item.status]}
                {item.durationMs !== null ? ` · ${formatMs(item.durationMs)}` : ""}
              </span>
              {stage && stageMetaText(stage) ? <span className="run-meta">{stageMetaText(stage)}</span> : null}
              {stage?.error ? <span className="run-meta error-text">{stage.error}</span> : null}
            </li>
          );
        })}
      </ol>
      {answer?.warnings.length ? <p className="muted">Warnings: {answer.warnings.join("; ")}</p> : null}
    </details>
  );
}
