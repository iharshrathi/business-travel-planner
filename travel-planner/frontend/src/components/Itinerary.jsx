import { SourceBadge } from "./Badges";
import { money, prettyDate } from "../utils";

export function Issues({ validation }) {
  if (!validation) {
    return <div className="issue warning">This plan could not be validated. Please review it carefully.</div>;
  }
  const order = { error: 0, warning: 1, info: 2 };
  const issues = [...validation.issues].sort((a, b) => order[a.severity] - order[b.severity]);
  const passed = validation.checks.filter((c) => c.passed).length;
  return (
    <div className="card">
      <div className="spread">
        <h3>Plan checks</h3>
        <span className="muted">{passed} of {validation.checks.length} checks passed</span>
      </div>
      {issues.length === 0 && <p className="muted">No issues found.</p>}
      {issues.map((issue, i) => (
        <div key={i} className={`issue ${issue.severity}`}>
          <span className={`badge ${issue.severity}`}>{issue.severity}</span> {issue.message}
        </div>
      ))}
    </div>
  );
}

function Block({ block }) {
  return (
    <div className="block">
      <div className="time">{block.start} – {block.end}</div>
      <div>
        <span className={`kind ${block.kind}`}>{block.kind}</span>
        <strong>{block.title}</strong>
        {block.travel_minutes > 0 && <span className="muted"> · {block.travel_minutes} min travel</span>}
        {block.detail && <div className="muted">{block.detail}</div>}
      </div>
      <div style={{ textAlign: "right" }}>
        {block.cost > 0 && <div>{money(block.cost)}</div>}
        {block.kind === "activity" && <SourceBadge source={block.source} />}
      </div>
    </div>
  );
}

export default function Itinerary({ itinerary }) {
  if (!itinerary) return <p className="muted">No itinerary yet.</p>;
  return (
    <div>
      {itinerary.days.map((day) => (
        <div className="card" key={day.date}>
          <div className="day-head">
            <h3>Day {day.day_number} · {prettyDate(day.date)} · {day.city}</h3>
            {day.weather && <span className="muted">{day.weather}</span>}
          </div>
          {day.blocks.length === 0 && <p className="muted">Free day.</p>}
          {day.blocks.map((b, i) => <Block key={i} block={b} />)}
          {day.notes.map((n, i) => <div className="note" key={i}>{n}</div>)}
        </div>
      ))}
      {itinerary.notes.map((n, i) => <p className="muted" key={i}>{n.replace(/^Edit: /, "")}</p>)}
    </div>
  );
}
