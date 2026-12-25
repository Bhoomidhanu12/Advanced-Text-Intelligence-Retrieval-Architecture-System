import type { BackendReport, Health } from "../api";
import { backendRows, bannersFor } from "../backendView";
import type { Resource } from "../useResource";

type Props = {
  report: Resource<BackendReport>;
  healthKinds?: Health["backend_kinds"];
  onRetry: () => void;
};

export default function BackendStatusPanel({ report, healthKinds, onRetry }: Props) {
  return (
    <section className="panel">
      <h2>Backends</h2>
      {report.status === "loading" && !report.data ? <p className="muted">Checking backends…</p> : null}
      {report.status === "error" ? (
        <div>
          <p className="error">Could not load backend status: {report.error}</p>
          {healthKinds ? (
            <p className="muted">
              Summary from /api/health only:{" "}
              {Object.entries(healthKinds)
                .map(([k, v]) => `${k}=${v}`)
                .join(" · ")}
            </p>
          ) : null}
          <button className="secondary" onClick={onRetry}>
            Retry
          </button>
        </div>
      ) : null}
      {report.data ? (
        <>
          {bannersFor(report.data).map((b) => (
            <p key={b.text} className={`banner tone-${b.tone}`}>
              {b.text}
            </p>
          ))}
          <div className="table-scroll" role="region" aria-label="Backend status table (scrolls sideways on narrow screens)" tabIndex={0}>
          <table>
            <thead>
              <tr>
                <th>Component</th>
                <th>Status</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {backendRows(report.data).map((r) => (
                <tr key={r.key}>
                  <td>
                    {r.label}
                    {r.reported ? null : <span className="muted"> (fixed description)</span>}
                  </td>
                  <td>
                    <span className={`chip tone-${r.tone}`}>{r.status}</span>
                  </td>
                  <td className="muted">
                    {r.lines.map((l, i) => (
                      <div key={i}>{l}</div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          <p className="muted">
            Real ≠ loaded, loaded ≠ validated. Probes never load or download models.
          </p>
        </>
      ) : null}
    </section>
  );
}
