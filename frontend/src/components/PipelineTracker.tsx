import { useState } from "react";
import { STATUS_TEXT, formatMs, trackerSummary, type TrackerItem, type TrackerStatus } from "../workspaceView";
import Icon, { type IconName } from "./Icon";

const ICONS: Record<TrackerStatus, IconName> = {
  pending: "dot",
  running: "spin",
  completed: "check",
  failed: "alert",
  skipped: "dash",
  interrupted: "dot",
};

export default function PipelineTracker({ title, note, items }: { title: string; note: string; items: TrackerItem[] }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const open = items.find((i) => i.id === openId && i.status !== "pending") ?? null;

  return (
    <section className="tracker" aria-label="STAIR pipeline">
      <div className="tracker-head">
        <span className="tracker-title">{title}</span>
        <span className="tracker-note">{note}</span>
        <span className="tracker-summary" role="status">
          {trackerSummary(items)}
        </span>
      </div>
      <ol className="tracker-row">
        {items.map((item) => (
          <li key={item.id} className={`tracker-stage is-${item.status}`}>
            <button
              type="button"
              disabled={item.status === "pending"}
              aria-expanded={open?.id === item.id}
              aria-label={`${item.label}: ${STATUS_TEXT[item.status]}`}
              title={item.label}
              onClick={() => setOpenId(open?.id === item.id ? null : item.id)}
            >
              <span className="tracker-icon">
                <Icon name={ICONS[item.status]} size={14} />
              </span>
              <span className="tracker-label">{item.short}</span>
              <span className="tracker-status">
                {item.status === "completed" && item.durationMs !== null ? formatMs(item.durationMs) : STATUS_TEXT[item.status]}
              </span>
            </button>
          </li>
        ))}
      </ol>
      {open ? (
        <div className="tracker-detail">
          <div className="tracker-detail-head">
            <strong>
              {open.label}: {STATUS_TEXT[open.status]}
            </strong>
            <button type="button" className="icon-button" aria-label="Close stage details" onClick={() => setOpenId(null)}>
              <Icon name="close" size={15} />
            </button>
          </div>
          {open.details.length ? (
            <dl className="kv">
              {open.details.map(([k, v]) => (
                <div key={k} className="kv-pair">
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="muted">The backend reported no further details for this stage.</p>
          )}
        </div>
      ) : null}
    </section>
  );
}
