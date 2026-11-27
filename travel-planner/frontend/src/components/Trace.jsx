import { useEffect, useState } from "react";
import { api } from "../api";
import { SourceBadge, StatusBadge } from "./Badges";
import { AGENT_NAMES, percent } from "../utils";

function Metric({ label, value, hint }) {
  return <div className="stat card" style={{ margin: 0 }} title={hint}><div className="big">{value}</div><div className="muted">{label}</div></div>;
}

export default function Trace({ tripId, refreshKey }) {
  const [runs, setRuns] = useState([]);
  const [metrics, setMetrics] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.runs(tripId), api.evaluation(tripId)]).then(([r, m]) => { setRuns(r); setMetrics(m); }).catch((e) => setError(e.message));
  }, [tripId, refreshKey]);

  return (
    <div>
      {error && <div className="error">{error}</div>}
      {metrics && (
        <div className="grid cols-3" style={{ marginBottom: "1rem" }}>
          <Metric label="Agent task completion" value={percent(metrics.task_completion_rate)} hint="Agent runs that finished OK" />
          <Metric label="Tool-call success" value={percent(metrics.tool_call_success_rate)} hint="Tool calls that returned a result" />
          <Metric label="Response validity" value={percent(metrics.response_validity_rate)} hint="Agent outputs that passed schema validation" />
          <Metric label="Planning accuracy" value={percent(metrics.planning_accuracy)} hint="Validation checks passed on the latest plan" />
          <Metric label="Retried tool calls" value={metrics.tool_calls_retried} />
          <Metric label="Sample-data fallbacks" value={metrics.tool_calls_using_fallback} hint="Live provider failed, sample data used" />
        </div>
      )}
      <div className="card">
        <h3>Execution trace</h3>
        <p className="muted">Every agent run, with the tools it called, retries and errors.</p>
        {runs.map((r) => (
          <details key={r.id} style={{ marginBottom: ".4rem" }}>
            <summary>
              {AGENT_NAMES[r.agent] || r.agent} <StatusBadge status={r.status} /> <span className="muted">
                {r.duration_ms} ms · {r.tool_calls.length} tool call(s){r.attempts > 1 ? ` · ${r.attempts} attempts` : ""} · run {r.workflow_id}</span>
            </summary>
            {r.error && <div className="error">{r.error}</div>}
            <table>
              <thead><tr><th>Tool</th><th>Result</th><th>Attempts</th><th>Data</th><th>ms</th></tr></thead>
              <tbody>
                {r.tool_calls.map((c, i) => (
                  <tr key={i}>
                    <td>{c.tool}</td>
                    <td>{c.ok ? <StatusBadge status="ok" /> : <span title={c.error}><StatusBadge status="failed" /> {c.error}</span>}</td>
                    <td>{c.attempts}{c.fallback_used ? " (fallback)" : ""}</td>
                    <td><SourceBadge source={c.source} /></td>
                    <td>{c.duration_ms}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted">Output: {JSON.stringify(r.output_summary)}</p>
          </details>
        ))}
      </div>
    </div>
  );
}
