import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { SourceBadge, StatusBadge } from "../components/Badges";
import { prettyDate } from "../utils";

const SOURCE_LABELS = { flights: "Flights", hotels: "Hotels", weather: "Weather", places: "Attractions", maps: "Travel times", knowledge_base: "Policy & guides" };
const toBadge = (v) => (v === "live" ? "live" : v === "sample" ? "mock" : v.startsWith("curated") ? "knowledge_base" : "computed");

export default function Dashboard() {
  const [trips, setTrips] = useState(null);
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.trips().then(setTrips).catch((e) => setError(e.message));
    api.status().then(setStatus).catch(() => {});
  }, []);

  return (
    <div>
      <div className="spread" style={{ marginBottom: "1rem" }}>
        <div><h1>Your business trips</h1><p className="muted">Plans are drafts until a booking request is approved.</p></div>
        <Link className="btn" to="/trips/new">Plan a new trip</Link>
      </div>
      {status && (
        <div className="card">
          <h3>Data sources</h3>
          <div className="row">
            {Object.entries(status.sources).map(([k, v]) => <span key={k}>{SOURCE_LABELS[k] || k}: <SourceBadge source={toBadge(v)} /></span>)}
          </div>
          <p className="muted">Assistant mode: {status.llm}. Anything marked SAMPLE DATA is not real availability.</p>
        </div>
      )}
      {error && <div className="error">{error}</div>}
      {trips === null && !error && <p className="muted">Loading…</p>}
      {trips?.length === 0 && <div className="card"><p>No trips yet. Start by planning one.</p></div>}
      <div className="grid cols-2">
        {trips?.map((t) => (
          <Link key={t.id} to={`/trips/${t.id}`} className="card trip-card">
            <div className="spread"><h3>{t.title}</h3><StatusBadge status={t.status} /></div>
            <div className="muted">{t.destinations.join(" → ")}</div>
            <div className="muted">{prettyDate(t.start_date)} – {prettyDate(t.end_date)}</div>
            <div className="muted">{t.purpose}{t.cost_centre ? ` · ${t.cost_centre}` : ""} · v{t.current_version}</div>
          </Link>
        ))}
      </div>
    </div>
  );
}
