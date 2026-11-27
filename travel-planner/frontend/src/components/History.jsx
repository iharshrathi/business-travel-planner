import { useEffect, useState } from "react";
import { api } from "../api";
import { AGENT_NAMES } from "../utils";

export default function History({ tripId, currentVersion, viewing, onView, refreshKey }) {
  const [versions, setVersions] = useState([]);
  const [changes, setChanges] = useState([]);
  useEffect(() => {
    api.versions(tripId).then(setVersions).catch(() => {});
    api.changes(tripId).then(setChanges).catch(() => {});
  }, [tripId, refreshKey]);

  return (
    <div>
      <div className="card">
        <h3>Plan versions</h3>
        <p className="muted">Every change creates a new version. Older versions stay readable.</p>
        <table>
          <thead><tr><th>Version</th><th>Summary</th><th>Made by</th><th /></tr></thead>
          <tbody>
            {versions.map((v) => (
              <tr key={v.version} className={v.version === viewing ? "selected" : ""}>
                <td>v{v.version}{v.version === currentVersion ? " (latest)" : ""}</td><td>{v.summary}</td><td>{v.created_by}</td>
                <td><button className="btn small ghost" onClick={() => onView(v.version === currentVersion ? null : v.version)}>View</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <h3>Changes you asked for</h3>
        {changes.length === 0 && <p className="muted">No changes yet.</p>}
        {changes.map((c) => (
          <div key={c.id} style={{ marginBottom: ".6rem" }}>
            <strong>v{c.version}</strong> “{c.request}”
            <div className="muted">{c.changes.join("; ")} · re-ran {c.agents_rerun.map((a) => AGENT_NAMES[a] || a).join(" → ")}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
