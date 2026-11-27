import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { DataBanner, StatusBadge } from "../components/Badges";
import Itinerary, { Issues } from "../components/Itinerary";
import Costs from "../components/Costs";
import Options from "../components/Options";
import Research from "../components/Research";
import Approvals from "../components/Approvals";
import Trace from "../components/Trace";
import History from "../components/History";
import ChatPanel from "../components/ChatPanel";
import TripForm, { fromRequirements } from "../components/TripForm";
import { hasSampleData, prettyDate } from "../utils";

const TABS = [
  ["itinerary", "Itinerary"], ["costs", "Costs & budget"], ["options", "Flights & hotels"], ["info", "Destination info"],
  ["approvals", "Booking approval"], ["trace", "Agent log & quality"], ["history", "History"], ["edit", "Edit trip"],
];

export default function TripPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [trip, setTrip] = useState(null);       // latest version
  const [viewing, setViewing] = useState(null); // an older version being inspected, or null
  const [old, setOld] = useState(null);
  const [tab, setTab] = useState("itinerary");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const bump = () => setRefresh((n) => n + 1);

  const load = useCallback(() => api.trip(id).then(setTrip).catch((e) => setError(e.message)), [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (viewing) api.tripVersion(id, viewing).then(setOld).catch((e) => setError(e.message));
    else setOld(null);
  }, [viewing, id]);

  if (error && !trip) return <div className="error">{error}</div>;
  if (!trip) return <p className="muted">Loading…</p>;

  const shown = old || trip;
  const plan = shown.plan;
  const reqs = trip.requirements;
  const readOnly = !!old;

  function updated(next) { setTrip(next); setViewing(null); bump(); }

  async function saveEdit(payload) {
    setBusy(true); setError("");
    try { updated(await api.editTrip(id, payload)); setTab("itinerary"); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove() {
    if (!window.confirm("Delete this trip and all its history?")) return;
    await api.deleteTrip(id);
    navigate("/");
  }

  return (
    <div className="layout">
      <div>
        <div className="spread" style={{ marginBottom: ".5rem" }}>
          <div>
            <h1>{trip.title} <StatusBadge status={trip.status} /></h1>
            <p className="muted">
              {reqs.origin} → {reqs.destinations.join(" → ")} · {prettyDate(reqs.start_date)} to {prettyDate(reqs.end_date)} · {reqs.travellers} traveller(s)
              {reqs.cost_centre ? ` · cost centre ${reqs.cost_centre}` : ""}
            </p>
          </div>
          <button className="btn small ghost" onClick={remove}>Delete trip</button>
        </div>

        {old && (
          <div className="notice">Viewing version {viewing} (read-only). <button className="btn small" onClick={() => setViewing(null)}>Back to latest</button></div>
        )}
        {error && <div className="error">{error}</div>}
        {trip.message && !old && <div className="notice">{trip.message}</div>}

        <div className="tabs" role="tablist">
          {TABS.map(([key, label]) => (
            <button key={key} role="tab" aria-selected={tab === key} className={`tab ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>{label}</button>
          ))}
        </div>

        {tab === "edit" ? (
          <div>
            <p className="muted">Editing re-plans from the changed step onwards and saves a new version.</p>
            <TripForm initial={fromRequirements(reqs)} submitLabel="Save changes" onSubmit={saveEdit} busy={busy} />
          </div>
        ) : tab === "approvals" ? (
          <Approvals tripId={id} currentVersion={trip.current_version} refreshKey={refresh} readOnly={readOnly} />
        ) : tab === "trace" ? (
          <Trace tripId={id} refreshKey={refresh} />
        ) : tab === "history" ? (
          <History tripId={id} currentVersion={trip.current_version} viewing={viewing || trip.current_version} onView={setViewing} refreshKey={refresh} />
        ) : !plan ? (
          <div className="error">This trip has no plan yet. {trip.message}</div>
        ) : (
          <>
            <DataBanner sample={hasSampleData(plan)} />
            {tab === "itinerary" && <><Issues validation={plan.validation} /><Itinerary itinerary={plan.itinerary} /></>}
            {tab === "costs" && <Costs plan={plan} requirements={reqs} />}
            {tab === "options" && <Options plan={plan} />}
            {tab === "info" && <Research research={plan.research} />}
          </>
        )}
      </div>
      <ChatPanel tripId={id} readOnly={readOnly} onTripUpdate={updated} onApprovalCreated={() => { bump(); setTab("approvals"); }} />
    </div>
  );
}
