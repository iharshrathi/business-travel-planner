import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import TripForm from "../components/TripForm";

export default function TripFormPage() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const navigate = useNavigate();

  async function create(payload) {
    setBusy(true);
    setError("");
    try {
      const trip = await api.createTrip(payload);
      navigate(`/trips/${trip.id}`);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <div style={{ maxWidth: 860, margin: "0 auto" }}>
      <h1>Plan a business trip</h1>
      <p className="muted">The agents research the destinations, compare flights and hotels, fit your budget and policy, and build a day-by-day itinerary around your meetings.</p>
      {error && <div className="error">{error}</div>}
      <TripForm submitLabel="Create plan" onSubmit={create} busy={busy} />
    </div>
  );
}
