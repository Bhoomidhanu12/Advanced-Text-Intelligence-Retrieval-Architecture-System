import type { DocumentSummary } from "../api";
import { describePipeline } from "../pipelineView";

export default function PipelineCell({ doc }: { doc: DocumentSummary }) {
  const view = describePipeline(doc);
  if (!view.available) return <span className="muted">{view.message}</span>;
  return (
    <div className="chips">
      {view.chips.map((c) => (
        <span key={c.key} className={`chip tone-${c.tone}`} title={c.title}>
          {c.label}: {c.text}
          {c.count ? ` · ${c.count}` : ""}
        </span>
      ))}
    </div>
  );
}
