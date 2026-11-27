import { useEffect, useState } from "react";
import { api } from "../api";
import { StatusBadge } from "./Badges";
import { money } from "../utils";

function Request({ approval, onDecided, canDecide }) {
  const p = approval.payload;
  const [note, setNote] = useState("");
  const [ack, setAck] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function decide(approve) {
    setBusy(true);
    setError("");
    try {
      await api.decide(approval.id, { approve, note, acknowledge_sample_data: ack });
      onDecided();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card">
      <div className="spread">
        <h3>Booking request #{approval.id} <StatusBadge status={approval.status} /></h3>
        <span className="muted">Plan version {p.version}</span>
      </div>
      <p>{p.title} · {p.destinations.join(", ")} · {p.dates} · {p.travellers} traveller(s) · estimated {money(p.estimated_total)}
        {p.cost_centre ? ` · cost centre ${p.cost_centre}` : ""}</p>
      {p.needs_manager_signoff && <div className="issue info">Manager sign-off is required before the travel desk books this trip.</div>}
      {approval.status === "pending" && canDecide && (
        <>
          {p.sample_data && (
            <div className="issue warning">
              <label style={{ fontWeight: 400 }}>
                <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} style={{ width: "auto", marginRight: 6 }} />
                I understand this plan uses <strong>sample prices</strong>, not live availability.
              </label>
            </div>
          )}
          <div className="field"><label>Note (optional)</label><input value={note} onChange={(e) => setNote(e.target.value)} /></div>
          {error && <div className="error">{error}</div>}
          <div className="row">
            <button className="btn" disabled={busy || (p.sample_data && !ack)} onClick={() => decide(true)}>Approve hand-off to travel desk</button>
            <button className="btn ghost" disabled={busy} onClick={() => decide(false)}>Reject</button>
          </div>
        </>
      )}
      {approval.status === "pending" && !canDecide && <p className="muted">This request belongs to an older plan version. Create a new request.</p>}
      {approval.status === "approved" && <div className="notice">{approval.outcome?.message}</div>}
      {approval.decision_note && <p className="muted">Note: {approval.decision_note}</p>}
    </div>
  );
}

export default function Approvals({ tripId, currentVersion, refreshKey, readOnly }) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const load = () => api.approvals(tripId).then(setItems).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [tripId, refreshKey]);

  async function create() {
    setError("");
    try { await api.requestApproval(tripId); await load(); } catch (e) { setError(e.message); }
  }

  return (
    <div>
      <div className="notice">
        <strong>Nothing is booked or paid by this system.</strong> Booking is an external action, so it only happens after you
        approve a request here. Approval records a hand-off to your travel desk, which completes the booking.
      </div>
      {error && <div className="error">{error}</div>}
      <p><button className="btn" onClick={create} disabled={readOnly}>Request booking approval for this plan</button></p>
      {items.length === 0 && <p className="muted">No booking requests yet.</p>}
      {items.map((a) => <Request key={a.id} approval={a} onDecided={load} canDecide={a.payload.version === currentVersion && !readOnly} />)}
    </div>
  );
}
