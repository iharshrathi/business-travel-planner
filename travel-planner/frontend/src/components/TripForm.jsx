import { useState } from "react";

export const INTERESTS = ["history", "food", "culture", "art", "architecture", "nature", "shopping", "technology"];
const todayPlus = (d) => new Date(Date.now() + d * 864e5).toISOString().slice(0, 10);

export const EMPTY = {
  title: "", purpose: "Client meetings", cost_centre: "", origin: "", destinationsText: "",
  start_date: todayPlus(21), end_date: todayPlus(24), travellers: 1, budget_total: 3000,
  preferences: { hotel_min_stars: 3, cabin: "economy", pace: "balanced", interests: [] }, meetings: [],
};

// Pure function so it can be tested without a browser. Returns a list of problems (empty = fine).
export function validateForm(f) {
  const problems = [];
  const dests = f.destinationsText.split(",").map((s) => s.trim()).filter(Boolean);
  if (!f.title.trim()) problems.push("Give the trip a title.");
  if (f.origin.trim().length < 2) problems.push("Enter the city you travel from.");
  if (dests.length === 0) problems.push("Enter at least one destination.");
  if (dests.length > 4) problems.push("A trip can have at most 4 destinations.");
  if (new Set(dests.map((d) => d.toLowerCase())).size !== dests.length) problems.push("Destinations must be different cities.");
  if (dests.some((d) => d.toLowerCase() === f.origin.trim().toLowerCase())) problems.push("Origin and destination must differ.");
  if (!f.start_date || !f.end_date) problems.push("Choose start and end dates.");
  else {
    const nights = (new Date(f.end_date) - new Date(f.start_date)) / 864e5;
    if (nights < 1) problems.push("The return date must be after the start date.");
    else if (nights > 30) problems.push("Trips longer than 30 nights are not supported.");
    else if (dests.length && nights < dests.length) problems.push("Allow at least one night per destination.");
  }
  if (!(Number(f.travellers) >= 1 && Number(f.travellers) <= 20)) problems.push("Travellers must be between 1 and 20.");
  if (!(Number(f.budget_total) > 0)) problems.push("Budget must be greater than zero.");
  f.meetings.forEach((m, i) => {
    if (!m.title.trim()) problems.push(`Meeting ${i + 1}: add a title.`);
    if (m.day < f.start_date || m.day > f.end_date) problems.push(`Meeting ${i + 1}: date must be inside the trip.`);
    if (!(m.start < m.end)) problems.push(`Meeting ${i + 1}: end time must be after start time.`);
  });
  return problems;
}

export function toPayload(f) {
  return {
    title: f.title.trim(), purpose: f.purpose.trim() || "Business trip", cost_centre: f.cost_centre.trim(),
    origin: f.origin.trim(), destinations: f.destinationsText.split(",").map((s) => s.trim()).filter(Boolean),
    start_date: f.start_date, end_date: f.end_date, travellers: Number(f.travellers), budget_total: Number(f.budget_total),
    preferences: { ...f.preferences, hotel_min_stars: Number(f.preferences.hotel_min_stars) },
    meetings: f.meetings.map((m) => ({ title: m.title.trim(), day: m.day, start: m.start, end: m.end, city: m.city.trim() || null })),
  };
}

export function fromRequirements(r) {
  return {
    ...EMPTY, ...r, destinationsText: r.destinations.join(", "), cost_centre: r.cost_centre || "",
    meetings: (r.meetings || []).map((m) => ({ ...m, city: m.city || "" })),
  };
}

export default function TripForm({ initial = EMPTY, submitLabel, onSubmit, busy }) {
  const [f, setF] = useState(initial);
  const [problems, setProblems] = useState([]);
  const set = (key) => (e) => setF({ ...f, [key]: e.target.value });
  const pref = (key) => (e) => setF({ ...f, preferences: { ...f.preferences, [key]: e.target.value } });
  const toggle = (i) => {
    const list = f.preferences.interests;
    setF({ ...f, preferences: { ...f.preferences, interests: list.includes(i) ? list.filter((x) => x !== i) : [...list, i] } });
  };
  const setMeeting = (idx, key) => (e) => setF({ ...f, meetings: f.meetings.map((m, i) => (i === idx ? { ...m, [key]: e.target.value } : m)) });
  const addMeeting = () => setF({ ...f, meetings: [...f.meetings, { title: "", day: f.start_date, start: "10:00", end: "11:30", city: "" }] });

  function submit(e) {
    e.preventDefault();
    const found = validateForm(f);
    setProblems(found);
    if (found.length === 0) onSubmit(toPayload(f));
  }

  return (
    <form onSubmit={submit} noValidate>
      <div className="card">
        <h2>Trip details</h2>
        <div className="grid cols-2">
          <div className="field"><label htmlFor="title">Trip title</label><input id="title" value={f.title} onChange={set("title")} placeholder="e.g. Q1 client visit" /></div>
          <div className="field"><label htmlFor="purpose">Purpose</label><input id="purpose" value={f.purpose} onChange={set("purpose")} /></div>
          <div className="field"><label htmlFor="cc">Cost centre</label><input id="cc" value={f.cost_centre} onChange={set("cost_centre")} placeholder="e.g. SALES-204" /></div>
          <div className="field"><label htmlFor="origin">Travelling from</label><input id="origin" value={f.origin} onChange={set("origin")} placeholder="e.g. Mumbai" /></div>
          <div className="field"><label htmlFor="dest">Destinations (comma separated, up to 4)</label><input id="dest" value={f.destinationsText} onChange={set("destinationsText")} placeholder="e.g. London, Paris" /></div>
          <div className="field"><label htmlFor="start">Depart</label><input id="start" type="date" value={f.start_date} onChange={set("start_date")} /></div>
          <div className="field"><label htmlFor="end">Return</label><input id="end" type="date" value={f.end_date} onChange={set("end_date")} /></div>
          <div className="field"><label htmlFor="trav">Travellers</label><input id="trav" type="number" min="1" max="20" value={f.travellers} onChange={set("travellers")} /></div>
          <div className="field"><label htmlFor="budget">Total budget (USD)</label><input id="budget" type="number" min="1" value={f.budget_total} onChange={set("budget_total")} /></div>
        </div>
        <p className="muted">Sample cities available without live API keys: London, Paris, Singapore, New York, Mumbai, Berlin.</p>
      </div>

      <div className="card">
        <h2>Preferences</h2>
        <div className="grid cols-3">
          <div className="field"><label htmlFor="stars">Minimum hotel stars</label>
            <select id="stars" value={f.preferences.hotel_min_stars} onChange={pref("hotel_min_stars")}>{[1, 2, 3, 4, 5].map((n) => <option key={n}>{n}</option>)}</select></div>
          <div className="field"><label htmlFor="cabin">Cabin</label>
            <select id="cabin" value={f.preferences.cabin} onChange={pref("cabin")}>
              <option value="economy">Economy</option><option value="premium_economy">Premium economy</option><option value="business">Business (policy limits apply)</option></select></div>
          <div className="field"><label htmlFor="pace">Pace</label>
            <select id="pace" value={f.preferences.pace} onChange={pref("pace")}><option value="relaxed">Relaxed</option><option value="balanced">Balanced</option><option value="packed">Packed</option></select></div>
        </div>
        <label>Free-time interests</label>
        <div className="interest-list">
          {INTERESTS.map((i) => <label key={i}><input type="checkbox" checked={f.preferences.interests.includes(i)} onChange={() => toggle(i)} />{i}</label>)}
        </div>
      </div>

      <div className="card">
        <div className="spread"><h2>Fixed meetings</h2><button type="button" className="btn small ghost" onClick={addMeeting}>Add meeting</button></div>
        <p className="muted">The itinerary is planned around these. They never move.</p>
        {f.meetings.map((m, i) => (
          <div className="meeting-row" key={i}>
            <div><label>Title</label><input aria-label={`Meeting ${i + 1} title`} value={m.title} onChange={setMeeting(i, "title")} /></div>
            <div><label>Date</label><input type="date" value={m.day} onChange={setMeeting(i, "day")} /></div>
            <div><label>Start</label><input type="time" value={m.start} onChange={setMeeting(i, "start")} /></div>
            <div><label>End</label><input type="time" value={m.end} onChange={setMeeting(i, "end")} /></div>
            <button type="button" className="btn small ghost" onClick={() => setF({ ...f, meetings: f.meetings.filter((_, j) => j !== i) })}>Remove</button>
          </div>
        ))}
      </div>

      {problems.length > 0 && <div className="error" role="alert"><ul style={{ margin: 0, paddingLeft: "1.2rem" }}>{problems.map((p) => <li key={p}>{p}</li>)}</ul></div>}
      <button className="btn" disabled={busy}>{busy ? "Planning… this can take a few seconds" : submitLabel}</button>
    </form>
  );
}
